"""Protected staff routes for indexed traceability and manual checkpoints."""

from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.auth.dependencies import require_active_actor
from app.db.dependencies import get_session
from app.models.entities import (
    Actor,
    Batch,
    CustodyTransfer,
    IndexedChainEvent,
    OperationalCheckpoint,
)
from app.models.enums import ActorRole, CheckpointStage, CheckpointStatus


router = APIRouter(prefix="/batches", tags=["staff traceability"])
ActorDependency = Annotated[Actor, Depends(require_active_actor)]
SessionDependency = Annotated[Session, Depends(get_session)]


class StaffBatchView(BaseModel):
    """The private indexed batch view for an authenticated staff actor."""

    batch_id: str
    pda_address: str
    product_code: str
    manufacture_date: str
    expiry_date: str
    initial_quantity: int
    current_custodian_actor_id: UUID
    recall_status: bool
    document_hash: str | None
    registration_signature: str | None
    registration_slot: int | None
    registered_at: datetime


class CustodyHistoryView(BaseModel):
    """One immutable indexed custody change; staff-only operational detail."""

    chain_event_id: str | None
    transaction_signature: str | None
    origin_actor_id: UUID
    destination_actor_id: UUID
    quantity: int
    expiry_days_at_transfer: int
    confirmed_at: datetime
    chain_slot: int | None


class CheckpointCreate(BaseModel):
    """Validated staff-entered observation; it is not a continuous sensor feed."""

    stage: CheckpointStage
    captured_at: datetime
    temperature_c: float | None = Field(default=None)
    status: CheckpointStatus
    location_label: str | None = Field(default=None, max_length=160)
    evidence_hash: str | None = Field(default=None, max_length=128)
    notes: str | None = None

    @model_validator(mode="after")
    def validate_temperature_status(self) -> "CheckpointCreate":
        if self.captured_at.tzinfo is None or self.captured_at.utcoffset() is None:
            raise ValueError("captured_at must include a UTC offset.")
        if self.status is CheckpointStatus.NOT_RECORDED:
            if self.temperature_c is not None:
                raise ValueError("not_recorded requires temperature_c to be omitted.")
        elif self.temperature_c is None:
            raise ValueError("A temperature is required for in_range or out_of_range.")
        elif self.status is CheckpointStatus.IN_RANGE and not 2.0 <= self.temperature_c <= 8.0:
            raise ValueError("in_range requires a temperature from 2.0 through 8.0 °C.")
        elif self.status is CheckpointStatus.OUT_OF_RANGE and 2.0 <= self.temperature_c <= 8.0:
            raise ValueError("out_of_range requires a temperature below 2.0 or above 8.0 °C.")
        return self


class CheckpointView(BaseModel):
    """Private checkpoint record for authorised staff."""

    id: UUID
    recorded_by_actor_id: UUID
    stage: CheckpointStage
    captured_at: datetime
    temperature_c: float | None
    status: CheckpointStatus
    location_label: str | None
    evidence_hash: str | None
    notes: str | None


class CentreBalanceObservationView(BaseModel):
    """One confirmed aggregate balance emitted by the Solana program."""

    event: str
    available_quantity_after: int
    quantity_changed: int
    direction: str
    observed_at: datetime
    transaction_signature: str
    chain_slot: int


class VialOpeningHistoryView(BaseModel):
    """One immutable indexed opening owned by the requesting centre."""

    vial_opening_address: str
    opened_at: datetime
    usable_until: datetime
    status: str
    transaction_signature: str
    chain_slot: int


class DoseConsumptionHistoryView(BaseModel):
    """One aggregate dose-consumption event; it contains no patient data."""

    vial_opening_address: str
    quantity: int
    available_quantity_after: int
    consumed_at: datetime
    transaction_signature: str
    chain_slot: int


class CentreActivityView(BaseModel):
    """Centre-scoped indexed chain activity, which may lag the local validator."""

    batch_id: str
    centre_actor_id: UUID
    centre_wallet_address: str
    latest_indexed_available_quantity: int | None
    latest_indexed_slot: int | None
    balance_observations: list[CentreBalanceObservationView]
    vial_openings: list[VialOpeningHistoryView]
    dose_consumptions: list[DoseConsumptionHistoryView]
    projection_notice: str


def _batch_or_404(session: Session, batch_id: str, request: Request) -> Batch:
    batch = session.scalar(
        select(Batch)
        .options(selectinload(Batch.current_custodian))
        .where(Batch.batch_id == batch_id)
    )
    if batch is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={
                "error": {
                    "code": "batch_not_found",
                    "message": "No indexed batch matches this batch ID.",
                    "request_id": getattr(request.state, "request_id", "unknown"),
                }
            },
        )
    return batch


