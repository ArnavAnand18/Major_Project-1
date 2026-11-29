"""Behaviour tests for the privacy-safe public verification endpoint."""

from datetime import date, datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import Session

from app.db.base import Base
from app.db.dependencies import get_session
from app.main import app
from app.models.entities import Actor, Batch, CustodyTransfer
from app.models.enums import ActorRole


def test_live_health_check_requires_no_database() -> None:
    response = TestClient(app).get("/api/v1/health/live")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert response.headers["X-Request-ID"]


def test_public_batch_verification_exposes_only_approved_fields() -> None:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        Base.metadata.create_all(connection)

    session = Session(engine)
    manufacturer = Actor(role=ActorRole.MANUFACTURER, display_name="Manufacturer")
    distributor = Actor(role=ActorRole.DISTRIBUTOR, display_name="Distributor")
    session.add_all([manufacturer, distributor])
    session.flush()
    batch = Batch(
        batch_id="PENTA-PUBLIC-001",
        pda_address="PdaForPublicVerificationOnly111111111111111111111111",
        product_code="PENTAVALENT",
        manufacture_date=date(2026, 1, 1),
        expiry_date=date(2027, 1, 1),
        initial_quantity=500,
        current_custodian_actor_id=distributor.id,
        recall_status=True,
        registered_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    session.add(batch)
    session.flush()
    session.add(
        CustodyTransfer(
            batch_id=batch.id,
            origin_actor_id=manufacturer.id,
            destination_actor_id=distributor.id,
            quantity=500,
            expiry_days_at_transfer=365,
            requested_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
            confirmed_at=datetime(2026, 1, 2, tzinfo=timezone.utc),
            chain_event_id="public-verification-test-event",
        )
    )
    session.commit()

    def override_session():  # type: ignore[no-untyped-def]
        yield session

    app.dependency_overrides[get_session] = override_session
    try:
        response = TestClient(app).get("/api/v1/public/batches/PENTA-PUBLIC-001")
    finally:
        app.dependency_overrides.clear()
        session.close()
        engine.dispose()

    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == {
        "batch_id", "product_code", "expiry_date", "expiry_status",
        "recall_status", "custody_history_recorded",
    }
    assert payload["recall_status"] is True
    assert payload["custody_history_recorded"] is True
    assert "pda_address" not in payload


def test_public_batch_verification_returns_safe_not_found_error() -> None:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as connection:
        Base.metadata.create_all(connection)
    session = Session(engine)

    def override_session():  # type: ignore[no-untyped-def]
        yield session

    app.dependency_overrides[get_session] = override_session
    try:
        response = TestClient(app).get("/api/v1/public/batches/UNKNOWN")
    finally:
        app.dependency_overrides.clear()
        session.close()
        engine.dispose()

    assert response.status_code == 404
    assert response.json()["detail"]["error"]["code"] == "batch_not_found"
