"""Protected requests for future wallet-signed Solana actions.

The API validates the intended action and records a public action plan.  It
never accepts a secret key, signs a transaction, or claims that an unsigned
plan changed on-chain state.
"""

from __future__ import annotations

from datetime import UTC, date, datetime
from secrets import token_bytes
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field, model_validator
from solders.pubkey import Pubkey
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.auth.dependencies import require_active_actor
from app.chain.action_plans import (
    SYSTEM_PROGRAM,
    day_from_unix_epoch,
    derive_authority_config,
    derive_batch,
    derive_inventory,
    derive_open_vial_policy,
    derive_role_assignment,
    derive_temperature_checkpoint,
    derive_vial_opening,
)
from app.chain.anchor_codec import AnchorDecodeError
from app.chain.client import LocalSolanaReadClient
from app.chain.models import BatchSnapshot
from app.core.config import settings
from app.db.dependencies import get_session
from app.models.entities import Actor, AuditEvent, ChainActionRequest
from app.models.enums import ActorRole, CheckpointStage, CheckpointStatus


router = APIRouter(tags=["chain action requests"])
ActorDependency = Annotated[Actor, Depends(require_active_actor)]
SessionDependency = Annotated[Session, Depends(get_session)]


class BatchRegistrationRequest(BaseModel):
    batch_id: str = Field(min_length=1, max_length=64)
    product_code: str = Field(min_length=1, max_length=32)
    manufacture_date: date
    expiry_date: date
    initial_quantity: int = Field(gt=0, le=2**64 - 1)
    document_hash: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")

    @model_validator(mode="after")
    def dates_are_ordered(self) -> "BatchRegistrationRequest":
        if self.manufacture_date > self.expiry_date:
            raise ValueError("manufacture_date cannot be after expiry_date.")
        return self


class TransferCustodyRequest(BaseModel):
    destination_actor_id: UUID


class TransferQuantityRequest(BaseModel):
    """Prepare an on-chain stock movement; the program enforces source balance."""

    destination_actor_id: UUID
    quantity: int = Field(gt=0, le=2**64 - 1)


class ForecastTransferReview(BaseModel):
    forecast_start: date
    expiry: date
    model_version: str
    training_source: str | None = None
    source_profile: UUID | None
    destination_profile: UUID
    source_stock: int = Field(ge=0)
    destination_stock: int = Field(ge=0)
    source_forecast: int | None = Field(ge=0)
    destination_forecast: int = Field(ge=0)
    quantity: int = Field(gt=0)


class ForecastTransferRequest(BaseModel):
    destination_actor_id: UUID
    reviewed: ForecastTransferReview | None = None


class DoseConsumptionRequest(BaseModel):
    vial_opening_address: str = Field(min_length=32, max_length=64)
    quantity: int = Field(gt=0, le=2**64 - 1)


class TemperatureCheckpointRequest(BaseModel):
    """A public, wallet-signable manual point observation.

    Location labels and notes intentionally do not enter the transaction; they
    can reveal operational details and are not needed to validate 2–8 °C.
    """

    stage: CheckpointStage
    public_facility_code: str = Field(min_length=2, max_length=32, pattern=r"^[A-Z0-9_-]+$")
    captured_at: datetime
    temperature_c: float | None = Field(default=None)
    status: CheckpointStatus
    evidence_hash: str | None = Field(default=None, pattern=r"^[0-9a-fA-F]{64}$")

    @model_validator(mode="after")
    def temperature_matches_status(self) -> "TemperatureCheckpointRequest":
        if self.captured_at.tzinfo is None or self.captured_at.utcoffset() is None:
            raise ValueError("captured_at must include a UTC offset.")
        if self.captured_at.microsecond:
            raise ValueError("captured_at must use whole seconds for the on-chain i64 timestamp.")
        if self.status is CheckpointStatus.NOT_RECORDED:
            if self.temperature_c is not None:
                raise ValueError("not_recorded requires temperature_c to be omitted.")
            return self
        if self.temperature_c is None:
            raise ValueError("A temperature is required for in_range or out_of_range.")
        tenths = self.temperature_c * 10
        if not float(tenths).is_integer() or not -3276.8 <= self.temperature_c <= 3276.7:
            raise ValueError("temperature_c must fit a signed tenths-of-a-degree value.")
        if self.status is CheckpointStatus.IN_RANGE and not 2.0 <= self.temperature_c <= 8.0:
            raise ValueError("in_range requires a temperature from 2.0 through 8.0 °C.")
        if self.status is CheckpointStatus.OUT_OF_RANGE and 2.0 <= self.temperature_c <= 8.0:
            raise ValueError("out_of_range requires a temperature below 2.0 or above 8.0 °C.")
        return self


