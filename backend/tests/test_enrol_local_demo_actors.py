"""Tests for the local public-wallet enrolment helper."""

import pytest
from solders.pubkey import Pubkey
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.enums import ActorRole
from backend.scripts.enrol_local_demo_actors import enrol


def test_enrol_creates_and_reuses_a_matching_public_wallet() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    wallet = str(Pubkey.new_unique())
    with Session(engine) as session:
        first = enrol(session, wallet, ActorRole.MANUFACTURER, "Demo manufacturer")
        session.flush()
        second = enrol(session, wallet, ActorRole.MANUFACTURER, "Ignored on reuse")

        assert first.id == second.id
        assert second.is_active is True
        with pytest.raises(ValueError, match="different role"):
            enrol(session, wallet, ActorRole.DISTRIBUTOR, "Wrong role")
