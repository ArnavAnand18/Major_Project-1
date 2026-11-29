"""Tests for unsigned, role-validated Solana action-plan endpoints."""

from datetime import date, datetime, timezone

from fastapi.testclient import TestClient
from solders.pubkey import Pubkey
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.db.base import Base
from app.db.dependencies import get_session
from app.main import app
from app.routes import chain_actions
from app.chain.models import BatchSnapshot
from app.models.entities import Actor, AuditEvent, Batch, ChainActionRequest
from app.models.enums import ActorRole


ORIGINAL_BATCH_LOOKUP = chain_actions._batch_or_404


def _wallet() -> str:
    return str(Pubkey.new_unique())


def _setup_client() -> tuple[TestClient, object, Actor, Actor, Actor, Actor, Batch]:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    with engine.begin() as connection:
        connection.exec_driver_sql("PRAGMA foreign_keys=ON")
        Base.metadata.create_all(connection)
    with Session(engine) as session:
        manufacturer = Actor(role=ActorRole.MANUFACTURER, display_name="Manufacturer", wallet_address=_wallet())
        distributor = Actor(role=ActorRole.DISTRIBUTOR, display_name="Distributor", wallet_address=_wallet())
        centre = Actor(role=ActorRole.VACCINATION_CENTRE, display_name="Centre", wallet_address=_wallet())
        administrator = Actor(role=ActorRole.ADMINISTRATOR, display_name="Administrator", wallet_address=_wallet())
        session.add_all([manufacturer, distributor, centre, administrator])
        session.flush()
        batch = Batch(
            batch_id="PENTA-ACTION-001",
            pda_address=_wallet(),
            product_code="PENTAVALENT",
            manufacture_date=date(2026, 1, 1),
            expiry_date=date(2027, 1, 1),
            initial_quantity=500,
            manufacturer_wallet_address=manufacturer.wallet_address,
            current_custodian_actor_id=distributor.id,
            registered_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        )
        session.add(batch)
        session.commit()
        for entity in (manufacturer, distributor, centre, administrator, batch):
            session.refresh(entity)

    def override_session():  # type: ignore[no-untyped-def]
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = override_session
    async def direct_chain_batch(batch_id: str, _request: object) -> BatchSnapshot:
        with Session(engine) as session:
            batch = session.scalar(select(Batch).where(Batch.batch_id == batch_id))
            assert batch is not None
            custodian = session.get(Actor, batch.current_custodian_actor_id)
            assert custodian is not None and custodian.wallet_address is not None
            return BatchSnapshot(
                pda_address=batch.pda_address,
                batch_id=batch.batch_id,
                product_code=batch.product_code,
                manufacture_date=batch.manufacture_date,
                expiry_date=batch.expiry_date,
                initial_quantity=batch.initial_quantity,
                manufacturer=batch.manufacturer_wallet_address,
                current_custodian=custodian.wallet_address,
                recall_status=batch.recall_status,
                document_hash=None,
            )
    chain_actions._batch_or_404 = direct_chain_batch
    return TestClient(app), engine, manufacturer, distributor, centre, administrator, batch


def _teardown(engine: object) -> None:
    app.dependency_overrides.clear()
    chain_actions._batch_or_404 = ORIGINAL_BATCH_LOOKUP
    engine.dispose()  # type: ignore[union-attr]


def test_manufacturer_registration_returns_an_unsigned_audited_plan() -> None:
    client, engine, manufacturer, _distributor, _centre, _administrator, _batch = _setup_client()
    try:
        response = client.post(
            "/api/v1/chain-actions/register-batch",
            headers={"X-Actor-ID": str(manufacturer.id)},
            json={
                "batch_id": "PENTA-ACTION-NEW",
                "product_code": "PENTAVALENT",
                "manufacture_date": "2026-02-01",
                "expiry_date": "2027-02-01",
                "initial_quantity": 100,
                "document_hash": "a" * 64,
            },
        )
        with Session(engine) as session:
            action = session.scalar(select(ChainActionRequest))
            audit = session.scalar(select(AuditEvent))
    finally:
        _teardown(engine)

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "pending_signature"
    assert body["instruction"] == "register_batch"
    assert body["requires_wallet_signature"] is True
    assert body["accounts"]["manufacturer"] == manufacturer.wallet_address
    assert body["args"]["batch_id_digest_hex"]
    assert body["accounts"]["manufacturer_inventory"]
    assert body["accounts"]["manufacturer_inventory"] != body["accounts"]["batch"]
    assert "private_key" not in str(body).lower()
    assert action is not None and action.action == "register_batch"
    assert audit is not None and audit.action == "register_batch_requested"


