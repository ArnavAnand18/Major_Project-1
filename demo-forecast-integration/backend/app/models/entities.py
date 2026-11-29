"""Core operational models.

These tables are an off-chain projection and working record. They do not
replace confirmed Solana custody events or prove physical vaccine conditions.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Optional
from uuid import UUID, uuid4

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Enum, ForeignKey, Integer, JSON, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.enums import (
    ActorRole,
    BenchmarkResult,
    CheckpointStage,
    CheckpointStatus,
    ExecutionMode,
    ModelKind,
    RecommendationDecision,
    RecommendationStatus,
    ReviewStatus,
    RiskLevel,
)


def enum_values(enum_class: type) -> list[str]:
    """Persist stable lowercase enum values rather than Python enum names."""

    return [member.value for member in enum_class]


class Actor(Base):
    """An authorised local prototype organisation or administrator identity."""

    __tablename__ = "actors"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    role: Mapped[ActorRole] = mapped_column(
        Enum(ActorRole, name="actor_role", values_callable=enum_values), nullable=False
    )
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    wallet_address: Mapped[Optional[str]] = mapped_column(String(64), unique=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Batch(Base):
    """Indexed batch state; confirmed on-chain state remains authoritative."""

    __tablename__ = "batches"
    __table_args__ = (
        CheckConstraint("initial_quantity > 0", name="initial_quantity_positive"),
        CheckConstraint("manufacture_date <= expiry_date", name="manufacture_on_or_before_expiry"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    batch_id: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    pda_address: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    product_code: Mapped[str] = mapped_column(String(80), nullable=False)
    manufacture_date: Mapped[date] = mapped_column(Date, nullable=False)
    expiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    initial_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    # This comes from the confirmed on-chain Batch account.  Keeping it lets
    # the API enforce the same manufacturer-recall rule before a wallet is
    # asked to sign an action.
    manufacturer_wallet_address: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    current_custodian_actor_id: Mapped[UUID] = mapped_column(
        ForeignKey("actors.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    recall_status: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    document_hash: Mapped[Optional[str]] = mapped_column(String(128))
    registration_signature: Mapped[Optional[str]] = mapped_column(String(128), unique=True)
    registration_slot: Mapped[Optional[int]] = mapped_column(Integer)
    registered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    indexed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    current_custodian: Mapped[Actor] = relationship(foreign_keys=[current_custodian_actor_id])
    transfers: Mapped[list[CustodyTransfer]] = relationship(back_populates="batch")
    checkpoints: Mapped[list[OperationalCheckpoint]] = relationship(back_populates="batch")
    inventory_records: Mapped[list[Inventory]] = relationship(back_populates="batch")


class ChainActionRequest(Base):
    """An auditable, unsigned plan for a future wallet-signed chain action.

    It intentionally stores public instruction data only.  A browser wallet
    constructs, reviews, signs, and submits the real transaction later.
    """

    __tablename__ = "chain_action_requests"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending_signature', 'submitted', 'confirmed', 'cancelled', 'failed')",
            name="chain_action_request_status_valid",
        ),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="pending_signature")
    requested_by_actor_id: Mapped[UUID] = mapped_column(
        ForeignKey("actors.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    batch_id: Mapped[Optional[UUID]] = mapped_column(
        ForeignKey("batches.id", ondelete="RESTRICT"), index=True
    )
    expected_signer_wallet: Mapped[str] = mapped_column(String(64), nullable=False)
    action_plan: Mapped[dict] = mapped_column(JSON, nullable=False)
    transaction_signature: Mapped[Optional[str]] = mapped_column(String(128), unique=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    requested_by: Mapped[Actor] = relationship(foreign_keys=[requested_by_actor_id])
    batch: Mapped[Optional[Batch]] = relationship(foreign_keys=[batch_id])


class CustodyTransfer(Base):
    """Immutable indexed record of one confirmed custody change."""

    __tablename__ = "custody_transfers"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("origin_actor_id <> destination_actor_id", name="different_actors"),
        UniqueConstraint("chain_event_id", name="chain_event_once"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    batch_id: Mapped[UUID] = mapped_column(ForeignKey("batches.id", ondelete="RESTRICT"), nullable=False, index=True)
    origin_actor_id: Mapped[UUID] = mapped_column(ForeignKey("actors.id", ondelete="RESTRICT"), nullable=False)
    destination_actor_id: Mapped[UUID] = mapped_column(ForeignKey("actors.id", ondelete="RESTRICT"), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    expiry_days_at_transfer: Mapped[int] = mapped_column(Integer, nullable=False)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    confirmed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    transaction_signature: Mapped[Optional[str]] = mapped_column(String(128))
    chain_event_id: Mapped[Optional[str]] = mapped_column(String(128))
    chain_slot: Mapped[Optional[int]] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    batch: Mapped[Batch] = relationship(back_populates="transfers")
    origin_actor: Mapped[Actor] = relationship(foreign_keys=[origin_actor_id])
    destination_actor: Mapped[Actor] = relationship(foreign_keys=[destination_actor_id])


class OperationalCheckpoint(Base):
    """A manually entered external cold-chain or handling checkpoint.

    It records what authorised staff entered. It is deliberately not an IoT
    measurement, potency verdict, or proof of cold-chain compliance.
    """

    __tablename__ = "operational_checkpoints"
    __table_args__ = (
        CheckConstraint(
            "(status = 'in_range' AND temperature_c IS NOT NULL AND temperature_c >= 2.0 AND temperature_c <= 8.0) "
            "OR (status = 'out_of_range' AND temperature_c IS NOT NULL AND (temperature_c < 2.0 OR temperature_c > 8.0)) "
            "OR (status = 'not_recorded' AND temperature_c IS NULL)",
            name="temperature_matches_status",
        ),
        UniqueConstraint("checkpoint_pda_address", name="checkpoint_pda_once"),
        UniqueConstraint("chain_event_id", name="checkpoint_event_once"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    batch_id: Mapped[UUID] = mapped_column(ForeignKey("batches.id", ondelete="RESTRICT"), nullable=False, index=True)
    recorded_by_actor_id: Mapped[UUID] = mapped_column(ForeignKey("actors.id", ondelete="RESTRICT"), nullable=False)
    stage: Mapped[CheckpointStage] = mapped_column(
        Enum(CheckpointStage, name="checkpoint_stage", values_callable=enum_values), nullable=False
    )
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    temperature_c: Mapped[Optional[float]] = mapped_column(Numeric(4, 1))
    status: Mapped[CheckpointStatus] = mapped_column(
        Enum(CheckpointStatus, name="checkpoint_status", values_callable=enum_values), nullable=False
    )
    location_label: Mapped[Optional[str]] = mapped_column(String(160))
    evidence_hash: Mapped[Optional[str]] = mapped_column(String(128))
    notes: Mapped[Optional[str]] = mapped_column(Text)
    # These fields are null only for historical pre-chain checkpoint fixtures.
    # All new observations are projected from a confirmed immutable PDA/event.
    checkpoint_pda_address: Mapped[Optional[str]] = mapped_column(String(64))
    transaction_signature: Mapped[Optional[str]] = mapped_column(String(128))
    chain_event_id: Mapped[Optional[str]] = mapped_column(String(128))
    chain_slot: Mapped[Optional[int]] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    batch: Mapped[Batch] = relationship(back_populates="checkpoints")
    recorded_by_actor: Mapped[Actor] = relationship(foreign_keys=[recorded_by_actor_id])


class Inventory(Base):
    """Current off-chain centre stock for one batch; it is not a chain balance."""

    __tablename__ = "inventory"
    __table_args__ = (
        CheckConstraint("usable_quantity >= 0", name="usable_quantity_nonnegative"),
        CheckConstraint("reorder_level >= 0", name="reorder_level_nonnegative"),
        CheckConstraint("confirmed_incoming_quantity >= 0", name="incoming_quantity_nonnegative"),
        UniqueConstraint("centre_actor_id", "batch_id", name="one_centre_batch_record"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    centre_actor_id: Mapped[UUID] = mapped_column(ForeignKey("actors.id", ondelete="RESTRICT"), nullable=False, index=True)
    batch_id: Mapped[UUID] = mapped_column(ForeignKey("batches.id", ondelete="RESTRICT"), nullable=False, index=True)
    usable_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    reorder_level: Mapped[int] = mapped_column(Integer, nullable=False)
    confirmed_incoming_quantity: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    source: Mapped[str] = mapped_column(String(80), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    centre: Mapped[Actor] = relationship(foreign_keys=[centre_actor_id])
    batch: Mapped[Batch] = relationship(back_populates="inventory_records")


class DemandHistory(Base):
    """Monthly simulated dose-use history used by forecasting models."""

    __tablename__ = "demand_history"
    __table_args__ = (
        CheckConstraint("doses_used >= 0", name="doses_used_nonnegative"),
        CheckConstraint("calendar_month >= 1 AND calendar_month <= 12", name="calendar_month_valid"),
        UniqueConstraint("centre_actor_id", "period_start", name="one_centre_period"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    centre_actor_id: Mapped[UUID] = mapped_column(ForeignKey("actors.id", ondelete="RESTRICT"), nullable=False, index=True)
    period_start: Mapped[date] = mapped_column(Date, nullable=False)
    doses_used: Mapped[int] = mapped_column(Integer, nullable=False)
    stockout_flag: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    calendar_month: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())

    centre: Mapped[Actor] = relationship(foreign_keys=[centre_actor_id])


class ModelVersion(Base):
    """Reproducibility metadata for an AI model or baseline run."""

    __tablename__ = "model_versions"
    __table_args__ = (UniqueConstraint("model_kind", "version_label", name="model_kind_version_once"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    model_kind: Mapped[ModelKind] = mapped_column(Enum(ModelKind, name="model_kind", values_callable=enum_values), nullable=False)
    version_label: Mapped[str] = mapped_column(String(80), nullable=False)
    algorithm: Mapped[str] = mapped_column(String(100), nullable=False)
    data_version: Mapped[str] = mapped_column(String(100), nullable=False)
    feature_version: Mapped[str] = mapped_column(String(100), nullable=False)
    random_seed: Mapped[int] = mapped_column(Integer, nullable=False)
    metrics: Mapped[dict] = mapped_column(JSON, nullable=False)
    trained_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AnomalyResult(Base):
    """Advisory anomaly score for human review; not a fraud or quality verdict."""

    __tablename__ = "anomaly_results"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    transfer_id: Mapped[UUID] = mapped_column(ForeignKey("custody_transfers.id", ondelete="RESTRICT"), nullable=False, unique=True)
    model_version_id: Mapped[UUID] = mapped_column(ForeignKey("model_versions.id", ondelete="RESTRICT"), nullable=False)
    score: Mapped[float] = mapped_column(Numeric(10, 6), nullable=False)
    risk_level: Mapped[RiskLevel] = mapped_column(Enum(RiskLevel, name="risk_level", values_callable=enum_values), nullable=False)
    review_status: Mapped[ReviewStatus] = mapped_column(Enum(ReviewStatus, name="review_status", values_callable=enum_values), nullable=False, default=ReviewStatus.PENDING)
    reviewed_by_actor_id: Mapped[Optional[UUID]] = mapped_column(ForeignKey("actors.id", ondelete="RESTRICT"))
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True))
    review_notes: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Forecast(Base):
    """One model prediction for a vaccination centre and future period."""

    __tablename__ = "forecasts"
    __table_args__ = (
        CheckConstraint("predicted_demand >= 0", name="predicted_demand_nonnegative"),
        CheckConstraint("baseline_prediction >= 0", name="baseline_prediction_nonnegative"),
        UniqueConstraint("centre_actor_id", "forecast_period_start", "model_version_id", name="one_centre_period_model"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    centre_actor_id: Mapped[UUID] = mapped_column(ForeignKey("actors.id", ondelete="RESTRICT"), nullable=False, index=True)
    model_version_id: Mapped[UUID] = mapped_column(ForeignKey("model_versions.id", ondelete="RESTRICT"), nullable=False)
    forecast_period_start: Mapped[date] = mapped_column(Date, nullable=False)
    predicted_demand: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    baseline_prediction: Mapped[float] = mapped_column(Numeric(12, 2), nullable=False)
    model_mae: Mapped[float] = mapped_column(Numeric(12, 4), nullable=False)
    baseline_mae: Mapped[float] = mapped_column(Numeric(12, 4), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class RedistributionRecommendation(Base):
    """Expiry-aware staff proposal; approval never creates a chain transfer."""

    __tablename__ = "redistribution_recommendations"
    __table_args__ = (
        CheckConstraint("recommended_quantity > 0", name="recommended_quantity_positive"),
        CheckConstraint("projected_shortage_quantity > 0", name="shortage_positive"),
        CheckConstraint("source_surplus_quantity > 0", name="surplus_positive"),
        CheckConstraint("source_centre_actor_id <> destination_centre_actor_id", name="different_centres"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    source_centre_actor_id: Mapped[UUID] = mapped_column(ForeignKey("actors.id", ondelete="RESTRICT"), nullable=False)
    destination_centre_actor_id: Mapped[UUID] = mapped_column(ForeignKey("actors.id", ondelete="RESTRICT"), nullable=False)
    batch_id: Mapped[UUID] = mapped_column(ForeignKey("batches.id", ondelete="RESTRICT"), nullable=False)
    forecast_id: Mapped[UUID] = mapped_column(ForeignKey("forecasts.id", ondelete="RESTRICT"), nullable=False)
    recommended_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    projected_shortage_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    source_surplus_quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    batch_expiry_date: Mapped[date] = mapped_column(Date, nullable=False)
    rationale: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[RecommendationStatus] = mapped_column(Enum(RecommendationStatus, name="recommendation_status", values_callable=enum_values), nullable=False, default=RecommendationStatus.PROPOSED)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class RecommendationDecisionRecord(Base):
    """Append-only staff approval or rejection for a redistribution proposal."""

    __tablename__ = "recommendation_decisions"
    __table_args__ = (UniqueConstraint("recommendation_id", name="one_decision_per_recommendation"),)

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    recommendation_id: Mapped[UUID] = mapped_column(ForeignKey("redistribution_recommendations.id", ondelete="RESTRICT"), nullable=False)
    decided_by_actor_id: Mapped[UUID] = mapped_column(ForeignKey("actors.id", ondelete="RESTRICT"), nullable=False)
    decision: Mapped[RecommendationDecision] = mapped_column(Enum(RecommendationDecision, name="recommendation_decision", values_callable=enum_values), nullable=False)
    reason: Mapped[Optional[str]] = mapped_column(Text)
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class AuditEvent(Base):
    """Generic authorised-action audit record for off-chain application actions."""

    __tablename__ = "audit_events"

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    actor_id: Mapped[Optional[UUID]] = mapped_column(ForeignKey("actors.id", ondelete="RESTRICT"))
    action: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_type: Mapped[str] = mapped_column(String(100), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(100), nullable=False)
    details: Mapped[dict] = mapped_column(JSON, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class IndexedChainEvent(Base):
    """One accepted Anchor event, unique within its transaction logs.

    The indexer writes this record in the same database transaction as its
    operational projection. Replaying an already-seen signature/log position
    is therefore harmless.
    """

    __tablename__ = "indexed_chain_events"
    __table_args__ = (
        UniqueConstraint("transaction_signature", "event_index", name="chain_event_once"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    transaction_signature: Mapped[str] = mapped_column(String(128), nullable=False)
    event_index: Mapped[int] = mapped_column(Integer, nullable=False)
    chain_slot: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    event_name: Mapped[str] = mapped_column(String(80), nullable=False)
    batch_pda_address: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    raw_event: Mapped[dict] = mapped_column(JSON, nullable=False)
    indexed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ChainIndexerCursor(Base):
    """Replay cursor for one program and one local RPC source."""

    __tablename__ = "chain_indexer_cursors"

    program_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    last_signature: Mapped[Optional[str]] = mapped_column(String(128))
    last_slot: Mapped[Optional[int]] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class BenchmarkRun(Base):
    """Isolated synthetic serial-versus-parallel benchmark result."""

    __tablename__ = "benchmark_runs"
    __table_args__ = (
        CheckConstraint("workload_size > 0", name="workload_positive"),
        CheckConstraint("writable_account_count > 0", name="writable_accounts_positive"),
        CheckConstraint("conflict_level >= 0 AND conflict_level <= 100", name="conflict_percent_valid"),
        CheckConstraint("repetition >= 1", name="repetition_positive"),
        CheckConstraint("duration_ms >= 0", name="duration_nonnegative"),
    )

    id: Mapped[UUID] = mapped_column(primary_key=True, default=uuid4)
    workload_size: Mapped[int] = mapped_column(Integer, nullable=False)
    writable_account_count: Mapped[int] = mapped_column(Integer, nullable=False)
    conflict_group: Mapped[str] = mapped_column(String(100), nullable=False)
    conflict_level: Mapped[int] = mapped_column(Integer, nullable=False)
    execution_mode: Mapped[ExecutionMode] = mapped_column(Enum(ExecutionMode, name="execution_mode", values_callable=enum_values), nullable=False)
    repetition: Mapped[int] = mapped_column(Integer, nullable=False)
    duration_ms: Mapped[float] = mapped_column(Numeric(14, 3), nullable=False)
    succeeded_transactions: Mapped[int] = mapped_column(Integer, nullable=False)
    failed_transactions: Mapped[int] = mapped_column(Integer, nullable=False)
    result: Mapped[BenchmarkResult] = mapped_column(Enum(BenchmarkResult, name="benchmark_result", values_callable=enum_values), nullable=False)
    runner_version: Mapped[str] = mapped_column(String(100), nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
