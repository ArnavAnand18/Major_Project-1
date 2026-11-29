"""Explicitly enrol public test-wallet addresses for a local demo only.

This is not production authentication. It makes the local role mapping visible
and repeatable before the indexer projects a known test flow.
"""

import argparse
import json

from solders.pubkey import Pubkey
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import create_database_engine
from app.models.entities import Actor
from app.models.enums import ActorRole


def enrol(session: Session, wallet: str, role: ActorRole, display_name: str) -> Actor:
    """Enrol one public local-demo wallet and return its local actor record."""

    try:
        Pubkey.from_string(wallet)
    except ValueError as exc:
        raise ValueError(f"{wallet!r} is not a valid Solana public address.") from exc
    existing = session.scalar(select(Actor).where(Actor.wallet_address == wallet))
    if existing is None:
        actor = Actor(wallet_address=wallet, role=role, display_name=display_name, is_active=True)
        session.add(actor)
        return actor
    if existing.role != role:
        raise ValueError(f"Wallet {wallet} is already enrolled with a different role.")
    existing.is_active = True
    return existing


def main() -> None:
    parser = argparse.ArgumentParser(description="Enrol one or more temporary local demo wallets.")
    parser.add_argument("--manufacturer")
    parser.add_argument("--distributor")
    parser.add_argument("--centre", help="Vaccination-centre wallet for vial and dose demo actions.")
    args = parser.parse_args()
    requested = [
        ("manufacturer", args.manufacturer, ActorRole.MANUFACTURER, "Local test manufacturer"),
        ("distributor", args.distributor, ActorRole.DISTRIBUTOR, "Local test distributor"),
        ("centre", args.centre, ActorRole.VACCINATION_CENTRE, "Local test vaccination centre"),
    ]
    if not any(wallet for _name, wallet, _role, _display_name in requested):
        parser.error("provide at least one of --manufacturer, --distributor, or --centre")
    engine = create_database_engine()
    try:
        with Session(engine) as session, session.begin():
            enrolled = {
                name: enrol(session, wallet, role, display_name)
                for name, wallet, role, display_name in requested
                if wallet
            }
            session.flush()
            print(
                json.dumps(
                    {
                        name: {"actor_id": str(actor.id), "wallet": actor.wallet_address, "role": actor.role.value}
                        for name, actor in enrolled.items()
                    }
                )
            )
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
