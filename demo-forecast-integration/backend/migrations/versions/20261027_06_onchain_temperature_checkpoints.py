"""Link temperature checkpoints to immutable confirmed Solana records.

Revision ID: 20261027_06
Revises: 20261022_05
Create Date: 2026-10-27
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261027_06"
down_revision: Union[str, Sequence[str], None] = "20261022_05"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Nullable values preserve the report-era historical/manual fixtures.
    # All new rows are created by the confirmed-chain projector.
    op.add_column("operational_checkpoints", sa.Column("checkpoint_pda_address", sa.String(length=64), nullable=True))
    op.add_column("operational_checkpoints", sa.Column("transaction_signature", sa.String(length=128), nullable=True))
    op.add_column("operational_checkpoints", sa.Column("chain_event_id", sa.String(length=128), nullable=True))
    op.add_column("operational_checkpoints", sa.Column("chain_slot", sa.Integer(), nullable=True))
    op.create_unique_constraint("checkpoint_pda_once", "operational_checkpoints", ["checkpoint_pda_address"])
    op.create_unique_constraint("checkpoint_event_once", "operational_checkpoints", ["chain_event_id"])


def downgrade() -> None:
    op.drop_constraint("checkpoint_event_once", "operational_checkpoints", type_="unique")
    op.drop_constraint("checkpoint_pda_once", "operational_checkpoints", type_="unique")
    op.drop_column("operational_checkpoints", "chain_slot")
    op.drop_column("operational_checkpoints", "chain_event_id")
    op.drop_column("operational_checkpoints", "transaction_signature")
    op.drop_column("operational_checkpoints", "checkpoint_pda_address")
