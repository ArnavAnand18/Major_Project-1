"""Read-only local Solana RPC client for application views and AI training.

This module never loads a keypair and has no transaction-submission method.
"""

import re
from datetime import UTC, datetime

from solana.rpc.async_api import AsyncClient
from solana.rpc.commitment import Commitment, Confirmed, Finalized
from solders.pubkey import Pubkey
from solders.signature import Signature

from app.chain.anchor_codec import AnchorDecodeError, decode_batch_account, decode_event_data, decode_inventory_balance
from app.chain.action_plans import derive_inventory
from app.chain.models import AnchorEvent, BatchSnapshot, ConfirmedChainEvent, FinalizedAiHistory


PROGRAM_INVOKE = re.compile(r"^Program (?P<program>[1-9A-HJ-NP-Za-km-z]+) invoke \[\d+\]$")
PROGRAM_COMPLETE = re.compile(r"^Program (?P<program>[1-9A-HJ-NP-Za-km-z]+) (success|failed: .+)$")
PROGRAM_DATA_PREFIX = "Program data: "
AI_EVENT_NAMES = frozenset({"DosesConsumed", "QuantityTransferred"})
RPC_PAGE_SIZE = 100


class FinalizedHistoryUnavailable(ValueError):
    """The RPC could not provide a complete read through the stored cursor."""