class ChainActionPlanView(BaseModel):
    request_id: UUID
    action: Literal["register_batch", "transfer_custody", "transfer_quantity", "set_recall", "record_temperature_checkpoint", "record_vial_opening", "consume_doses"]
    status: Literal["pending_signature"]
    cluster: Literal["localnet"]
    program_id: str
    expected_signer_wallet: str
    requires_wallet_signature: Literal[True]
    instruction: str
    accounts: dict[str, str]
    args: dict[str, object]
    next_step: str


class LocalDemoActorView(BaseModel):
    actor_id: UUID
    wallet_address: str
    role: ActorRole


def _error(request: Request, code: str, message: str, status_code: int) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={
            "error": {
                "code": code,
                "message": message,
                "request_id": getattr(request.state, "request_id", "unknown"),
            }
        },
    )


def _wallet_for(actor: Actor, request: Request) -> str:
    if actor.wallet_address is None:
        raise _error(
            request,
            "wallet_not_enrolled",
            "This actor has no enrolled public wallet address for a chain action.",
            status.HTTP_409_CONFLICT,
        )
    return actor.wallet_address


@router.get("/local-demo/actors/{wallet_address}", response_model=LocalDemoActorView)
def find_local_demo_actor(wallet_address: str, request: Request, session: SessionDependency) -> LocalDemoActorView:
    """Resolve one enrolled local-demo identity by its public address only."""

    try:
        wallet = str(Pubkey.from_string(wallet_address))
    except ValueError as exc:
        raise _error(request, "invalid_wallet", "The wallet address is not a valid Solana public key.", status.HTTP_422_UNPROCESSABLE_ENTITY) from exc
    actor = session.scalar(select(Actor).where(Actor.wallet_address == wallet, Actor.is_active.is_(True)))
    if actor is None:
        raise _error(request, "wallet_not_enrolled", "This local address is not enrolled yet.", status.HTTP_404_NOT_FOUND)
    return LocalDemoActorView(actor_id=actor.id, wallet_address=wallet, role=actor.role)


def _store_plan(
    session: Session,
    *,
    actor: Actor,
    batch_id: str | None,
    action: str,
    signer: str,
    plan: dict[str, object],
    audit_details: dict[str, object] | None = None,
) -> ChainActionRequest:
    action_request = ChainActionRequest(
        action=action,
        requested_by_actor_id=actor.id,
        # The operational database stores the reviewed request, but never
        # becomes the source of truth for a batch. Batch state is read from
        # localnet directly for every plan.
        batch_id=None,
        expected_signer_wallet=signer,
        action_plan=plan,
    )
    session.add(action_request)
    session.flush()
    session.add(
        AuditEvent(
            actor_id=actor.id,
            action=f"{action}_requested",
            entity_type="chain_action_request",
            entity_id=str(action_request.id),
            details={"batch_id": batch_id or plan["args"].get("batch_id"), "status": "pending_signature", **(audit_details or {})},
            occurred_at=datetime.now(UTC),
        )
    )
    session.commit()
    session.refresh(action_request)
    return action_request