def test_only_current_custodian_can_prepare_a_valid_full_custody_transfer() -> None:
    client, engine, manufacturer, distributor, centre, _administrator, _batch = _setup_client()
    try:
        forbidden = client.post(
            "/api/v1/batches/PENTA-ACTION-001/chain-actions/transfer",
            headers={"X-Actor-ID": str(manufacturer.id)},
            json={"destination_actor_id": str(centre.id)},
        )
        response = client.post(
            "/api/v1/batches/PENTA-ACTION-001/chain-actions/transfer",
            headers={"X-Actor-ID": str(distributor.id)},
            json={"destination_actor_id": str(centre.id)},
        )
    finally:
        _teardown(engine)

    assert forbidden.status_code == 403
    assert response.status_code == 201
    body = response.json()
    assert body["instruction"] == "transfer_custody"
    assert body["accounts"]["current_custodian"] == distributor.wallet_address
    assert body["accounts"]["next_custodian"] == centre.wallet_address
    assert body["args"] == {}


def test_authorised_actor_can_prepare_quantity_transfer_without_trusting_indexed_balance() -> None:
    client, engine, manufacturer, distributor, centre, _administrator, _batch = _setup_client()
    try:
        response = client.post(
            "/api/v1/batches/PENTA-ACTION-001/chain-actions/transfer-quantity",
            headers={"X-Actor-ID": str(manufacturer.id)},
            json={"destination_actor_id": str(centre.id), "quantity": 150},
        )
        invalid_quantity = client.post(
            "/api/v1/batches/PENTA-ACTION-001/chain-actions/transfer-quantity",
            headers={"X-Actor-ID": str(distributor.id)},
            json={"destination_actor_id": str(centre.id), "quantity": 0},
        )
    finally:
        _teardown(engine)

    assert response.status_code == 201
    body = response.json()
    assert body["action"] == "transfer_quantity"
    assert body["instruction"] == "transfer_quantity"
    assert body["accounts"]["source_facility"] == manufacturer.wallet_address
    assert body["accounts"]["destination_facility"] == centre.wallet_address
    assert body["accounts"]["source_inventory"] != body["accounts"]["destination_inventory"]
    assert body["args"] == {"quantity": 150}
    assert invalid_quantity.status_code == 422


def test_only_original_manufacturer_or_administrator_can_prepare_recall() -> None:
    client, engine, manufacturer, distributor, _centre, administrator, _batch = _setup_client()
    try:
        forbidden = client.post(
            "/api/v1/batches/PENTA-ACTION-001/chain-actions/recall",
            headers={"X-Actor-ID": str(distributor.id)},
        )
        manufacturer_recall = client.post(
            "/api/v1/batches/PENTA-ACTION-001/chain-actions/recall",
            headers={"X-Actor-ID": str(manufacturer.id)},
        )
        administrator_recall = client.post(
            "/api/v1/batches/PENTA-ACTION-001/chain-actions/recall",
            headers={"X-Actor-ID": str(administrator.id)},
        )
    finally:
        _teardown(engine)

    assert forbidden.status_code == 403
    assert manufacturer_recall.status_code == 201
    assert administrator_recall.status_code == 201
    assert manufacturer_recall.json()["instruction"] == "set_recall"


def test_recalled_batch_and_invalid_registration_are_rejected() -> None:
    client, engine, manufacturer, distributor, centre, _administrator, batch = _setup_client()
    try:
        with Session(engine) as session:
            stored_batch = session.get(Batch, batch.id)
            assert stored_batch is not None
            stored_batch.recall_status = True
            session.commit()
        transfer = client.post(
            "/api/v1/batches/PENTA-ACTION-001/chain-actions/transfer",
            headers={"X-Actor-ID": str(distributor.id)},
            json={"destination_actor_id": str(centre.id)},
        )
        invalid_registration = client.post(
            "/api/v1/chain-actions/register-batch",
            headers={"X-Actor-ID": str(manufacturer.id)},
            json={
                "batch_id": "PENTA-BAD-DATES",
                "product_code": "PENTAVALENT",
                "manufacture_date": "2027-02-01",
                "expiry_date": "2026-02-01",
                "initial_quantity": 100,
            },
        )
    finally:
        _teardown(engine)

    assert transfer.status_code == 409
    assert invalid_registration.status_code == 422


