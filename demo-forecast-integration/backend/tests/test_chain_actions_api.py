"""Tests for unsigned, role-validated Solana action-plan endpoints."""

from datetime import date, datetime, timezone
from shutil import copyfile

import pytest
from fastapi.testclient import TestClient
from solders.pubkey import Pubkey
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from ai.src.anomaly.localnet_transfer import train
from app.core.config import PROJECT_ROOT
from app.db.base import Base
from app.db.dependencies import get_session
from app.main import app
from app.routes import chain_actions, transfer_anomalies
from app.chain.models import AnchorEvent, BatchSnapshot, ConfirmedChainEvent
from app.models.entities import Actor, AuditEvent, Batch, ChainActionRequest
from app.models.enums import ActorRole


ORIGINAL_BATCH_LOOKUP = chain_actions._batch_or_404


def test_staff_anomaly_review_scores_confirmed_quantity_transfers(monkeypatch, tmp_path) -> None:
    fixture_path = tmp_path / "data/fixtures/custody_transfers.csv"
    fixture_path.parent.mkdir(parents=True)
    copyfile(PROJECT_ROOT / "data/fixtures/custody_transfers.csv", fixture_path)
    trained = train(tmp_path)
    monkeypatch.setattr(transfer_anomalies, "_model", lambda: trained)
    client, engine, manufacturer, distributor, _centre, _administrator, batch = _setup_client()
    try:
        monkeypatch.setattr(transfer_anomalies, "_batch_or_404", chain_actions._batch_or_404)

        async def transfers(_self, batch_pda, limit):
            assert batch_pda == batch.pda_address and limit == 25
            event = AnchorEvent("QuantityTransferred", batch_pda, {
                "source_facility": manufacturer.wallet_address,
                "destination_facility": distributor.wallet_address,
                "quantity": 2300,
            })
            return [ConfirmedChainEvent(
                "sample-signature", 0, 101, datetime(2026, 12, 29, tzinfo=timezone.utc), event
            )], 2, 1

        monkeypatch.setattr(transfer_anomalies.LocalSolanaReadClient, "get_batch_transfer_events", transfers)
        endpoint = f"/api/v1/batches/{batch.batch_id}/transfer-anomalies"
        assert client.get(endpoint).status_code in {401, 403}
        response = client.get(endpoint, headers={"X-Actor-ID": str(distributor.id)})
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["training_rows"] == 40_000
        assert body["inspected_signatures"] == 2 and body["unavailable_transactions"] == 1
        result = body["transfers"][0]
        assert result["signature"] == "sample-signature"
        assert result["quantity"] == "2300" and result["expiry_days_at_transfer"] == 3
        assert result["review_priority"] == "high"
        with Session(engine) as session:
            assert session.scalar(select(ChainActionRequest)) is None
    finally:
        _teardown(engine)


@pytest.mark.parametrize("replenishment", [False, True])
def test_forecast_previews_live_stock_and_only_stores_a_current_review(monkeypatch, replenishment) -> None:
    client, engine, manufacturer, distributor, centre, _administrator, batch = _setup_client()
    source_actor = distributor if replenishment else centre
    try:
        with Session(engine) as session:
            destination = Actor(role=ActorRole.VACCINATION_CENTRE, display_name="Receiving centre", wallet_address=_wallet())
            session.add(destination)
            session.commit()
            destination_id, destination_wallet = str(destination.id), destination.wallet_address

        source_stock = 10 if replenishment else 1000
        balances = (source_stock, 0)

        async def snapshot(_self, pda, source, recipient):
            assert (source, recipient) == (source_actor.wallet_address, destination_wallet)
            return BatchSnapshot(
                pda, batch.batch_id, "PENTAVALENT", date(2026, 1, 1), date(2090, 1, 1),
                1000, manufacturer.wallet_address, source, False, None,
            ), balances

        monkeypatch.setattr(chain_actions.LocalSolanaReadClient, "get_transfer_snapshot", snapshot)
        endpoint = f"/api/v1/batches/{batch.batch_id}/forecast-transfer"
        headers = {"X-Actor-ID": str(source_actor.id)}
        payload = {"destination_actor_id": destination_id}
        response = client.post(endpoint, json=payload, headers=headers)
        assert response.status_code == 200, response.text
        preview = response.json()["preview"]
        assert preview["source_stock"] == source_stock and preview["destination_stock"] == 0
        if replenishment:
            assert preview["source_forecast"] is None and preview["source_profile"] is None
            assert preview["destination_forecast"] > source_stock
            assert preview["quantity"] == source_stock
        else:
            assert 0 < preview["quantity"] <= min(source_stock - preview["source_forecast"], preview["destination_forecast"])
        assert "plan" not in response.json()

        balances = (source_stock - 1, 0)
        response = client.post(endpoint, json={**payload, "reviewed": preview}, headers=headers)
        assert response.status_code == 409
        with Session(engine) as session:
            assert session.scalar(select(ChainActionRequest)) is None

        balances = (source_stock, 0)
        response = client.post(endpoint, json={**payload, "reviewed": preview}, headers=headers)
        assert response.status_code == 200, response.text
        plan = response.json()["plan"]
        assert plan["status"] == "pending_signature"
        assert plan["args"] == {"quantity": preview["quantity"]}
        assert plan["accounts"]["destination_facility"] == destination_wallet
        assert plan["expected_signer_wallet"] == source_actor.wallet_address
        with Session(engine) as session:
            audit = session.scalar(select(AuditEvent))
            assert audit.entity_id == plan["request_id"]
            assert audit.details["forecast_review"] == preview
    finally:
        _teardown(engine)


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
    assert body["accounts"]["manufacturer_hold"]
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


def test_distributor_can_prepare_quantity_transfer_but_manufacturer_needs_receipt() -> None:
    client, engine, manufacturer, distributor, centre, _administrator, _batch = _setup_client()
    try:
        path = "/api/v1/batches/PENTA-ACTION-001/chain-actions/transfer-quantity"
        held_for_receipt = client.post(
            path,
            headers={"X-Actor-ID": str(manufacturer.id)},
            json={"destination_actor_id": str(centre.id), "quantity": 150},
        )
        response = client.post(
            path,
            headers={"X-Actor-ID": str(distributor.id)},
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
    assert held_for_receipt.status_code == 409
    assert body["accounts"]["source_facility"] == distributor.wallet_address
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
