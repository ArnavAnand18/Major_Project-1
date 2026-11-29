"""Fast, database-independent checks for core operational schema rules."""

from datetime import date, datetime, timezone
from uuid import uuid4

import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db.base import Base
from app.models.entities import Batch, BenchmarkRun, DemandHistory, Inventory, RedistributionRecommendation
from app.models.entities import Actor, CustodyTransfer, OperationalCheckpoint
from app.models.enums import ActorRole, BenchmarkResult, CheckpointStage, CheckpointStatus, ExecutionMode, RecommendationStatus


@pytest.fixture()
def session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    connection = engine.connect()
    connection.exec_driver_sql("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(connection)
    with Session(connection) as database_session:
        yield database_session
    connection.close()


def create_actor(session: Session, role: ActorRole, name: str) -> Actor:
    actor = Actor(role=role, display_name=name)
    session.add(actor)
    session.flush()
    return actor


def create_batch(session: Session, actor: Actor) -> Batch:
    batch = Batch(
        batch_id="PENTA-TEST-001",
        pda_address="PdaAddressForTestsOnly111111111111111111111111111111",
        product_code="PENTAVALENT",
        manufacture_date=date(2026, 10, 1),
        expiry_date=date(2027, 10, 1),
        initial_quantity=500,
        current_custodian_actor_id=actor.id,
        registered_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
    )
    session.add(batch)
    session.flush()
    return batch


def test_valid_manual_temperature_checkpoint_accepts_inclusive_2_to_8_range(session: Session) -> None:
    manufacturer = create_actor(session, ActorRole.MANUFACTURER, "Test manufacturer")
    batch = create_batch(session, manufacturer)
    checkpoint = OperationalCheckpoint(
        batch_id=batch.id,
        recorded_by_actor_id=manufacturer.id,
        stage=CheckpointStage.MANUFACTURER_RELEASE,
        captured_at=datetime.now(timezone.utc),
        temperature_c=8.0,
        status=CheckpointStatus.IN_RANGE,
    )
    session.add(checkpoint)
    session.commit()


@pytest.mark.parametrize(
    ("temperature_c", "status"),
    [
        (1.9, CheckpointStatus.IN_RANGE),
        (8.1, CheckpointStatus.IN_RANGE),
        (2.0, CheckpointStatus.OUT_OF_RANGE),
        (None, CheckpointStatus.IN_RANGE),
    ],
)
def test_temperature_checkpoint_rejects_status_that_does_not_match_value(
    session: Session, temperature_c: float | None, status: CheckpointStatus
) -> None:
    manufacturer = create_actor(session, ActorRole.MANUFACTURER, "Test manufacturer")
    batch = create_batch(session, manufacturer)
    session.add(
        OperationalCheckpoint(
            batch_id=batch.id,
            recorded_by_actor_id=manufacturer.id,
            stage=CheckpointStage.MANUFACTURER_RELEASE,
            captured_at=datetime.now(timezone.utc),
            temperature_c=temperature_c,
            status=status,
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_transfer_rejects_same_origin_and_destination(session: Session) -> None:
    manufacturer = create_actor(session, ActorRole.MANUFACTURER, "Test manufacturer")
    batch = create_batch(session, manufacturer)
    session.add(
        CustodyTransfer(
            batch_id=batch.id,
            origin_actor_id=manufacturer.id,
            destination_actor_id=manufacturer.id,
            quantity=1,
            expiry_days_at_transfer=365,
            requested_at=datetime.now(timezone.utc),
            confirmed_at=datetime.now(timezone.utc),
            chain_event_id=str(uuid4()),
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_transfer_stores_expiry_days_snapshot(session: Session) -> None:
    manufacturer = create_actor(session, ActorRole.MANUFACTURER, "Test manufacturer")
    distributor = create_actor(session, ActorRole.DISTRIBUTOR, "Test distributor")
    batch = create_batch(session, manufacturer)
    transfer = CustodyTransfer(
        batch_id=batch.id,
        origin_actor_id=manufacturer.id,
        destination_actor_id=distributor.id,
        quantity=500,
        expiry_days_at_transfer=365,
        requested_at=datetime.now(timezone.utc),
        confirmed_at=datetime.now(timezone.utc),
        chain_event_id=str(uuid4()),
    )
    session.add(transfer)
    session.commit()

    assert transfer.expiry_days_at_transfer == 365


def test_batch_rejects_expiry_before_manufacture(session: Session) -> None:
    manufacturer = create_actor(session, ActorRole.MANUFACTURER, "Test manufacturer")
    session.add(
        Batch(
            batch_id="PENTA-TEST-INVALID",
            pda_address="PdaAddressForInvalidTest111111111111111111111111111",
            product_code="PENTAVALENT",
            manufacture_date=date(2027, 10, 2),
            expiry_date=date(2027, 10, 1),
            initial_quantity=500,
            current_custodian_actor_id=manufacturer.id,
            registered_at=datetime.now(timezone.utc),
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_inventory_rejects_negative_stock_and_unknown_centre(session: Session) -> None:
    manufacturer = create_actor(session, ActorRole.MANUFACTURER, "Test manufacturer")
    batch = create_batch(session, manufacturer)
    session.add(
        Inventory(
            centre_actor_id=uuid4(),
            batch_id=batch.id,
            usable_quantity=-1,
            reorder_level=10,
            confirmed_incoming_quantity=0,
            source="simulated",
            updated_at=datetime.now(timezone.utc),
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_demand_history_allows_only_one_record_per_centre_and_month(session: Session) -> None:
    centre = create_actor(session, ActorRole.VACCINATION_CENTRE, "Test centre")
    for _ in range(2):
        session.add(
            DemandHistory(
                centre_actor_id=centre.id,
                period_start=date(2026, 10, 1),
                doses_used=50,
                stockout_flag=False,
                calendar_month=10,
            )
        )
    with pytest.raises(IntegrityError):
        session.commit()


def test_recommendation_rejects_same_source_and_destination(session: Session) -> None:
    centre = create_actor(session, ActorRole.VACCINATION_CENTRE, "Test centre")
    batch = create_batch(session, centre)
    session.add(
        RedistributionRecommendation(
            source_centre_actor_id=centre.id,
            destination_centre_actor_id=centre.id,
            batch_id=batch.id,
            forecast_id=uuid4(),
            recommended_quantity=1,
            projected_shortage_quantity=1,
            source_surplus_quantity=1,
            batch_expiry_date=date(2027, 10, 1),
            rationale="Test only",
            status=RecommendationStatus.PROPOSED,
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()


def test_benchmark_rejects_invalid_conflict_percentage(session: Session) -> None:
    session.add(
        BenchmarkRun(
            workload_size=100,
            writable_account_count=10,
            conflict_group="synthetic-01",
            conflict_level=101,
            execution_mode=ExecutionMode.PARALLEL,
            repetition=1,
            duration_ms=1.0,
            succeeded_transactions=100,
            failed_transactions=0,
            result=BenchmarkResult.SUCCEEDED,
            runner_version="test",
            recorded_at=datetime.now(timezone.utc),
        )
    )
    with pytest.raises(IntegrityError):
        session.commit()