def _view(action_request: ChainActionRequest) -> ChainActionPlanView:
    plan = action_request.action_plan
    return ChainActionPlanView(
        request_id=action_request.id,
        action=action_request.action,  # type: ignore[arg-type]
        status="pending_signature",
        cluster="localnet",
        program_id=plan["program_id"],  # type: ignore[arg-type]
        expected_signer_wallet=action_request.expected_signer_wallet,
        requires_wallet_signature=True,
        instruction=plan["instruction"],  # type: ignore[arg-type]
        accounts=plan["accounts"],  # type: ignore[arg-type]
        args=plan["args"],  # type: ignore[arg-type]
        next_step="Review this public plan in the wallet UI, then construct, simulate, sign, and submit it from the enrolled wallet.",
    )


@router.post("/chain-actions/register-batch", response_model=ChainActionPlanView, status_code=status.HTTP_201_CREATED)
async def request_batch_registration(
    payload: BatchRegistrationRequest,
    request: Request,
    actor: ActorDependency,
    session: SessionDependency,
) -> ChainActionPlanView:
    """Validate a manufacturer request and return an unsigned registration plan."""

    if actor.role is not ActorRole.MANUFACTURER:
        raise _error(request, "forbidden", "Only a manufacturer may request batch registration.", status.HTTP_403_FORBIDDEN)
    signer = _wallet_for(actor, request)
    batch_pda, batch_digest = derive_batch(settings.solana_program_id, payload.batch_id)
    if payload.document_hash is None or int(payload.document_hash, 16) == 0:
        raise _error(request, "evidence_required", "Use Batch verification to submit an evidence file and collect approvals.", 422)
    review, _ = Pubkey.find_program_address(
        [b"batch_review", bytes(Pubkey.from_string(signer)), bytes.fromhex(batch_digest), bytes.fromhex(payload.document_hash)],
        Pubkey.from_string(settings.solana_program_id),
    )
    manufacturer_hold, _ = Pubkey.find_program_address(
        [b"manufacturer_hold", bytes(Pubkey.from_string(signer))],
        Pubkey.from_string(settings.solana_program_id),
    )
    plan: dict[str, object] = {
        "program_id": settings.solana_program_id,
        "instruction": "register_batch",
        "accounts": {
            "manufacturer": signer,
            "role_assignment": derive_role_assignment(settings.solana_program_id, signer),
            "review": str(review),
            "manufacturer_hold": str(manufacturer_hold),
            "batch": batch_pda,
            "manufacturer_inventory": derive_inventory(settings.solana_program_id, batch_pda, signer),
            "system_program": SYSTEM_PROGRAM,
        },
        "args": {
            "batch_id": payload.batch_id,
            "batch_id_digest_hex": batch_digest,
            "product_code": payload.product_code,
            "manufacture_day": day_from_unix_epoch(payload.manufacture_date),
            "expiry_day": day_from_unix_epoch(payload.expiry_date),
            "initial_quantity": payload.initial_quantity,
            "document_hash_hex": payload.document_hash.lower() if payload.document_hash else None,
        },
    }
    return _view(_store_plan(session, actor=actor, batch_id=payload.batch_id, action="register_batch", signer=signer, plan=plan))


async def _batch_or_404(batch_id: str, request: Request) -> BatchSnapshot:
    """Read the authoritative Batch account from localnet, never an indexer."""

    batch_pda, _ = derive_batch(settings.solana_program_id, batch_id)
    try:
        return await LocalSolanaReadClient(settings.solana_rpc_url, settings.solana_program_id).get_batch_snapshot(batch_pda)
    except AnchorDecodeError as exc:
        raise _error(request, "batch_not_found", "No on-chain batch matches this batch ID.", status.HTTP_404_NOT_FOUND) from exc