def test_current_custodian_receives_an_unsigned_immutable_temperature_checkpoint_plan() -> None:
    client, engine, manufacturer, distributor, _centre, _administrator, _batch = _setup_client()
    try:
        forbidden = client.post(
            "/api/v1/batches/PENTA-ACTION-001/chain-actions/temperature-checkpoint",
            headers={"X-Actor-ID": str(manufacturer.id)},
            json={"stage": "manufacturer_release", "public_facility_code": "NCR-MFG-A", "captured_at": "2026-02-01T10:00:00Z", "temperature_c": 5.4, "status": "in_range"},
        )
        response = client.post(
            "/api/v1/batches/PENTA-ACTION-001/chain-actions/temperature-checkpoint",
            headers={"X-Actor-ID": str(distributor.id)},
            json={"stage": "distributor_receipt", "public_facility_code": "NCR-DIST-A", "captured_at": "2026-02-01T10:00:00Z", "temperature_c": 8.9, "status": "out_of_range", "evidence_hash": "cd" * 32},
        )
        with Session(engine) as session:
            action = session.scalar(select(ChainActionRequest).where(ChainActionRequest.action == "record_temperature_checkpoint"))
    finally:
        _teardown(engine)

    assert forbidden.status_code == 403
    assert response.status_code == 201
    body = response.json()
    assert body["instruction"] == "record_temperature_checkpoint"
    assert body["accounts"]["current_custodian"] == distributor.wallet_address
    assert body["accounts"]["checkpoint"]
    assert body["args"]["temperature_tenths"] == 89
    assert action is not None and action.status == "pending_signature"


def test_checkpoint_plan_rejects_mismatched_range_status_and_subsecond_time() -> None:
    client, engine, _manufacturer, distributor, _centre, _administrator, _batch = _setup_client()
    try:
        bad_status = client.post(
            "/api/v1/batches/PENTA-ACTION-001/chain-actions/temperature-checkpoint",
            headers={"X-Actor-ID": str(distributor.id)},
            json={"stage": "distributor_receipt", "captured_at": "2026-02-01T10:00:00Z", "temperature_c": 8.1, "status": "in_range"},
        )
        subsecond = client.post(
            "/api/v1/batches/PENTA-ACTION-001/chain-actions/temperature-checkpoint",
            headers={"X-Actor-ID": str(distributor.id)},
            json={"stage": "distributor_receipt", "captured_at": "2026-02-01T10:00:00.100Z", "temperature_c": 5.0, "status": "in_range"},
        )
    finally:
        _teardown(engine)

    assert bad_status.status_code == 422
    assert subsecond.status_code == 422


def test_only_centre_can_prepare_vial_opening_and_dose_consumption_plans() -> None:
    client, engine, manufacturer, _distributor, centre, _administrator, _batch = _setup_client()
    vial_address = _wallet()
    try:
        forbidden = client.post(
            "/api/v1/batches/PENTA-ACTION-001/chain-actions/vial-opening",
            headers={"X-Actor-ID": str(manufacturer.id)},
        )
        opening = client.post(
            "/api/v1/batches/PENTA-ACTION-001/chain-actions/vial-opening",
            headers={"X-Actor-ID": str(centre.id)},
        )
        consumption = client.post(
            "/api/v1/batches/PENTA-ACTION-001/chain-actions/consume-doses",
            headers={"X-Actor-ID": str(centre.id)},
            json={"vial_opening_address": vial_address, "quantity": 10},
        )
    finally:
        _teardown(engine)

    assert forbidden.status_code == 403
    assert opening.status_code == 201
    opening_body = opening.json()
    assert opening_body["instruction"] == "record_vial_opening"
    assert len(opening_body["args"]["opening_nonce_hex"]) == 64
    assert opening_body["accounts"]["centre"] == centre.wallet_address
    assert consumption.status_code == 201
    consumption_body = consumption.json()
    assert consumption_body["instruction"] == "consume_doses"
    assert consumption_body["accounts"]["vial_opening"] == vial_address
    assert consumption_body["args"] == {"quantity": 10}
