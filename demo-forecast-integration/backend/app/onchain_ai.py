"""Refresh the local AI training snapshot directly from finalized Solana RPC."""

import asyncio
import fcntl
import logging
import os
import pickle
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from tempfile import NamedTemporaryFile

import joblib
from solana.exceptions import SolanaRpcException

from ai.src.onchain_training import TrainingRecord, UsageForecast, train_forecasts, train_transfer_anomaly
from app.chain.client import FinalizedHistoryUnavailable, LocalSolanaReadClient
from app.chain.models import ConfirmedChainEvent, FinalizedAiHistory


logger = logging.getLogger(__name__)
STATE_VERSION = 1
MAX_SAFE_QUANTITY = 2**53 - 1


@dataclass(frozen=True)
class TrainingSnapshot:
    settings_identity: tuple[str, str]
    genesis_hash: str
    cursor: str | None
    finalized_slot: int
    closed_at_month: date
    records: list[TrainingRecord]
    forecasts: dict[tuple[str, str], UsageForecast]
    anomaly: dict | None


def _training_record(event: ConfirmedChainEvent, history: FinalizedAiHistory) -> TrainingRecord | None:
    payload = event.event.payload
    quantity = payload.get("quantity")
    if type(quantity) is not int or not 0 < quantity <= MAX_SAFE_QUANTITY:
        return None
    batch = history.batches[event.event.batch_pda_address]
    recorded = event.observed_at
    clinic = None
    if event.event.name == "DosesConsumed":
        consumed_at = payload.get("consumed_at")
        clinic = payload.get("centre")
        if type(consumed_at) is not int or not isinstance(clinic, str) or not clinic:
            return None
        try:
            recorded = datetime.fromtimestamp(consumed_at, tz=UTC)
        except (OSError, OverflowError, ValueError):
            return None
        if not batch.manufacture_date <= recorded.date() <= batch.expiry_date:
            return None
    return TrainingRecord(
        event.transaction_signature, event.event_index, event.chain_slot, event.event.name,
        batch.product_code, recorded.date(), clinic, quantity, (batch.expiry_date - recorded.date()).days,
    )


def _fit_snapshot(
    identity: tuple[str, str], history: FinalizedAiHistory, previous: TrainingSnapshot | None,
) -> TrainingSnapshot:
    existing = {} if previous is None else {row.identity: row for row in previous.records}
    for event in history.events:
        row = _training_record(event, history)
        if row is not None:
            if row.identity in existing and existing[row.identity] != row:
                raise FinalizedHistoryUnavailable("A finalized training event changed at the same identity.")
            existing[row.identity] = row
    records = sorted(existing.values(), key=lambda row: (row.slot, row.signature, row.event_index))
    now = history.finalized_at.date()
    return TrainingSnapshot(
        identity, history.genesis_hash, history.cursor, history.finalized_slot, now.replace(day=1),
        records, train_forecasts(records, now, previous.forecasts if previous else {}),
        train_transfer_anomaly(records, previous.anomaly if previous else None),
    )


class OnChainAi:
    """A single local training snapshot, scoped to the configured program and ledger."""

    def __init__(self, reader: LocalSolanaReadClient, path: Path) -> None:
        self.reader = reader
        self.path = path
        self.identity = (reader.rpc_url, reader.program_id)
        self.snapshot: TrainingSnapshot | None = None
        self.last_checked: datetime | None = None
        self.finalized_slot: int | None = None
        self.sync_error = False

    def _load(self) -> TrainingSnapshot | None:
        if not self.path.is_file():
            return None
        with self.path.open("rb") as source:
            version, snapshot = joblib.load(source)
        if version != STATE_VERSION or not isinstance(snapshot, TrainingSnapshot):
            raise ValueError("The local AI snapshot format is unsupported.")
        return snapshot if snapshot.settings_identity == self.identity else None

    def _save(self, snapshot: TrainingSnapshot) -> None:
        with NamedTemporaryFile(dir=self.path.parent, prefix=".training-", delete=False) as file:
            temporary = Path(file.name)
            try:
                joblib.dump((STATE_VERSION, snapshot), file, compress=3)
                file.flush()
                os.fsync(file.fileno())
                file.close()
                temporary.replace(self.path)
            finally:
                temporary.unlink(missing_ok=True)

    async def refresh(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.with_suffix(".lock").open("a+b") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                return
            previous = await asyncio.to_thread(self._load)
            history = await self.reader.get_finalized_ai_history(
                previous.cursor if previous else None, previous.genesis_hash if previous else None,
            )
            if previous and previous.genesis_hash != history.genesis_hash:
                self.snapshot = None
                previous = None
            if previous and history.finalized_slot < previous.finalized_slot:
                self.snapshot = None
                raise FinalizedHistoryUnavailable("The finalized slot moved behind the saved training snapshot.")
            month = history.finalized_at.date().replace(day=1)
            if previous and previous.cursor == history.cursor and previous.closed_at_month == month:
                self.snapshot = previous
            else:
                snapshot = await asyncio.to_thread(_fit_snapshot, self.identity, history, previous)
                save = asyncio.create_task(asyncio.to_thread(self._save, snapshot))
                try:
                    await asyncio.shield(save)
                except asyncio.CancelledError:
                    await save
                    raise
                self.snapshot = snapshot
            self.finalized_slot = history.finalized_slot
            self.last_checked = datetime.now(UTC)
            self.sync_error = False

    async def run(self, interval: float) -> None:
        while True:
            try:
                await self.refresh()
            except (SolanaRpcException, OSError, ValueError, EOFError, pickle.UnpicklingError) as exc:
                self.snapshot = None
                self.sync_error = True
                logger.warning("On-chain AI refresh could not advance: %s", exc)
            await asyncio.sleep(interval)

    def status(self) -> dict:
        snapshot = self.snapshot
        records = snapshot.records if snapshot else []
        anomaly = snapshot.anomaly if snapshot else None
        return {
            "sync": "retrying" if self.sync_error else "ready" if snapshot else "waiting",
            "last_checked": self.last_checked,
            "finalized_slot": self.finalized_slot,
            "consumption_events": sum(row.kind == "DosesConsumed" for row in records),
            "transfer_events": sum(row.kind == "QuantityTransferred" for row in records),
            "forecast_series_ready": len(snapshot.forecasts) if snapshot else 0,
            "anomaly_model_version": anomaly["version"] if anomaly else None,
            "anomaly_training_rows": anomaly["training_rows"] if anomaly else 0,
        }
