"""Create core off-chain traceability and manual checkpoint tables.

Revision ID: 20261021_01
Revises:
Create Date: 2026-10-21
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20261021_01"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


actor_role = postgresql.ENUM(
    "manufacturer", "distributor", "vaccination_centre", "administrator", name="actor_role", create_type=False
)
checkpoint_stage = postgresql.ENUM(
    "manufacturer_release", "distributor_receipt", "distributor_dispatch", "centre_receipt", name="checkpoint_stage", create_type=False
)
checkpoint_status = postgresql.ENUM(
    "in_range", "out_of_range", "not_recorded", name="checkpoint_status", create_type=False
)


def upgrade() -> None:
    actor_role.create(op.get_bind(), checkfirst=True)
    checkpoint_stage.create(op.get_bind(), checkfirst=True)
    checkpoint_status.create(op.get_bind(), checkfirst=True)

    op.create_table(
        "actors",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("role", actor_role, nullable=False),
        sa.Column("display_name", sa.String(length=160), nullable=False),
        sa.Column("wallet_address", sa.String(length=64), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_actors")),
        sa.UniqueConstraint("wallet_address", name=op.f("uq_actors_wallet_address")),
    )
    op.create_table(
        "batches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.String(length=100), nullable=False),
        sa.Column("pda_address", sa.String(length=64), nullable=False),
        sa.Column("product_code", sa.String(length=80), nullable=False),
        sa.Column("manufacture_date", sa.Date(), nullable=False),
        sa.Column("expiry_date", sa.Date(), nullable=False),
        sa.Column("initial_quantity", sa.Integer(), nullable=False),
        sa.Column("current_custodian_actor_id", sa.Uuid(), nullable=False),
        sa.Column("recall_status", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("document_hash", sa.String(length=128), nullable=True),
        sa.Column("registration_signature", sa.String(length=128), nullable=True),
        sa.Column("registration_slot", sa.Integer(), nullable=True),
        sa.Column("registered_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("indexed_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.CheckConstraint("initial_quantity > 0", name=op.f("ck_batches_initial_quantity_positive")),
        sa.CheckConstraint("manufacture_date <= expiry_date", name=op.f("ck_batches_manufacture_on_or_before_expiry")),
        sa.ForeignKeyConstraint(["current_custodian_actor_id"], ["actors.id"], name=op.f("fk_batches_current_custodian_actor_id_actors"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_batches")),
        sa.UniqueConstraint("batch_id", name=op.f("uq_batches_batch_id")),
        sa.UniqueConstraint("pda_address", name=op.f("uq_batches_pda_address")),
        sa.UniqueConstraint("registration_signature", name=op.f("uq_batches_registration_signature")),
    )
    op.create_index(op.f("ix_batches_current_custodian_actor_id"), "batches", ["current_custodian_actor_id"], unique=False)
    op.create_table(
        "custody_transfers",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("origin_actor_id", sa.Uuid(), nullable=False),
        sa.Column("destination_actor_id", sa.Uuid(), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("expiry_days_at_transfer", sa.Integer(), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("transaction_signature", sa.String(length=128), nullable=True),
        sa.Column("chain_event_id", sa.String(length=128), nullable=True),
        sa.Column("chain_slot", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.CheckConstraint("quantity > 0", name=op.f("ck_custody_transfers_quantity_positive")),
        sa.CheckConstraint("origin_actor_id <> destination_actor_id", name=op.f("ck_custody_transfers_different_actors")),
        sa.ForeignKeyConstraint(["batch_id"], ["batches.id"], name=op.f("fk_custody_transfers_batch_id_batches"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["origin_actor_id"], ["actors.id"], name=op.f("fk_custody_transfers_origin_actor_id_actors"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["destination_actor_id"], ["actors.id"], name=op.f("fk_custody_transfers_destination_actor_id_actors"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_custody_transfers")),
        sa.UniqueConstraint("transaction_signature", name=op.f("uq_custody_transfers_transaction_signature_once")),
        sa.UniqueConstraint("chain_event_id", name=op.f("uq_custody_transfers_chain_event_once")),
    )
    op.create_index(op.f("ix_custody_transfers_batch_id"), "custody_transfers", ["batch_id"], unique=False)
    op.create_table(
        "operational_checkpoints",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=False),
        sa.Column("recorded_by_actor_id", sa.Uuid(), nullable=False),
        sa.Column("stage", checkpoint_stage, nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("temperature_c", sa.Numeric(precision=4, scale=1), nullable=True),
        sa.Column("status", checkpoint_status, nullable=False),
        sa.Column("location_label", sa.String(length=160), nullable=True),
        sa.Column("evidence_hash", sa.String(length=128), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.CheckConstraint(
            "(status = 'in_range' AND temperature_c IS NOT NULL AND temperature_c >= 2.0 AND temperature_c <= 8.0) "
            "OR (status = 'out_of_range' AND temperature_c IS NOT NULL AND (temperature_c < 2.0 OR temperature_c > 8.0)) "
            "OR (status = 'not_recorded' AND temperature_c IS NULL)",
            name=op.f("ck_operational_checkpoints_temperature_matches_status"),
        ),
        sa.ForeignKeyConstraint(["batch_id"], ["batches.id"], name=op.f("fk_operational_checkpoints_batch_id_batches"), ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["recorded_by_actor_id"], ["actors.id"], name=op.f("fk_operational_checkpoints_recorded_by_actor_id_actors"), ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operational_checkpoints")),
    )
    op.create_index(op.f("ix_operational_checkpoints_batch_id"), "operational_checkpoints", ["batch_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_operational_checkpoints_batch_id"), table_name="operational_checkpoints")
    op.drop_table("operational_checkpoints")
    op.drop_index(op.f("ix_custody_transfers_batch_id"), table_name="custody_transfers")
    op.drop_table("custody_transfers")
    op.drop_index(op.f("ix_batches_current_custodian_actor_id"), table_name="batches")
    op.drop_table("batches")
    op.drop_table("actors")
    checkpoint_status.drop(op.get_bind(), checkfirst=True)
    checkpoint_stage.drop(op.get_bind(), checkfirst=True)
    actor_role.drop(op.get_bind(), checkfirst=True)