@router.post("/batches/{batch_id}/chain-actions/transfer", response_model=ChainActionPlanView, status_code=status.HTTP_201_CREATED)
async def request_custody_transfer(
    batch_id: str,
    payload: TransferCustodyRequest,
    request: Request,
    actor: ActorDependency,
    session: SessionDependency,
) -> ChainActionPlanView:
    """Validate a full-custody transfer and return its unsigned Anchor plan."""

    batch = await _batch_or_404(batch_id, request)
    signer = _wallet_for(actor, request)
    if batch.recall_status:
        raise _error(request, "batch_recalled", "A recalled batch cannot be transferred.", status.HTTP_409_CONFLICT)
    if batch.current_custodian != signer:
        raise _error(request, "forbidden", "Only the current on-chain custodian may request this transfer.", status.HTTP_403_FORBIDDEN)
    if batch.shipment_locked:
        raise _error(request, "shipment_on_hold", "The batch cannot move until the distributor receipt and any council review are complete.", 409)
    if actor.role is ActorRole.MANUFACTURER or signer == batch.manufacturer:
        raise _error(request, "shipment_required", "Use Batch verification to dispatch and receive manufacturer shipments.", 409)
    if actor.role not in {ActorRole.MANUFACTURER, ActorRole.DISTRIBUTOR, ActorRole.VACCINATION_CENTRE}:
        raise _error(request, "forbidden", "This actor role cannot transfer custody.", status.HTTP_403_FORBIDDEN)
    destination = session.get(Actor, payload.destination_actor_id)
    if destination is None or not destination.is_active:
        raise _error(request, "destination_not_found", "The destination actor is not active.", status.HTTP_404_NOT_FOUND)
    destination_wallet = _wallet_for(destination, request)
    if destination.id == actor.id or destination.role not in {ActorRole.DISTRIBUTOR, ActorRole.VACCINATION_CENTRE}:
        raise _error(request, "invalid_transfer_destination", "Destination must be a different active distributor or vaccination centre.", status.HTTP_422_UNPROCESSABLE_ENTITY)
    plan: dict[str, object] = {
        "program_id": settings.solana_program_id,
        "instruction": "transfer_custody",
        "accounts": {
            "batch": batch.pda_address,
            "current_custodian": signer,
            "current_role": derive_role_assignment(settings.solana_program_id, signer),
            "next_role": derive_role_assignment(settings.solana_program_id, destination_wallet),
            "next_custodian": destination_wallet,
        },
        "args": {},
    }
    return _view(_store_plan(session, actor=actor, batch_id=batch.batch_id, action="transfer_custody", signer=signer, plan=plan))


@router.post("/batches/{batch_id}/chain-actions/transfer-quantity", response_model=ChainActionPlanView, status_code=status.HTTP_201_CREATED)
async def request_quantity_transfer(
    batch_id: str,
    payload: TransferQuantityRequest,
    request: Request,
    actor: ActorDependency,
    session: SessionDependency,
) -> ChainActionPlanView:
    """Return an unsigned, quantity-aware transfer plan.

    PostgreSQL deliberately does not authorise the source balance.  The
    wallet-signed Solana instruction checks the source Inventory PDA and its
    current balance at execution time.
    """

    batch = await _batch_or_404(batch_id, request)
    signer = _wallet_for(actor, request)
    if batch.recall_status:
        raise _error(request, "batch_recalled", "A recalled batch cannot be transferred.", status.HTTP_409_CONFLICT)
    if actor.role not in {ActorRole.MANUFACTURER, ActorRole.DISTRIBUTOR, ActorRole.VACCINATION_CENTRE}:
        raise _error(request, "forbidden", "This actor role cannot transfer quantity.", status.HTTP_403_FORBIDDEN)
    destination = session.get(Actor, payload.destination_actor_id)
    if destination is None or not destination.is_active:
        raise _error(request, "destination_not_found", "The destination actor is not active.", status.HTTP_404_NOT_FOUND)
    destination_wallet = _wallet_for(destination, request)
    if destination.id == actor.id or destination.role not in {ActorRole.DISTRIBUTOR, ActorRole.VACCINATION_CENTRE}:
        raise _error(request, "invalid_transfer_destination", "Destination must be a different active distributor or vaccination centre.", status.HTTP_422_UNPROCESSABLE_ENTITY)
    if batch.shipment_locked:
        raise _error(request, "shipment_on_hold", "The batch cannot move until the distributor receipt and any council review are complete.", 409)
    if actor.role is ActorRole.MANUFACTURER or signer == batch.manufacturer:
        raise _error(request, "shipment_required", "Use Batch verification to dispatch and receive manufacturer shipments.", 409)
    plan = _quantity_transfer_plan(batch, signer, destination_wallet, payload.quantity)
    return _view(_store_plan(session, actor=actor, batch_id=batch.batch_id, action="transfer_quantity", signer=signer, plan=plan))


