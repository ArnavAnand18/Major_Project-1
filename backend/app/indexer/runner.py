"""One-shot read-only runner for confirmed local Solana event projection."""

import argparse
import asyncio
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.chain.client import LocalSolanaReadClient
from app.core.config import settings
from app.db.session import create_database_engine
from app.indexer.projector import ChainProjector


@dataclass(frozen=True)
class IndexRunResult:
    """Counts returned by one finite indexing pass."""

    applied: int
    replayed: int


async def run_once(limit: int = 100, batch_pda: str | None = None) -> IndexRunResult:
    """Fetch and project a bounded set of confirmed events from localnet.

    Events are applied in chain order. A missing local actor mapping causes a
    transaction rollback rather than silently creating an authorised identity.
    """

    client = LocalSolanaReadClient(settings.solana_rpc_url, settings.solana_program_id)
    projector = ChainProjector()
    events = await client.get_confirmed_events(limit=limit)
    if batch_pda is not None:
        events = [event for event in events if event.event.batch_pda_address == batch_pda]
    applied = 0
    replayed = 0
    engine = create_database_engine()
    try:
        for event in events:
            snapshot = await client.get_batch_snapshot(event.event.batch_pda_address)
            with Session(engine) as session, session.begin():
                changed = projector.apply(session, event, snapshot)
                projector.update_cursor(
                    session, settings.solana_program_id, event.transaction_signature, event.chain_slot
                )
                if changed:
                    applied += 1
                else:
                    replayed += 1
    finally:
        engine.dispose()
    return IndexRunResult(applied=applied, replayed=replayed)


def main() -> None:
    """Run one bounded pass from the command line without starting a daemon."""

    parser = argparse.ArgumentParser(description="Index confirmed local vaccine-program events once.")
    parser.add_argument("--batch-pda", help="Optionally index one batch only for a focused replay.")
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    result = asyncio.run(run_once(limit=args.limit, batch_pda=args.batch_pda))
    print(f"applied={result.applied} replayed={result.replayed}")


if __name__ == "__main__":
    main()