class LocalSolanaReadClient:
    """Fetch confirmed state/events only from the configured local RPC endpoint."""

    def __init__(self, rpc_url: str, program_id: str) -> None:
        self.rpc_url = rpc_url
        self.program_id = program_id
        self._program_key = Pubkey.from_string(program_id)

    async def get_batch_snapshot(self, pda_address: str) -> BatchSnapshot:
        """Fetch a batch only after checking program ownership and discriminator."""

        async with AsyncClient(self.rpc_url, commitment=Confirmed) as rpc:
            response = await rpc.get_account_info(
                Pubkey.from_string(pda_address), commitment=Confirmed
            )
        account = response.value
        if account is None:
            raise AnchorDecodeError("Batch PDA does not exist on the configured RPC endpoint.")
        if str(account.owner) != self.program_id:
            raise AnchorDecodeError("Batch PDA is not owned by the configured vaccine program.")
        return decode_batch_account(bytes(account.data), pda_address)

    async def get_transfer_snapshot(self, batch_pda: str, source: str, destination: str) -> tuple[BatchSnapshot, tuple[int, int]]:
        facilities = (source, destination)
        addresses = [Pubkey.from_string(batch_pda), *[
            Pubkey.from_string(derive_inventory(self.program_id, batch_pda, wallet)) for wallet in facilities
        ]]
        async with AsyncClient(self.rpc_url, commitment=Confirmed) as rpc:
            response = await rpc.get_multiple_accounts(addresses, commitment=Confirmed)
        batch, *inventories = response.value
        if batch is None:
            raise AnchorDecodeError("No on-chain batch matches this batch ID.")
        if any(account is not None and account.owner != self._program_key for account in response.value):
            raise AnchorDecodeError("A batch or inventory account has an unexpected program owner.")
        balances = [
            decode_inventory_balance(bytes(account.data), batch_pda, wallet) if account is not None else 0
            for account, wallet in zip(inventories, facilities, strict=True)
        ]
        return decode_batch_account(bytes(batch.data), batch_pda), (balances[0], balances[1])

    async def get_confirmed_events(self, limit: int = 100) -> list[ConfirmedChainEvent]:
        """Read successful program events; no RPC write or wallet is involved."""

        events, _, _ = await self._events_for_address(self._program_key, limit)
        return events

    async def get_batch_transfer_events(
        self, batch_pda: str, limit: int,
    ) -> tuple[list[ConfirmedChainEvent], int, int]:
        """Return quantity transfers from the batch's recent signature window."""
        events, inspected, unavailable = await self._events_for_address(Pubkey.from_string(batch_pda), limit)
        return [
            event for event in events
            if event.event.name == "QuantityTransferred" and event.event.batch_pda_address == batch_pda
        ], inspected, unavailable

    async def get_finalized_ai_history(
        self, cursor: str | None, previous_genesis_hash: str | None,
    ) -> FinalizedAiHistory:
        """Page through finalized program history, leaving cursor changes to the caller."""

        async with AsyncClient(self.rpc_url, commitment=Finalized) as rpc:
            genesis_hash = str((await rpc.get_genesis_hash()).value)
            if genesis_hash != previous_genesis_hash:
                cursor = None
            finalized_slot = (await rpc.get_slot(commitment=Finalized)).value
            timestamp = (await rpc.get_block_time(finalized_slot)).value
            if timestamp is None:
                raise FinalizedHistoryUnavailable("The finalized block time is unavailable.")
            before = None
            signatures = []
            cursor_found = False
            while not cursor_found:
                page = (await rpc.get_signatures_for_address(
                    self._program_key, before=before, limit=RPC_PAGE_SIZE,
                    commitment=Finalized, min_context_slot=finalized_slot,
                )).value
                for item in page:
                    if item.slot > finalized_slot:
                        continue
                    if str(item.signature) == cursor:
                        cursor_found = True
                        break
                    signatures.append(item)
                if cursor_found or len(page) < RPC_PAGE_SIZE:
                    break
                next_page = page[-1].signature
                if next_page == before:
                    raise FinalizedHistoryUnavailable("The finalized history cursor did not advance.")
                before = next_page
            if cursor is not None and not cursor_found:
                raise FinalizedHistoryUnavailable("The previous finalized signature is outside available history.")

            events = []
            for item in reversed(signatures):
                if item.err is not None:
                    continue
                decoded = await self._read_transaction_events(rpc, item.signature, Finalized)
                if decoded is None:
                    raise FinalizedHistoryUnavailable("A finalized transaction's logs or timestamp are unavailable.")
                events.extend(event for event in decoded if event.event.name in AI_EVENT_NAMES)
            batches = {}
            addresses = sorted({event.event.batch_pda_address for event in events})
            for start in range(0, len(addresses), RPC_PAGE_SIZE):
                keys = addresses[start:start + RPC_PAGE_SIZE]
                accounts = (await rpc.get_multiple_accounts(
                    [Pubkey.from_string(key) for key in keys], commitment=Finalized,
                )).value
                for key, account in zip(keys, accounts, strict=True):
                    if account is None or account.owner != self._program_key:
                        raise FinalizedHistoryUnavailable("An AI event's batch account could not be verified.")
                    batches[key] = decode_batch_account(bytes(account.data), key)
            if str((await rpc.get_genesis_hash()).value) != genesis_hash:
                raise FinalizedHistoryUnavailable("The ledger changed during the finalized history read.")
        return FinalizedAiHistory(
            genesis_hash, str(signatures[0].signature) if signatures else cursor,
            finalized_slot, datetime.fromtimestamp(timestamp, tz=UTC), events, batches,
        )

    async def _events_for_address(self, address: Pubkey, limit: int) -> tuple[list[ConfirmedChainEvent], int, int]:
        unavailable = 0
        async with AsyncClient(self.rpc_url, commitment=Confirmed) as rpc:
            signatures = await rpc.get_signatures_for_address(address, limit=limit, commitment=Confirmed)
            results: list[ConfirmedChainEvent] = []
            for signature_info in reversed(signatures.value):
                if signature_info.err is not None:
                    continue
                events = await self._read_transaction_events(rpc, signature_info.signature, Confirmed)
                if events is None:
                    unavailable += 1
                else:
                    results.extend(events)
        return results, len(signatures.value), unavailable

    async def _read_transaction_events(
        self, rpc: AsyncClient, signature: Signature, commitment: Commitment,
    ) -> list[ConfirmedChainEvent] | None:
        response = await rpc.get_transaction(
            signature, encoding="json", commitment=commitment, max_supported_transaction_version=1,
        )
        transaction = response.value
        if transaction is None or transaction.transaction.meta is None:
            return None
        meta = transaction.transaction.meta
        if meta.err is not None:
            return []
        if meta.log_messages is None or transaction.block_time is None or "Log truncated" in meta.log_messages:
            return None
        timestamp = datetime.fromtimestamp(transaction.block_time, tz=UTC)
        return [
            ConfirmedChainEvent(str(signature), event_index, transaction.slot, timestamp, event)
            for event_index, event in enumerate(_target_program_events(meta.log_messages, self.program_id))
        ]


def _target_program_events(log_messages: list[str], program_id: str) -> list[AnchorEvent]:
    """Decode only data logs emitted while the configured program is on top of the call stack."""

    active_programs: list[str] = []
    events = []
    for line in log_messages:
        invoked = PROGRAM_INVOKE.match(line)
        if invoked:
            active_programs.append(invoked.group("program"))
            continue
        completed = PROGRAM_COMPLETE.match(line)
        if completed:
            if active_programs and active_programs[-1] == completed.group("program"):
                active_programs.pop()
            continue
        if active_programs and active_programs[-1] == program_id and line.startswith(PROGRAM_DATA_PREFIX):
            try:
                events.append(decode_event_data(line.removeprefix(PROGRAM_DATA_PREFIX)))
            except AnchorDecodeError:
                continue
    return events