def _require_checkpoint_permission(actor: Actor, batch: Batch, request: Request) -> None:
    if actor.role is ActorRole.ADMINISTRATOR:
        return
    if batch.current_custodian_actor_id == actor.id:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "error": {
                "code": "forbidden",
                "message": "Only the current custodian or an administrator may record a checkpoint.",
                "request_id": getattr(request.state, "request_id", "unknown"),
            }
        },
    )


def _require_centre_wallet(actor: Actor, request: Request) -> str:
    if actor.role is not ActorRole.VACCINATION_CENTRE:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "error": {
                    "code": "forbidden",
                    "message": "Only a vaccination-centre actor may view centre inventory activity.",
                    "request_id": getattr(request.state, "request_id", "unknown"),
                }
            },
        )
    if actor.wallet_address is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "error": {
                    "code": "centre_wallet_not_enrolled",
                    "message": "This vaccination-centre actor does not have an enrolled wallet.",
                    "request_id": getattr(request.state, "request_id", "unknown"),
                }
            },
        )
    return actor.wallet_address


@router.get("/{batch_id}", response_model=StaffBatchView)
def get_batch(batch_id: str, request: Request, actor: ActorDependency, session: SessionDependency) -> StaffBatchView:
    """Return the private indexed batch view to any active staff actor."""

    batch = _batch_or_404(session, batch_id, request)
    return StaffBatchView(
        batch_id=batch.batch_id,
        pda_address=batch.pda_address,
        product_code=batch.product_code,
        manufacture_date=batch.manufacture_date.isoformat(),
        expiry_date=batch.expiry_date.isoformat(),
        initial_quantity=batch.initial_quantity,
        current_custodian_actor_id=batch.current_custodian_actor_id,
        recall_status=batch.recall_status,
        document_hash=batch.document_hash,
        registration_signature=batch.registration_signature,
        registration_slot=batch.registration_slot,
        registered_at=batch.registered_at,
    )


@router.get("/{batch_id}/history", response_model=list[CustodyHistoryView])
def get_history(batch_id: str, request: Request, actor: ActorDependency, session: SessionDependency) -> list[CustodyHistoryView]:
    """Return indexed custody changes ordered by confirmation time."""

    batch = _batch_or_404(session, batch_id, request)
    transfers = session.scalars(
        select(CustodyTransfer)
        .where(CustodyTransfer.batch_id == batch.id)
        .order_by(CustodyTransfer.confirmed_at, CustodyTransfer.id)
    ).all()
    return [
        CustodyHistoryView(
            chain_event_id=transfer.chain_event_id,
            transaction_signature=transfer.transaction_signature,
            origin_actor_id=transfer.origin_actor_id,
            destination_actor_id=transfer.destination_actor_id,
            quantity=transfer.quantity,
            expiry_days_at_transfer=transfer.expiry_days_at_transfer,
            confirmed_at=transfer.confirmed_at,
            chain_slot=transfer.chain_slot,
        )
        for transfer in transfers
    ]


