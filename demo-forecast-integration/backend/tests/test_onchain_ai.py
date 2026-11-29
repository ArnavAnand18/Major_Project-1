"""Regression checks for finalized ingestion, training, and restart behavior."""

import asyncio
from contextlib import suppress
from datetime import UTC, date, datetime
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from solana.rpc.commitment import Finalized
from solders.pubkey import Pubkey
from solders.signature import Signature

from app import main
from app.chain import client
from app.chain.models import AnchorEvent, BatchSnapshot, ConfirmedChainEvent, FinalizedAiHistory
from app.onchain_ai import OnChainAi
from app.redistribution_demo import forecast_transfer


BATCH = str(Pubkey.new_unique())
CLINIC = str(Pubkey.new_unique())
PROGRAM = str(Pubkey.new_unique())
BATCH_STATE = BatchSnapshot(
    BATCH, "AI-PENTA-001", "PENTAVALENT", date(2026, 1, 1), date(2027, 1, 1),
    10_000, str(Pubkey.new_unique()), str(Pubkey.new_unique()), False, None,
)


def _event(name: str, signature: str, slot: int, when: datetime, quantity: int) -> ConfirmedChainEvent:
    payload = {"quantity": quantity}
    if name == "DosesConsumed":
        payload.update(centre=CLINIC, consumed_at=int(when.timestamp()))
    return ConfirmedChainEvent(signature, 0, slot, when, AnchorEvent(name, BATCH, payload))


def _history(cursor, slot, month, events=(), genesis="test-genesis"):
    return FinalizedAiHistory(
        genesis, cursor, slot, datetime(2026, month, 10, tzinfo=UTC), list(events), {BATCH: BATCH_STATE},
    )


def test_finalized_pagination_disallows_skipping_the_existing_cursor(monkeypatch):
    keys = [Signature.new_unique() for _ in range(4)]
    signature_slot = {key: 103 - index for index, key in enumerate(keys)}
    calls = []

    class Rpc:
        def __init__(self, url, commitment):
            assert commitment == Finalized

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

        async def get_genesis_hash(self):
            return SimpleNamespace(value="test-genesis")

        async def get_slot(self, *, commitment):
            assert commitment == Finalized
            return SimpleNamespace(value=103)

        async def get_block_time(self, slot):
            return SimpleNamespace(value=int(datetime(2026, 7, 10, tzinfo=UTC).timestamp()))

        async def get_signatures_for_address(self, address, *, before, limit, commitment, min_context_slot):
            assert str(address) == PROGRAM and limit == 2
            assert commitment == Finalized and min_context_slot == 103
            calls.append(before)
            page = keys[:2] if before is None else keys[2:] if before == keys[1] else []
            return SimpleNamespace(value=[SimpleNamespace(signature=key, slot=signature_slot[key], err=None) for key in page])

        async def get_multiple_accounts(self, addresses, *, commitment):
            assert [str(key) for key in addresses] == [BATCH] and commitment == Finalized
            return SimpleNamespace(value=[SimpleNamespace(owner=Pubkey.from_string(PROGRAM), data=b"verified-layout")])

    async def decode(_reader, _rpc, signature, commitment):
        assert commitment == Finalized
        return [_event("QuantityTransferred", str(signature), signature_slot[signature],
                       datetime(2026, 7, 2, tzinfo=UTC), 40)]

    monkeypatch.setattr(client, "AsyncClient", Rpc)
    monkeypatch.setattr(client, "RPC_PAGE_SIZE", 2)
    monkeypatch.setattr(client, "decode_batch_account", lambda data, key: BATCH_STATE)
    monkeypatch.setattr(client.LocalSolanaReadClient, "_read_transaction_events", decode)

    reader = client.LocalSolanaReadClient("http://127.0.0.1:9909", PROGRAM)
    history = asyncio.run(reader.get_finalized_ai_history(str(keys[2]), "test-genesis"))
    assert calls == [None, keys[1]]
    assert history.cursor == str(keys[0])
    assert [event.transaction_signature for event in history.events] == [str(keys[1]), str(keys[0])]
    assert history.batches == {BATCH: BATCH_STATE}
    with pytest.raises(client.FinalizedHistoryUnavailable, match="outside available history"):
        asyncio.run(reader.get_finalized_ai_history(str(Signature.new_unique()), "test-genesis"))