def _quantity_transfer_plan(batch: BatchSnapshot, signer: str, destination_wallet: str, quantity: int) -> dict[str, object]:
    return {
        "program_id": settings.solana_program_id,
        "instruction": "transfer_quantity",
        "accounts": {
            "source_facility": signer,
            "source_role": derive_role_assignment(settings.solana_program_id, signer),
            "batch": batch.pda_address,
            "source_inventory": derive_inventory(settings.solana_program_id, batch.pda_address, signer),
            "destination_role": derive_role_assignment(settings.solana_program_id, destination_wallet),
            "destination_facility": destination_wallet,
            # Ordinary staff actions pay from the same enrolled wallet.  The
            # separate account lets local benchmark transactions use isolated
            # temporary fee payers without changing business authority.
            "payer": signer,
            "destination_inventory": derive_inventory(settings.solana_program_id, batch.pda_address, destination_wallet),
            "system_program": SYSTEM_PROGRAM,
        },
        "args": {"quantity": quantity},
    }


@router.post("/batches/{batch_id}/forecast-transfer")
async def forecast_transfer_plan(
    batch_id: str,
    payload: ForecastTransferRequest,
    request: Request,
    actor: ActorDependency,
    session: SessionDependency,
) -> dict:
    """Preview a shipment to a centre, then prepare a reviewed transfer."""
    from app.redistribution_demo import add_months, forecast_transfer
    from solana.exceptions import SolanaRpcException

    if actor.role not in {ActorRole.DISTRIBUTOR, ActorRole.VACCINATION_CENTRE}:
        raise _error(request, "forbidden", "Select an enrolled distributor or vaccination centre.", 403)
    destination = session.get(Actor, payload.destination_actor_id)
    if (destination is None or not destination.is_active or destination.id == actor.id
            or destination.role != ActorRole.VACCINATION_CENTRE):
        raise _error(request, "invalid_forecast_destination", "Choose a different active vaccination centre.", 422)
    signer, destination_wallet = _wallet_for(actor, request), _wallet_for(destination, request)
    if signer == destination_wallet:
        raise _error(request, "invalid_forecast_destination", "The source and destination must use distinct wallets.", 422)
    batch_pda, _ = derive_batch(settings.solana_program_id, batch_id)
    try:
        reader = LocalSolanaReadClient(settings.solana_rpc_url, settings.solana_program_id)
        batch, balances = await reader.get_transfer_snapshot(batch_pda, signer, destination_wallet)
    except AnchorDecodeError as exc:
        raise _error(request, "batch_snapshot_unavailable", str(exc), 409) from exc
    except SolanaRpcException as exc:
        raise _error(request, "localnet_unavailable", "Could not read inventory from the local validator.", 503) from exc
    if batch.shipment_locked:
        raise _error(request, "shipment_on_hold", "The batch cannot move until the distributor receipt and any council review are complete.", 409)
    forecast_start = add_months(datetime.now(UTC).date(), 1)
    if batch.recall_status or batch.expiry_date < forecast_start:
        raise _error(request, "batch_ineligible", "Use an unrecalled batch that is valid at the start of next month.", 409)
    if max(balances) > 2**53 - 1:
        raise _error(request, "stock_out_of_range", "This stock quantity is outside the demo's supported range.", 422)
    models = getattr(request.app.state, "onchain_ai", None)
    replenishment = actor.role == ActorRole.DISTRIBUTOR
    try:
        preview = await run_in_threadpool(
            forecast_transfer, batch.batch_id, forecast_start, batch.expiry_date, balances,
            replenishment=replenishment, snapshot=models.snapshot if models else None, product=batch.product_code,
            source_centre=None if replenishment else (str(actor.id), signer),
            destination_centre=(str(destination.id), destination_wallet),
        )
    except (OSError, ValueError) as exc:
        raise _error(request, "forecast_unavailable", "The saved forecast model or matching synthetic history is unavailable.", 503) from exc
    if payload.reviewed is None:
        return {"preview": preview}
    if any(preview[key] != value for key, value in payload.reviewed.model_dump(mode="json", exclude_unset=True).items()):
        raise _error(request, "forecast_changed", "Stock or the proposal changed. Generate and review a fresh forecast.", 409)
    plan = _quantity_transfer_plan(batch, signer, destination_wallet, preview["quantity"])
    action_request = _store_plan(
        session, actor=actor, batch_id=batch.batch_id, action="transfer_quantity", signer=signer, plan=plan,
        audit_details={"forecast_review": preview, "destination_actor_id": str(destination.id)},
    )
    return {"preview": preview, "plan": _view(action_request)}


