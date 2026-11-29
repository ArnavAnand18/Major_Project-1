"""Backfill manufacturer wallets from already indexed registration events.

Revision ID: 20261022_05
Revises: 20261022_04
Create Date: 2026-10-22
"""

from typing import Sequence, Union

from alembic import op


revision: str = "20261022_05"
down_revision: Union[str, Sequence[str], None] = "20261022_04"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Only use the immutable event payload that the indexer already validated
    # against the program-owned Batch account.  New registrations populate the
    # column directly in the projector.
    op.execute(
        """
        UPDATE batches AS batch
        SET manufacturer_wallet_address = event.raw_event -> 'payload' ->> 'manufacturer'
        FROM indexed_chain_events AS event
        WHERE batch.manufacturer_wallet_address IS NULL
          AND event.event_name = 'BatchRegistered'
          AND event.batch_pda_address = batch.pda_address
          AND event.raw_event -> 'payload' ->> 'manufacturer' IS NOT NULL
        """
    )


def downgrade() -> None:
    # The original value cannot be distinguished from a value populated by a
    # new registration, so this data backfill is intentionally irreversible.
    pass
