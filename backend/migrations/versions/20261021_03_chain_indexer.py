"""Add idempotent local Solana event-indexing state.

Revision ID: 20261021_03
Revises: 20261021_02
Create Date: 2026-10-21
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261021_03"
down_revision: Union[str, Sequence[str], None] = "20261021_02"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_constraint(
        op.f("uq_custody_transfers_transaction_signature_once"),
        "custody_transfers",
        type_="unique",
    )
    op.create_table(
        "indexed_chain_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("transaction_signature", sa.String(length=128), nullable=False),
        sa.Column("event_index", sa.Integer(), nullable=False),
        sa.Column("chain_slot", sa.Integer(), nullable=False),
        sa.Column("event_name", sa.String(length=80), nullable=False),
        sa.Column("batch_pda_address", sa.String(length=64), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("raw_event", sa.JSON(), nullable=False),
        sa.Column("indexed_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_indexed_chain_events")),
        sa.UniqueConstraint("transaction_signature", "event_index", name=op.f("uq_indexed_chain_events_chain_event_once")),
    )
    op.create_index(op.f("ix_indexed_chain_events_chain_slot"), "indexed_chain_events", ["chain_slot"], unique=False)
    op.create_index(op.f("ix_indexed_chain_events_batch_pda_address"), "indexed_chain_events", ["batch_pda_address"], unique=False)
    op.create_table(
        "chain_indexer_cursors",
        sa.Column("program_id", sa.String(length=64), nullable=False),
        sa.Column("last_signature", sa.String(length=128), nullable=True),
        sa.Column("last_slot", sa.Integer(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("CURRENT_TIMESTAMP"), nullable=False),
        sa.PrimaryKeyConstraint("program_id", name=op.f("pk_chain_indexer_cursors")),
    )


def downgrade() -> None:
    op.drop_table("chain_indexer_cursors")
    op.drop_index(op.f("ix_indexed_chain_events_batch_pda_address"), table_name="indexed_chain_events")
    op.drop_index(op.f("ix_indexed_chain_events_chain_slot"), table_name="indexed_chain_events")
    op.drop_table("indexed_chain_events")
    op.create_unique_constraint(
        op.f("uq_custody_transfers_transaction_signature_once"),
        "custody_transfers",
        ["transaction_signature"],
    )
