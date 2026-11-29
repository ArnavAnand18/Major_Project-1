"""Store unsigned chain-action plans and indexed manufacturer wallets.

Revision ID: 20261022_04
Revises: 20261021_03
Create Date: 2026-10-22
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261022_04"
down_revision: Union[str, Sequence[str], None] = "20261021_03"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("batches", sa.Column("manufacturer_wallet_address", sa.String(length=64), nullable=True))
    op.create_index(
        op.f("ix_batches_manufacturer_wallet_address"),
        "batches",
        ["manufacturer_wallet_address"],
        unique=False,
    )
    op.create_table(
        "chain_action_requests",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("requested_by_actor_id", sa.Uuid(), nullable=False),
        sa.Column("batch_id", sa.Uuid(), nullable=True),
        sa.Column("expected_signer_wallet", sa.String(length=64), nullable=False),
        sa.Column("action_plan", sa.JSON(), nullable=False),
        sa.Column("transaction_signature", sa.String(length=128), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending_signature', 'submitted', 'confirmed', 'cancelled', 'failed')",
            name=op.f("ck_chain_action_requests_chain_action_request_status_valid"),
        ),
        sa.ForeignKeyConstraint(["batch_id"], ["batches.id"], ondelete="RESTRICT", name=op.f("fk_chain_action_requests_batch_id_batches")),
        sa.ForeignKeyConstraint(["requested_by_actor_id"], ["actors.id"], ondelete="RESTRICT", name=op.f("fk_chain_action_requests_requested_by_actor_id_actors")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_chain_action_requests")),
        sa.UniqueConstraint("transaction_signature", name=op.f("uq_chain_action_requests_transaction_signature")),
    )
    op.create_index(op.f("ix_chain_action_requests_batch_id"), "chain_action_requests", ["batch_id"], unique=False)
    op.create_index(op.f("ix_chain_action_requests_requested_by_actor_id"), "chain_action_requests", ["requested_by_actor_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_chain_action_requests_requested_by_actor_id"), table_name="chain_action_requests")
    op.drop_index(op.f("ix_chain_action_requests_batch_id"), table_name="chain_action_requests")
    op.drop_table("chain_action_requests")
    op.drop_index(op.f("ix_batches_manufacturer_wallet_address"), table_name="batches")
    op.drop_column("batches", "manufacturer_wallet_address")