def test_automatic_refresh_retrains_once_and_reuses_verified_history_after_restart(tmp_path):
    consumed = [
        _event("DosesConsumed", f"usage-{month}", month, datetime(2026, month, 2, tzinfo=UTC), 25 + month)
        for month in range(1, 7)
    ]
    transfers = [
        _event("QuantityTransferred", f"transfer-{index}", index + 10, datetime(2026, 6, 2, tzinfo=UTC), index + 30)
        for index in range(20)
    ]
    extra_transfer = _event("QuantityTransferred", "transfer-new", 42, datetime(2026, 7, 2, tzinfo=UTC), 53)
    extra_usage = _event("DosesConsumed", "usage-new", 43, datetime(2026, 7, 3, tzinfo=UTC), 32)

    class Reader:
        rpc_url = "http://127.0.0.1:9909"
        program_id = PROGRAM
        allow_update = False
        new_ledger = False

        async def get_finalized_ai_history(self, cursor, genesis):
            if self.new_ledger:
                assert cursor == "next"
                return _history(None, 3, 8, genesis="replacement-genesis")
            if cursor is None:
                return _history("first", 40, 7, [*consumed, *transfers])
            assert genesis == "test-genesis"
            if cursor == "first" and self.allow_update:
                return _history("next", 50, 8, [transfers[-1], extra_transfer, extra_usage])
            return _history(cursor, 51 if cursor == "next" else 40, 8 if cursor == "next" else 7)

    async def wait_for_snapshot(service, cursor):
        async def wait_until():
            while service.snapshot is None or service.snapshot.cursor != cursor:
                await asyncio.sleep(0.02)
        await asyncio.wait_for(wait_until(), timeout=10)

    async def check():
        reader = Reader()
        state = tmp_path / "onchain.joblib"
        service = OnChainAi(reader, state)
        runner = asyncio.create_task(service.run(0.03))
        try:
            await wait_for_snapshot(service, "first")
            original = service.snapshot
            assert original is not None
            first_model = original.forecasts[("PENTAVALENT", CLINIC)]
            assert first_model.last_closed_month == date(2026, 6, 1)
            assert first_model.training_rows == 3
            assert original.anomaly["training_rows"] == 16 and original.anomaly["holdout_rows"] == 4

            recipient = str(uuid4())
            preview = forecast_transfer("AI-PENTA-001", date(2026, 8, 1), BATCH_STATE.expiry_date,
                                        (100, 0), replenishment=True, snapshot=original,
                                        product="PENTAVALENT", destination_centre=(recipient, CLINIC))
            assert preview["training_source"] == "solana_finalized"
            assert preview["destination_profile"] == recipient
            assert 0 < preview["quantity"] <= 100

            reader.allow_update = True
            await wait_for_snapshot(service, "next")
            updated = service.snapshot
            assert updated is not None
            assert service.status()["transfer_events"] == 21
            assert service.status()["consumption_events"] == 7
            assert updated.anomaly["version"] != original.anomaly["version"]
            assert updated.forecasts[("PENTAVALENT", CLINIC)].version != first_model.version
        finally:
            runner.cancel()
            with suppress(asyncio.CancelledError):
                await runner

        restarted = OnChainAi(reader, state)
        await restarted.refresh()
        assert restarted.snapshot is not None and restarted.snapshot.anomaly["version"] == updated.anomaly["version"]
        assert restarted.status()["transfer_events"] == 21
        reader.new_ledger = True
        await restarted.refresh()
        assert restarted.status()["transfer_events"] == 0 and restarted.status()["forecast_series_ready"] == 0
        assert restarted.snapshot is not None and restarted.snapshot.genesis_hash == "replacement-genesis"

    asyncio.run(check())


def test_unavailable_finalized_history_keeps_the_saved_cursor(tmp_path):
    class Reader:
        rpc_url = "http://127.0.0.1:9909"
        program_id = PROGRAM
        unavailable = False

        async def get_finalized_ai_history(self, cursor, genesis):
            if self.unavailable:
                assert cursor == "first"
                raise client.FinalizedHistoryUnavailable("Finalized history gap.")
            return _history("first", 40, 7)

    async def check():
        reader = Reader()
        path = tmp_path / "onchain.joblib"
        service = OnChainAi(reader, path)
        await service.refresh()
        unchanged = path.read_bytes()
        reader.unavailable = True
        with pytest.raises(client.FinalizedHistoryUnavailable, match="gap"):
            await service.refresh()
        assert path.read_bytes() == unchanged

    asyncio.run(check())



def test_api_lifespan_starts_automatic_status_updates(monkeypatch, tmp_path):
    class Reader:
        rpc_url = "http://127.0.0.1:9909"
        program_id = PROGRAM

        async def get_finalized_ai_history(self, cursor, genesis):
            return _history("head", 40, 7)

    monkeypatch.setattr(main, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(main, "LocalSolanaReadClient", lambda *args: Reader())
    with TestClient(main.app) as api:
        deadline = monotonic() + 5
        while True:
            response = api.get("/api/v1/ai/on-chain-status")
            assert response.status_code == 200
            if response.json()["sync"] == "ready":
                break
            assert monotonic() < deadline
            sleep(0.02)
        assert response.json()["finalized_slot"] == 40
        assert response.json()["forecast_series_ready"] == 0
        assert (tmp_path / ".runtime/onchain-ai.joblib").is_file()