@router.get("/{batch_id}/centre-activity", response_model=CentreActivityView)
def get_centre_activity(
    batch_id: str,
    request: Request,
    actor: ActorDependency,
    session: SessionDependency,
) -> CentreActivityView:
    """Return only the requesting centre's confirmed aggregate chain activity."""

    centre_wallet = _require_centre_wallet(actor, request)
    batch = _batch_or_404(session, batch_id, request)
    events = session.scalars(
        select(IndexedChainEvent)
        .where(
            IndexedChainEvent.batch_pda_address == batch.pda_address,
            IndexedChainEvent.event_name.in_(("QuantityTransferred", "VialOpeningRecorded", "DosesConsumed")),
        )
        .order_by(
            IndexedChainEvent.chain_slot,
            IndexedChainEvent.transaction_signature,
            IndexedChainEvent.event_index,
        )
    ).all()
    balances: list[CentreBalanceObservationView] = []
    openings: list[VialOpeningHistoryView] = []
    consumptions: list[DoseConsumptionHistoryView] = []
    for event in events:
        payload = event.raw_event.get("payload", {})
        if event.event_name == "QuantityTransferred":
            if payload.get("source_facility") == centre_wallet:
                balances.append(
                    CentreBalanceObservationView(
                        event="quantity_transferred",
                        available_quantity_after=int(payload["source_available_after"]),
                        quantity_changed=int(payload["quantity"]),
                        direction="outbound",
                        observed_at=event.observed_at,
                        transaction_signature=event.transaction_signature,
                        chain_slot=event.chain_slot,
                    )
                )
            elif payload.get("destination_facility") == centre_wallet:
                balances.append(
                    CentreBalanceObservationView(
                        event="quantity_transferred",
                        available_quantity_after=int(payload["destination_available_after"]),
                        quantity_changed=int(payload["quantity"]),
                        direction="inbound",
                        observed_at=event.observed_at,
                        transaction_signature=event.transaction_signature,
                        chain_slot=event.chain_slot,
                    )
                )
        elif event.event_name == "VialOpeningRecorded" and payload.get("centre") == centre_wallet:
            openings.append(
                VialOpeningHistoryView(
                    vial_opening_address=str(payload["vial_opening"]),
                    opened_at=datetime.fromtimestamp(int(payload["opened_at"]), UTC),
                    usable_until=datetime.fromtimestamp(int(payload["usable_until"]), UTC),
                    status="opened",
                    transaction_signature=event.transaction_signature,
                    chain_slot=event.chain_slot,
                )
            )
        elif event.event_name == "DosesConsumed" and payload.get("centre") == centre_wallet:
            quantity = int(payload["quantity"])
            available_after = int(payload["available_quantity_after"])
            consumed_at = datetime.fromtimestamp(int(payload["consumed_at"]), UTC)
            consumptions.append(
                DoseConsumptionHistoryView(
                    vial_opening_address=str(payload["vial_opening"]),
                    quantity=quantity,
                    available_quantity_after=available_after,
                    consumed_at=consumed_at,
                    transaction_signature=event.transaction_signature,
                    chain_slot=event.chain_slot,
                )
            )
            balances.append(
                CentreBalanceObservationView(
                    event="doses_consumed",
                    available_quantity_after=available_after,
                    quantity_changed=quantity,
                    direction="consumed",
                    observed_at=consumed_at,
                    transaction_signature=event.transaction_signature,
                    chain_slot=event.chain_slot,
                )
            )
    latest = balances[-1] if balances else None
    return CentreActivityView(
        batch_id=batch.batch_id,
        centre_actor_id=actor.id,
        centre_wallet_address=centre_wallet,
        latest_indexed_available_quantity=latest.available_quantity_after if latest else None,
        latest_indexed_slot=latest.chain_slot if latest else None,
        balance_observations=balances,
        vial_openings=openings,
        dose_consumptions=consumptions,
        projection_notice=(
            "Confirmed indexed Solana events only. This view may lag localnet and is not a direct RPC balance read."
        ),
    )


@router.get("/{batch_id}/checkpoints", response_model=list[CheckpointView])
def list_checkpoints(batch_id: str, request: Request, actor: ActorDependency, session: SessionDependency) -> list[CheckpointView]:
    """Return private handling observations; never expose these publicly."""

    batch = _batch_or_404(session, batch_id, request)
    checkpoints = session.scalars(
        select(OperationalCheckpoint)
        .where(OperationalCheckpoint.batch_id == batch.id)
        .order_by(OperationalCheckpoint.captured_at, OperationalCheckpoint.id)
    ).all()
    return [_checkpoint_view(checkpoint) for checkpoint in checkpoints]


@router.post("/{batch_id}/checkpoints", status_code=status.HTTP_409_CONFLICT)
def record_checkpoint(
    batch_id: str,
    payload: CheckpointCreate,
    request: Request,
    actor: ActorDependency,
    session: SessionDependency,
) -> None:
    """Refuse direct writes: new temperature observations require chain confirmation.

    This route is retained temporarily so older clients receive an explicit,
    actionable error rather than silently creating an off-chain-only record.
    Historical fixture records remain readable through the GET endpoint.
    """
    batch = _batch_or_404(session, batch_id, request)
    _require_checkpoint_permission(actor, batch, request)
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "error": {
                "code": "checkpoint_requires_chain_confirmation",
                "message": "Create the unsigned temperature-checkpoint plan, have the current custodian sign it, then wait for the indexer to confirm it.",
                "request_id": getattr(request.state, "request_id", "unknown"),
            }
        },
    )


def _checkpoint_view(checkpoint: OperationalCheckpoint) -> CheckpointView:
    return CheckpointView(
        id=checkpoint.id,
        recorded_by_actor_id=checkpoint.recorded_by_actor_id,
        stage=checkpoint.stage,
        captured_at=checkpoint.captured_at,
        temperature_c=float(checkpoint.temperature_c) if checkpoint.temperature_c is not None else None,
        status=checkpoint.status,
        location_label=checkpoint.location_label,
        evidence_hash=checkpoint.evidence_hash,
        notes=checkpoint.notes,
    )
