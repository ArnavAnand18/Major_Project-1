"""Create operational inventory, AI, audit, and benchmark tables.

Revision ID: 20261021_02
Revises: 20261021_01
Create Date: 2026-10-21
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20261021_02"
down_revision: Union[str, Sequence[str], None] = "20261021_01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


model_kind = postgresql.ENUM("anomaly_detection", "demand_forecast", name="model_kind", create_type=False)
risk_level = postgresql.ENUM("low", "medium", "high", name="risk_level", create_type=False)
review_status = postgresql.ENUM("pending", "reviewed", "dismissed", name="review_status", create_type=False)
recommendation_status = postgresql.ENUM("proposed", "approved", "rejected", "superseded", name="recommendation_status", create_type=False)
recommendation_decision = postgresql.ENUM("approved", "rejected", name="recommendation_decision", create_type=False)
execution_mode = postgresql.ENUM("serial", "parallel", name="execution_mode", create_type=False)
benchmark_result = postgresql.ENUM("succeeded", "failed", name="benchmark_result", create_type=False)


def upgrade() -> None:
    for enum_type in (
        model_kind, risk_level, review_status, recommendation_status,
        recommendation_decision, execution_mode, benchmark_result,
    ):
        enum_type.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "inventory",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("centre_actor_id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("usable_quantity", sa.Integer(), nullable=False),
        sa.Column("reorder_level", sa.Integer(), nullable=False),
        sa.Column("confirmed_incoming_quantity", sa.Integer(), server_default=sa.text("0"), nullable=False),
        sa.Column("source", sa.String(length=80), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("usable_quantity >= 0", name=op.f("ck_inventory_usable_quantity_nonnegative")),
        sa.CheckConstraint("reorder_level >= 0", name=op.f("ck_inventory_reorder_level_nonnegative")),
        sa.CheckConstraint("confirmed_incoming_quantity >= 0", name=op.f("ck_inventory_incoming_quantity_nonnegative")),
        sa.ForeignKeyConstraint(["centre_actor_id"], ["actors.id"], name=op.f("fk_inventory_centre_actor_id_actors"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["batch_id"], ["batches.id"], name=op.f("fk_inventory_batch_id_batches"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory")),
        sa.UniqueConstraint("centre_actor_id", "batch_id", name=op.f("uq_inventory_one_centre_batch_record")),
    )
    op.create_index(op.f("ix_inventory_centre_actor_id"), "inventory", ["centre_actor_id"], unique=False)
    op.create_index(op.f("ix_inventory_batch_id"), "inventory", ["batch_id"], unique=False)

    op.create_table(
        "demand_history",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("centre_actor_id", sa.Uuid(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("doses_used", sa.Integer(), nullable=False),
        sa.Column("stockout_flag", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("calendar_month", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.CheckConstraint("doses_used >= 0", name=op.f("ck_demand_history_doses_used_nonnegative")),
        sa.CheckConstraint("calendar_month >= 1 AND calendar_month <= 12", name=op.f("ck_demand_history_calendar_month_valid")),
        sa.ForeignKeyConstraint(["centre_actor_id"], ["actors.id"], name=op.f("fk_demand_history_centre_actor_id_actors"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_demand_history")),
        sa.UniqueConstraint("centre_actor_id", "period_start", name=op.f("uq_demand_history_one_centre_period")),
    )
    op.create_index(op.f("ix_demand_history_centre_actor_id"), "demand_history", ["centre_actor_id"], unique=False)

    op.create_table(
        "model_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("model_kind", model_kind, nullable=False),
        sa.Column("version_label", sa.String(length=80), nullable=False),
        sa.Column("algorithm", sa.String(length=100), nullable=False),
        sa.Column("data_version", sa.String(length=100), nullable=False),
        sa.Column("feature_version", sa.String(length=100), nullable=False),
        sa.Column("random_seed", sa.Integer(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("trained_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_model_versions")),
        sa.UniqueConstraint("model_kind", "version_label", name=op.f("uq_model_versions_model_kind_version_once")),
    )

    op.create_table(
        "anomaly_results",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("transfer_id", sa.Uuid(), nullable=False),
        sa.Column("model_version_id", sa.Uuid(), nullable=False),
        sa.Column("score", sa.Numeric(precision=10, scale=6), nullable=False),
        sa.Column("risk_level", risk_level, nullable=False),
        sa.Column("review_status", review_status, nullable=False),
        sa.Column("reviewed_by_actor_id", sa.Uuid(), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.ForeignKeyConstraint(["transfer_id"], ["custody_transfers.id"], name=op.f("fk_anomaly_results_transfer_id_custody_transfers"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["model_version_id"], ["model_versions.id"], name=op.f("fk_anomaly_results_model_version_id_model_versions"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["reviewed_by_actor_id"], ["actors.id"], name=op.f("fk_anomaly_results_reviewed_by_actor_id_actors"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_anomaly_results")),
        sa.UniqueConstraint("transfer_id", name=op.f("uq_anomaly_results_transfer_id")),
    )

    op.create_table(
        "forecasts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("centre_actor_id", sa.Uuid(), nullable=False),
        sa.Column("model_version_id", sa.Uuid(), nullable=False),
        sa.Column("forecast_period_start", sa.Date(), nullable=False),
        sa.Column("predicted_demand", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("baseline_prediction", sa.Numeric(precision=12, scale=2), nullable=False),
        sa.Column("model_mae", sa.Numeric(precision=12, scale=4), nullable=False),
        sa.Column("baseline_mae", sa.Numeric(precision=12, scale=4), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.CheckConstraint("predicted_demand >= 0", name=op.f("ck_forecasts_predicted_demand_nonnegative")),
        sa.CheckConstraint("baseline_prediction >= 0", name=op.f("ck_forecasts_baseline_prediction_nonnegative")),
        sa.ForeignKeyConstraint(["centre_actor_id"], ["actors.id"], name=op.f("fk_forecasts_centre_actor_id_actors"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["model_version_id"], ["model_versions.id"], name=op.f("fk_forecasts_model_version_id_model_versions"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_forecasts")),
        sa.UniqueConstraint("centre_actor_id", "forecast_period_start", "model_version_id", name=op.f("uq_forecasts_one_centre_period_model")),
    )
    op.create_index(op.f("ix_forecasts_centre_actor_id"), "forecasts", ["centre_actor_id"], unique=False)

    op.create_table(
        "redistribution_recommendations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("source_centre_actor_id", sa.Uuid(), nullable=False),
        sa.Column("destination_centre_actor_id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("forecast_id", sa.Uuid(), nullable=False),
        sa.Column("recommended_quantity", sa.Integer(), nullable=False),
        sa.Column("projected_shortage_quantity", sa.Integer(), nullable=False),
        sa.Column("source_surplus_quantity", sa.Integer(), nullable=False),
        sa.Column("batch_expiry_date", sa.Date(), nullable=False),
        sa.Column("rationale", sa.Text(), nullable=False),
        sa.Column("status", recommendation_status, nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.CheckConstraint("recommended_quantity > 0", name=op.f("ck_redistribution_recommendations_recommended_quantity_positive")),
        sa.CheckConstraint("projected_shortage_quantity > 0", name=op.f("ck_redistribution_recommendations_shortage_positive")),
        sa.CheckConstraint("source_surplus_quantity > 0", name=op.f("ck_redistribution_recommendations_surplus_positive")),
        sa.CheckConstraint("source_centre_actor_id <> destination_centre_actor_id", name=op.f("ck_redistribution_recommendations_different_centres")),
        sa.ForeignKeyConstraint(["source_centre_actor_id"], ["actors.id"], name=op.f("fk_redistribution_recommendations_source_centre_actor_id_actors"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["destination_centre_actor_id"], ["actors.id"], name=op.f("fk_redistribution_recommendations_destination_centre_actor_id_actors"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["batch_id"], ["batches.id"], name=op.f("fk_redistribution_recommendations_batch_id_batches"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["forecast_id"], ["forecasts.id"], name=op.f("fk_redistribution_recommendations_forecast_id_forecasts"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_redistribution_recommendations")),
    )

    op.create_table(
        "recommendation_decisions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("recommendation_id", sa.Uuid(), nullable=False),
        sa.Column("decided_by_actor_id", sa.Uuid(), nullable=False),
        sa.Column("decision", recommendation_decision, nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["recommendation_id"], ["redistribution_recommendations.id"], name=op.f("fk_recommendation_decisions_recommendation_id_redistribution_recommendations"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["decided_by_actor_id"], ["actors.id"], name=op.f("fk_recommendation_decisions_decided_by_actor_id_actors"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_recommendation_decisions")),
        sa.UniqueConstraint("recommendation_id", name=op.f("uq_recommendation_decisions_one_decision_per_recommendation")),
    )

    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("action", sa.String(length=100), nullable=False),
        sa.Column("entity_type", sa.String(length=100), nullable=False),
        sa.Column("entity_id", sa.String(length=100), nullable=False),
        sa.Column("details", sa.JSON(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["actor_id"], ["actors.id"], name=op.f("fk_audit_events_actor_id_actors"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_events")),
    )

    op.create_table(
        "benchmark_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("workload_size", sa.Integer(), nullable=False),
        sa.Column("writable_account_count", sa.Integer(), nullable=False),
        sa.Column("conflict_group", sa.String(length=100), nullable=False),
        sa.Column("conflict_level", sa.Integer(), nullable=False),
        sa.Column("execution_mode", execution_mode, nullable=False),
        sa.Column("repetition", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Numeric(precision=14, scale=3), nullable=False),
        sa.Column("succeeded_transactions", sa.Integer(), nullable=False),
        sa.Column("failed_transactions", sa.Integer(), nullable=False),
        sa.Column("result", benchmark_result, nullable=False),
        sa.Column("runner_version", sa.String(length=100), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("workload_size > 0", name=op.f("ck_benchmark_runs_workload_positive")),
        sa.CheckConstraint("writable_account_count > 0", name=op.f("ck_benchmark_runs_writable_accounts_positive")),
        sa.CheckConstraint("conflict_level >= 0 AND conflict_level <= 100", name=op.f("ck_benchmark_runs_conflict_percent_valid")),
        sa.CheckConstraint("repetition >= 1", name=op.f("ck_benchmark_runs_repetition_positive")),
        sa.CheckConstraint("duration_ms >= 0", name=op.f("ck_benchmark_runs_duration_nonnegative")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_benchmark_runs")),
    )


def downgrade() -> None:
    op.drop_table("benchmark_runs")
    op.drop_table("audit_events")
    op.drop_table("recommendation_decisions")
    op.drop_table("redistribution_recommendations")
    op.drop_index(op.f("ix_forecasts_centre_actor_id"), table_name="forecasts")
    op.drop_table("forecasts")
    op.drop_table("anomaly_results")
    op.drop_table("model_versions")
    op.drop_index(op.f("ix_demand_history_centre_actor_id"), table_name="demand_history")
    op.drop_table("demand_history")
    op.drop_index(op.f("ix_inventory_batch_id"), table_name="inventory")
    op.drop_index(op.f("ix_inventory_centre_actor_id"), table_name="inventory")
    op.drop_table("inventory")
    for enum_type in (
        benchmark_result, execution_mode, recommendation_decision,
        recommendation_status, review_status, risk_level, model_kind,
    ):
        enum_type.drop(op.get_bind(), checkfirst=True)