@router.post("/batches/{batch_id}/chain-actions/recall", response_model=ChainActionPlanView, status_code=status.HTTP_201_CREATED)
async def request_recall(
    batch_id: str,
    request: Request,
    actor: ActorDependency,
    session: SessionDependency,
) -> ChainActionPlanView:
    """Validate manufacturer/admin recall authority and return an unsigned plan."""

    batch = await _batch_or_404(batch_id, request)
    signer = _wallet_for(actor, request)
    if batch.recall_status:
        raise _error(request, "batch_already_recalled", "This batch is already recalled.", status.HTTP_409_CONFLICT)
    is_manufacturer = actor.role is ActorRole.MANUFACTURER and signer == batch.manufacturer
    is_administrator = actor.role is ActorRole.ADMINISTRATOR
    if not (is_manufacturer or is_administrator):
        raise _error(request, "forbidden", "Only the original manufacturer or an administrator may request recall.", status.HTTP_403_FORBIDDEN)
    plan: dict[str, object] = {
        "program_id": settings.solana_program_id,
        "instruction": "set_recall",
        "accounts": {
            "batch": batch.pda_address,
            "actor": signer,
            "authority_config": derive_authority_config(settings.solana_program_id),
            "actor_role": derive_role_assignment(settings.solana_program_id, signer),
        },
        "args": {},
    }
    return _view(_store_plan(session, actor=actor, batch_id=batch.batch_id, action="set_recall", signer=signer, plan=plan))


@router.post("/batches/{batch_id}/chain-actions/temperature-checkpoint", response_model=ChainActionPlanView, status_code=status.HTTP_201_CREATED)
async def request_temperature_checkpoint(
    batch_id: str,
    payload: TemperatureCheckpointRequest,
    request: Request,
    actor: ActorDependency,
    session: SessionDependency,
) -> ChainActionPlanView:
    """Return an unsigned plan that creates one immutable checkpoint PDA."""

    batch = await _batch_or_404(batch_id, request)
    signer = _wallet_for(actor, request)
    if batch.recall_status:
        raise _error(request, "batch_recalled", "A recalled batch cannot receive a new checkpoint.", status.HTTP_409_CONFLICT)
    if batch.current_custodian != signer:
        raise _error(request, "forbidden", "Only the current on-chain custodian may record a checkpoint.", status.HTTP_403_FORBIDDEN)
    if actor.role not in {ActorRole.MANUFACTURER, ActorRole.DISTRIBUTOR, ActorRole.VACCINATION_CENTRE}:
        raise _error(request, "forbidden", "This actor role cannot record a checkpoint.", status.HTTP_403_FORBIDDEN)
    stage_code = list(CheckpointStage).index(payload.stage)
    status_code = list(CheckpointStatus).index(payload.status)
    temperature_tenths = int(payload.temperature_c * 10) if payload.temperature_c is not None else None
    evidence_hash = payload.evidence_hash.lower() if payload.evidence_hash else None
    checkpoint_pda, checkpoint_digest = derive_temperature_checkpoint(
        settings.solana_program_id, batch.pda_address, signer, stage_code, payload.public_facility_code,
        payload.captured_at, temperature_tenths, status_code, evidence_hash,
    )
    plan: dict[str, object] = {
        "program_id": settings.solana_program_id,
        "instruction": "record_temperature_checkpoint",
        "accounts": {
            "batch": batch.pda_address,
            "current_custodian": signer,
            "current_role": derive_role_assignment(settings.solana_program_id, signer),
            "payer": signer,
            "checkpoint": checkpoint_pda,
            "system_program": SYSTEM_PROGRAM,
        },
        "args": {
            "checkpoint_digest_hex": checkpoint_digest,
            "stage": stage_code,
            "public_facility_code": payload.public_facility_code,
            "captured_at_unix_seconds": int(payload.captured_at.timestamp()),
            "temperature_tenths": temperature_tenths,
            "status": status_code,
            "evidence_hash_hex": evidence_hash,
        },
    }
    return _view(_store_plan(session, actor=actor, batch_id=batch.batch_id, action="record_temperature_checkpoint", signer=signer, plan=plan))


