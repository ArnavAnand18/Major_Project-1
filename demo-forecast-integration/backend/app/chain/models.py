"""Validated values obtained from the local Solana RPC endpoint."""

from dataclasses import dataclass
from datetime import date, datetime


@dataclass(frozen=True)
class BatchSnapshot:
    """Validated, decoded state from an Anchor `Batch` account."""

    pda_address: str
    batch_id: str
    product_code: str
    manufacture_date: date
    expiry_date: date
    initial_quantity: int
    manufacturer: str
    current_custodian: str
    recall_status: bool
    document_hash: str | None
    shipment_locked: bool = False


@dataclass(frozen=True)
class AnchorEvent:
    """A compact event decoded from one successful transaction log."""

    name: str
    batch_pda_address: str
    payload: dict[str, str | int | bool | None]


@dataclass(frozen=True)
class ConfirmedChainEvent:
    """An Anchor event plus the confirmation metadata needed for replay."""

    transaction_signature: str
    event_index: int
    chain_slot: int
    observed_at: datetime
    event: AnchorEvent



@dataclass(frozen=True)
class FinalizedAiHistory:
    """One complete finalized RPC read beginning after the previous cursor."""

    genesis_hash: str
    cursor: str | None
    finalized_slot: int
    finalized_at: datetime
    events: list[ConfirmedChainEvent]
    batches: dict[str, BatchSnapshot]
