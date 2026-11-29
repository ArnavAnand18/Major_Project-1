"""Read-only local Solana RPC client used by the indexer.

This module never loads a keypair and has no transaction-submission method.
"""

import re
from datetime import UTC, datetime

from solana.rpc.async_api import AsyncClient
from solana.rpc.commitment import Confirmed
from solders.pubkey import Pubkey
from solders.signature import Signature

from app.chain.anchor_codec import AnchorDecodeError, decode_batch_account, decode_event_data
from app.chain.models import BatchSnapshot, ConfirmedChainEvent


PROGRAM_INVOKE = re.compile(r"^Program (?P<program>[1-9A-HJ-NP-Za-km-z]+) invoke \[\d+\]$")
PROGRAM_COMPLETE = re.compile(r"^Program (?P<program>[1-9A-HJ-NP-Za-km-z]+) (success|failed: .+)$")
PROGRAM_DATA_PREFIX = "Program data: "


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

    async def get_confirmed_events(self, limit: int = 100) -> list[ConfirmedChainEvent]:
        """Read successful program events; no RPC write or wallet is involved."""

        async with AsyncClient(self.rpc_url, commitment=Confirmed) as rpc:
            signatures = await rpc.get_signatures_for_address(
                self._program_key, limit=limit, commitment=Confirmed
            )
            results: list[ConfirmedChainEvent] = []
            for signature_info in reversed(signatures.value):
                if signature_info.err is not None:
                    continue
                transaction_response = await rpc.get_transaction(
                    Signature.from_string(str(signature_info.signature)),
                    encoding="json",
                    commitment=Confirmed,
                    max_supported_transaction_version=1,
                )
                transaction = transaction_response.value
                if transaction is None or transaction.transaction.meta is None:
                    continue
                meta = transaction.transaction.meta
                if meta.err is not None or meta.log_messages is None or transaction.block_time is None:
                    continue
                timestamp = datetime.fromtimestamp(transaction.block_time, tz=UTC)
                for event_index, event in enumerate(
                    _target_program_events(meta.log_messages, self.program_id)
                ):
                    results.append(
                        ConfirmedChainEvent(
                            transaction_signature=str(signature_info.signature),
                            event_index=event_index,
                            chain_slot=transaction.slot,
                            observed_at=timestamp,
                            event=event,
                        )
                    )
        return results


def _target_program_events(log_messages: list[str], program_id: str) -> list:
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