@router.post("/batches/{batch_id}/chain-actions/vial-opening", response_model=ChainActionPlanView, status_code=status.HTTP_201_CREATED)
async def request_vial_opening(batch_id: str, request: Request, actor: ActorDependency, session: SessionDependency) -> ChainActionPlanView:
    batch = await _batch_or_404(batch_id, request)
    signer = _wallet_for(actor, request)
    if actor.role is not ActorRole.VACCINATION_CENTRE:
        raise _error(request, "forbidden", "Only a vaccination centre may record a vial opening.", status.HTTP_403_FORBIDDEN)
    if batch.recall_status:
        raise _error(request, "batch_recalled", "A recalled batch cannot have a vial opening recorded.", status.HTTP_409_CONFLICT)
    opening_nonce = token_bytes(32)
    plan: dict[str, object] = {
        "program_id": settings.solana_program_id,
        "instruction": "record_vial_opening",
        "accounts": {
            "centre": signer,
            "centre_role": derive_role_assignment(settings.solana_program_id, signer),
            "batch": batch.pda_address,
            "centre_inventory": derive_inventory(settings.solana_program_id, batch.pda_address, signer),
            "open_vial_policy": derive_open_vial_policy(settings.solana_program_id),
            "payer": signer,
            "vial_opening": derive_vial_opening(settings.solana_program_id, batch.pda_address, signer, opening_nonce),
            "system_program": SYSTEM_PROGRAM,
        },
        "args": {"opening_nonce_hex": opening_nonce.hex()},
    }
    return _view(_store_plan(session, actor=actor, batch_id=batch.batch_id, action="record_vial_opening", signer=signer, plan=plan))


@router.post("/batches/{batch_id}/chain-actions/consume-doses", response_model=ChainActionPlanView, status_code=status.HTTP_201_CREATED)
async def request_dose_consumption(batch_id: str, payload: DoseConsumptionRequest, request: Request, actor: ActorDependency, session: SessionDependency) -> ChainActionPlanView:
    batch = await _batch_or_404(batch_id, request)
    signer = _wallet_for(actor, request)
    if actor.role is not ActorRole.VACCINATION_CENTRE:
        raise _error(request, "forbidden", "Only a vaccination centre may consume doses.", status.HTTP_403_FORBIDDEN)
    try:
        vial_opening = str(Pubkey.from_string(payload.vial_opening_address))
    except ValueError as exc:
        raise _error(request, "invalid_vial_opening", "The vial-opening address is not a valid Solana public key.", status.HTTP_422_UNPROCESSABLE_ENTITY) from exc
    plan: dict[str, object] = {
        "program_id": settings.solana_program_id,
        "instruction": "consume_doses",
        "accounts": {
            "centre": signer,
            "centre_role": derive_role_assignment(settings.solana_program_id, signer),
            "batch": batch.pda_address,
            "centre_inventory": derive_inventory(settings.solana_program_id, batch.pda_address, signer),
            "vial_opening": vial_opening,
        },
        "args": {"quantity": payload.quantity},
    }
    return _view(_store_plan(session, actor=actor, batch_id=batch.batch_id, action="consume_doses", signer=signer, plan=plan))
