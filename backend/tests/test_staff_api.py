"""Tests for protected staff traceability and manual checkpoint routes."""

from datetime import date, datetime, timezone

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.dependencies import get_session
from app.main import app
from app.models.entities import Actor, Batch, CustodyTransfer, IndexedChainEvent
from app.models.enums import ActorRole, CheckpointStatus


def _setup_client() -> tuple[TestClient, object, Actor, Actor, Actor, Batch]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        Base.metadata.create_all(connection)
    with Session(engine) as session:
        manufacturer = Actor(role=ActorRole.MANUFACTURER, display_name="Manufacturer")
        distributor = Actor(role=ActorRole.DISTRIBUTOR, display_name="Distributor")
        centre = Actor(
            role=ActorRole.VACCINATION_CENTRE,
            display_name="Vaccination Centre",
            wallet_address="CentreWallet1111111111111111111111111111111111",
        )
        session.add_all([manufacturer, distributor, centre])
        session.flush()
        batch = Batch(
            batch_id="PENTA-STAFF-001",
            pda_address="StaffBatchPda11111111111111111111111111111111111",
            product_code="PENTAVALENT",
            manufacture_date=date(2026, 1, 1),
            expiry_date=date(2027, 1, 1),
            initial_quantity=500,
            current_custodian_actor_id=distributor.id,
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
                chain_event_id="staff-api-transfer-event",
            )
        )
        session.commit()
        session.refresh(manufacturer)
        session.refresh(distributor)
        session.refresh(centre)
        session.refresh(batch)

    def override_session():  # type: ignore[no-untyped-def]
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    return TestClient(app), engine, manufacturer, distributor, centre, batch


def _teardown(engine: object) -> None:
    app.dependency_overrides.clear()
    engine.dispose()  # type: ignore[union-attr]


def test_staff_batch_and_history_require_active_actor() -> None:
    client, engine, _manufacturer, distributor, _centre, _batch = _setup_client()
    try:
        missing_identity = client.get("/api/v1/batches/PENTA-STAFF-001")
        authorised = client.get(
            "/api/v1/batches/PENTA-STAFF-001",
            headers={"X-Actor-ID": str(distributor.id)},
        )
        history = client.get(
            "/api/v1/batches/PENTA-STAFF-001/history",
            headers={"X-Actor-ID": str(distributor.id)},
        )
    finally:
        _teardown(engine)

    assert missing_identity.status_code == 401
    assert authorised.status_code == 200
    assert authorised.json()["pda_address"]
    assert history.status_code == 200
    assert len(history.json()) == 1


def test_direct_checkpoint_writes_are_refused_pending_chain_confirmation() -> None:
    client, engine, _manufacturer, distributor, _centre, _batch = _setup_client()
    try:
        response = client.post(
            "/api/v1/batches/PENTA-STAFF-001/checkpoints",
            headers={"X-Actor-ID": str(distributor.id)},
            json={
                "stage": "distributor_receipt",
                "captured_at": "2026-01-02T10:00:00Z",
                "temperature_c": 5.4,
                "status": "in_range",
                "location_label": "Receiving area",
            },
        )
    finally:
        _teardown(engine)

    assert response.status_code == 409
    assert response.json()["detail"]["error"]["code"] == "checkpoint_requires_chain_confirmation"


def test_direct_checkpoint_route_still_checks_permission_and_payload() -> None:
    client, engine, manufacturer, distributor, _centre, _batch = _setup_client()
    try:
        forbidden = client.post(
            "/api/v1/batches/PENTA-STAFF-001/checkpoints",
            headers={"X-Actor-ID": str(manufacturer.id)},
            json={
                "stage": "manufacturer_release",
                "captured_at": "2026-01-02T10:00:00Z",
                "temperature_c": 5.0,
                "status": "in_range",
            },
        )
        invalid_temperature = client.post(
            "/api/v1/batches/PENTA-STAFF-001/checkpoints",
            headers={"X-Actor-ID": str(distributor.id)},
            json={
                "stage": "distributor_receipt",
                "captured_at": "2026-01-02T10:00:00Z",
                "temperature_c": 8.2,
                "status": "in_range",
            },
        )
    finally:
        _teardown(engine)

    assert forbidden.status_code == 403
    assert invalid_temperature.status_code == 422


def test_centre_activity_returns_only_the_requesting_centres_indexed_chain_events() -> None:
    client, engine, manufacturer, _distributor, centre, batch = _setup_client()
    opened_at = 1_792_800_000
    centre_wallet = centre.wallet_address
    assert centre_wallet is not None
    with Session(engine) as session:  # type: ignore[arg-type]
        session.add_all(
            [
                IndexedChainEvent(
                    transaction_signature="quantity-signature",
                    event_index=0,
                    chain_slot=10,
                    event_name="QuantityTransferred",
                    batch_pda_address=batch.pda_address,
                    observed_at=datetime(2026, 11, 21, tzinfo=timezone.utc),
                    raw_event={
                        "payload": {
                            "source_facility": "DistributorWallet111111111111111111111111111111",
                            "destination_facility": centre_wallet,
                            "quantity": 150,
                            "source_available_after": 350,
                            "destination_available_after": 150,
                            "destination_total_received_after": 150,
                        }
                    },
                ),
                IndexedChainEvent(
                    transaction_signature="opening-signature",
                    event_index=0,
                    chain_slot=11,
                    event_name="VialOpeningRecorded",
                    batch_pda_address=batch.pda_address,
                    observed_at=datetime(2026, 11, 21, tzinfo=timezone.utc),
                    raw_event={
                        "payload": {
                            "vial_opening": "VialOpening111111111111111111111111111111111",
                            "centre": centre_wallet,
                            "opener": centre_wallet,
                            "opened_at": opened_at,
                            "usable_until": opened_at + 3600,
                            "status": 0,
                        }
                    },
                ),
                IndexedChainEvent(
                    transaction_signature="dose-signature",
                    event_index=0,
                    chain_slot=12,
                    event_name="DosesConsumed",
                    batch_pda_address=batch.pda_address,
                    observed_at=datetime(2026, 11, 21, tzinfo=timezone.utc),
                    raw_event={
                        "payload": {
                            "centre": centre_wallet,
                            "vial_opening": "VialOpening111111111111111111111111111111111",
                            "quantity": 5,
                            "available_quantity_after": 145,
                            "consumed_at": opened_at + 100,
                        }
                    },
                ),
            ]
        )
        session.commit()
    try:
        response = client.get(
            "/api/v1/batches/PENTA-STAFF-001/centre-activity",
            headers={"X-Actor-ID": str(centre.id)},
        )
        forbidden = client.get(
            "/api/v1/batches/PENTA-STAFF-001/centre-activity",
            headers={"X-Actor-ID": str(manufacturer.id)},
        )
    finally:
        _teardown(engine)

    assert response.status_code == 200
    body = response.json()
    assert body["latest_indexed_available_quantity"] == 145
    assert body["latest_indexed_slot"] == 12
    assert len(body["balance_observations"]) == 2
    assert len(body["vial_openings"]) == 1
    assert len(body["dose_consumptions"]) == 1
    assert body["dose_consumptions"][0]["quantity"] == 5
    assert "patient" not in str(body).lower()
    assert forbidden.status_code == 403
