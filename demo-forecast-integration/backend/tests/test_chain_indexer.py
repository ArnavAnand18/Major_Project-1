"""Unit tests for strict Anchor decoding and idempotent projections."""

import base64
import struct
import asyncio
from datetime import UTC, date, datetime
from types import SimpleNamespace

import pytest
from solders.pubkey import Pubkey
from solders.signature import Signature
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.chain.anchor_codec import (
    AnchorDecodeError,
    BATCH_ACCOUNT_DISCRIMINATOR,
    EVENT_DISCRIMINATORS,
    decode_batch_account,
    decode_event_data,
)
from app.chain.models import AnchorEvent, BatchSnapshot, ConfirmedChainEvent
from app.chain import client as chain_client
from app.db.base import Base
from app.indexer.projector import ChainProjector, ProjectionError
from app.models.entities import Actor, Batch, CustodyTransfer, IndexedChainEvent, OperationalCheckpoint
from app.models.enums import ActorRole, CheckpointStatus


def _pubkey() -> str:
    return str(Pubkey.new_unique())


def _batch_bytes(manufacturer: str, custodian: str) -> bytes:
    def borsh_string(value: str) -> bytes:
        encoded = value.encode("utf-8")
        return struct.pack("<I", len(encoded)) + encoded

    return b"".join(
        [
            BATCH_ACCOUNT_DISCRIMINATOR,
            borsh_string("PENTA-LOCAL-001"),
            borsh_string("PENTAVALENT"),
            struct.pack("<i", 20_000),
            struct.pack("<i", 20_730),
            struct.pack("<Q", 500),
            bytes(Pubkey.from_string(manufacturer)),
            bytes(Pubkey.from_string(custodian)),
            b"\x01",  # recalled
            b"\x00",  # no document hash
            b"\x01",  # bump
            b"\x01",  # account version
            bytes(30),
        ]
    )


def _confirmed_event(name: str, pda: str, payload: dict[str, str | int | bool | None], index: int) -> ConfirmedChainEvent:
    return ConfirmedChainEvent(
        transaction_signature=f"signature-{index}",
        event_index=index,
        chain_slot=123 + index,
        observed_at=datetime(2026, 10, 21, tzinfo=UTC),
        event=AnchorEvent(name=name, batch_pda_address=pda, payload=payload),
    )


def test_batch_decoder_rejects_wrong_anchor_discriminator() -> None:
    with pytest.raises(AnchorDecodeError):
        decode_batch_account(bytes(120), _pubkey())


def test_batch_decoder_reads_expected_anchor_layout() -> None:
    manufacturer, custodian, pda = _pubkey(), _pubkey(), _pubkey()
    snapshot = decode_batch_account(_batch_bytes(manufacturer, custodian), pda)

    assert snapshot.batch_id == "PENTA-LOCAL-001"
    assert snapshot.manufacture_date == date(2024, 10, 4)
    assert snapshot.expiry_date == date(2026, 10, 4)
    assert snapshot.current_custodian == custodian
    assert snapshot.recall_status is True


def test_batch_decoder_allows_only_zero_filled_anchor_account_padding() -> None:
    manufacturer, custodian, pda = _pubkey(), _pubkey(), _pubkey()
    assert decode_batch_account(_batch_bytes(manufacturer, custodian) + bytes(40), pda).batch_id
    with pytest.raises(AnchorDecodeError):
        decode_batch_account(_batch_bytes(manufacturer, custodian) + b"\x01", pda)


def test_event_decoder_reads_only_exact_known_event_shape() -> None:
    discriminator = next(key for key, value in EVENT_DISCRIMINATORS.items() if value == "CustodyTransferred")
    batch, previous, next_custodian = _pubkey(), _pubkey(), _pubkey()
    encoded = base64.b64encode(
        discriminator
        + bytes(Pubkey.from_string(batch))
        + bytes(Pubkey.from_string(previous))
        + bytes(Pubkey.from_string(next_custodian))
        + struct.pack("<Q", 500)
        + struct.pack("<i", 20_730)
        + struct.pack("<I", len(b"PENTA-LOCAL-001"))
        + b"PENTA-LOCAL-001"
    ).decode("ascii")

    event = decode_event_data(encoded)

    assert event.name == "CustodyTransferred"
    assert event.batch_pda_address == batch
    assert event.payload["previous_custodian"] == previous
    assert event.payload["next_custodian"] == next_custodian
    assert event.payload["batch_id"] == "PENTA-LOCAL-001"


def test_event_decoder_reads_quantity_transfer_shape() -> None:
    discriminator = next(key for key, value in EVENT_DISCRIMINATORS.items() if value == "QuantityTransferred")
    batch, source, destination = _pubkey(), _pubkey(), _pubkey()
    encoded = base64.b64encode(
        discriminator
        + bytes(Pubkey.from_string(batch))
        + bytes(Pubkey.from_string(source))
        + bytes(Pubkey.from_string(destination))
        + struct.pack("<Q", 150)
        + struct.pack("<Q", 350)
        + struct.pack("<Q", 150)
        + struct.pack("<Q", 150)
    ).decode("ascii")

    event = decode_event_data(encoded)

    assert event.name == "QuantityTransferred"
    assert event.batch_pda_address == batch
    assert event.payload["source_facility"] == source
    assert event.payload["destination_facility"] == destination
    assert event.payload["quantity"] == 150
    assert event.payload["source_available_after"] == 350


def test_batch_history_reads_confirmed_logs_and_reports_missing_details(monkeypatch) -> None:
    batch, other_batch, program, source, destination = (_pubkey() for _ in range(5))
    signatures = [Signature.from_bytes(bytes([value]) * 64) for value in (1, 2, 3)]
    event_tag = next(key for key, value in EVENT_DISCRIMINATORS.items() if value == "QuantityTransferred")

    def event_log(batch_key):
        data = event_tag + b"".join(bytes(Pubkey.from_string(key)) for key in (batch_key, source, destination))
        return "Program data: " + base64.b64encode(data + struct.pack("<4Q", 150, 350, 150, 150)).decode()

    class Rpc:
        def __init__(self, _url, *, commitment):
            assert commitment == "confirmed"

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        async def get_signatures_for_address(self, address, *, limit, commitment):
            assert str(address) == batch and limit == 25 and commitment == "confirmed"
            return SimpleNamespace(value=[SimpleNamespace(signature=s, err=None) for s in signatures])

        async def get_transaction(self, signature, **_):
            if signature == signatures[1]:
                return SimpleNamespace(value=None)
            event_batch = batch if signature == signatures[0] else other_batch
            meta = SimpleNamespace(
                err=None, log_messages=[f"Program {program} invoke [1]", event_log(event_batch), f"Program {program} success"],
            )
            return SimpleNamespace(value=SimpleNamespace(
                block_time=1_792_800_000, slot=123, transaction=SimpleNamespace(meta=meta),
            ))

    monkeypatch.setattr(chain_client, "AsyncClient", Rpc)
    reader = chain_client.LocalSolanaReadClient("http://127.0.0.1:8899", program)
    events, inspected, unavailable = asyncio.run(reader.get_batch_transfer_events(batch, 25))
    assert inspected == 3 and unavailable == 1
    assert len(events) == 1
    assert events[0].transaction_signature == str(signatures[0])
    assert events[0].event.payload["quantity"] == 150


def test_event_decoder_reads_the_immutable_temperature_checkpoint_shape() -> None:
    discriminator = next(key for key, value in EVENT_DISCRIMINATORS.items() if value == "TemperatureCheckpointRecorded")
    checkpoint, batch, recorder = _pubkey(), _pubkey(), _pubkey()
    encoded = base64.b64encode(
        discriminator
        + bytes(Pubkey.from_string(checkpoint))
        + bytes(Pubkey.from_string(batch))
        + bytes(Pubkey.from_string(recorder))
        + b"\x01"  # distributor receipt
        + struct.pack("<I", len(b"NCR-DIST-A")) + b"NCR-DIST-A"
        + struct.pack("<q", 1_792_800_000)
        + b"\x01" + struct.pack("<h", 89)
        + b"\x01"  # out of range
        + b"\x01" + bytes.fromhex("ab" * 32)
    ).decode("ascii")

    event = decode_event_data(encoded)

    assert event.name == "TemperatureCheckpointRecorded"
    assert event.batch_pda_address == batch
    assert event.payload["checkpoint"] == checkpoint
    assert event.payload["recorded_by"] == recorder
    assert event.payload["public_facility_code"] == "NCR-DIST-A"
    assert event.payload["temperature_tenths"] == 89
    assert event.payload["status"] == 1


def test_event_decoder_reads_vial_opening_shape() -> None:
    discriminator = next(key for key, value in EVENT_DISCRIMINATORS.items() if value == "VialOpeningRecorded")
    vial_opening, batch, centre = _pubkey(), _pubkey(), _pubkey()
    encoded = base64.b64encode(
        discriminator
        + bytes(Pubkey.from_string(vial_opening))
        + bytes(Pubkey.from_string(batch))
        + bytes(Pubkey.from_string(centre))
        + bytes(Pubkey.from_string(centre))
        + struct.pack("<q", 1_792_800_000)
        + struct.pack("<q", 1_792_886_400)
        + b"\x00"
    ).decode("ascii")

    event = decode_event_data(encoded)

    assert event.name == "VialOpeningRecorded"
    assert event.batch_pda_address == batch
    assert event.payload["vial_opening"] == vial_opening
    assert event.payload["centre"] == centre
    assert event.payload["usable_until"] == 1_792_886_400
    assert event.payload["status"] == 0


def test_event_decoder_reads_dose_consumption_shape() -> None:
    discriminator = next(key for key, value in EVENT_DISCRIMINATORS.items() if value == "DosesConsumed")
    batch, centre, vial_opening = _pubkey(), _pubkey(), _pubkey()
    encoded = base64.b64encode(
        discriminator
        + bytes(Pubkey.from_string(batch))
        + bytes(Pubkey.from_string(centre))
        + bytes(Pubkey.from_string(vial_opening))
        + struct.pack("<Q", 5)
        + struct.pack("<Q", 145)
        + struct.pack("<q", 1_792_800_100)
    ).decode("ascii")

    event = decode_event_data(encoded)

    assert event.name == "DosesConsumed"
    assert event.batch_pda_address == batch
    assert event.payload["centre"] == centre
    assert event.payload["vial_opening"] == vial_opening
    assert event.payload["quantity"] == 5
    assert event.payload["available_quantity_after"] == 145


@pytest.fixture()
def session() -> Session:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    connection = engine.connect()
    connection.exec_driver_sql("PRAGMA foreign_keys=ON")
    Base.metadata.create_all(connection)
    with Session(connection) as database_session:
        yield database_session
    connection.close()


def test_projector_applies_a_full_history_once_and_rejects_unknown_wallet(session: Session) -> None:
    manufacturer_wallet, distributor_wallet, centre_wallet, admin_wallet, pda = (
        _pubkey(),
        _pubkey(),
        _pubkey(),
        _pubkey(),
        _pubkey(),
    )
    manufacturer = Actor(role=ActorRole.MANUFACTURER, display_name="Manufacturer", wallet_address=manufacturer_wallet)
    distributor = Actor(role=ActorRole.DISTRIBUTOR, display_name="Distributor", wallet_address=distributor_wallet)
    centre = Actor(role=ActorRole.VACCINATION_CENTRE, display_name="Centre", wallet_address=centre_wallet)
    session.add_all([manufacturer, distributor, centre])
    session.flush()
    projector = ChainProjector()
    registration_snapshot = BatchSnapshot(
        pda_address=pda, batch_id="PENTA-INDEX-001", product_code="PENTAVALENT",
        manufacture_date=date(2026, 1, 1), expiry_date=date(2027, 1, 1),
        initial_quantity=500, manufacturer=manufacturer_wallet,
        current_custodian=manufacturer_wallet, recall_status=False, document_hash=None,
    )
    registration = _confirmed_event(
        "BatchRegistered", pda,
        {
            "manufacturer": manufacturer_wallet, "initial_quantity": 500, "batch_id_digest": "00" * 32,
            "batch_id": "PENTA-INDEX-001", "product_code": "PENTAVALENT",
            "manufacture_day": 20_454, "expiry_day": 20_819, "document_hash": None,
        }, 0,
    )
    assert projector.apply(session, registration, registration_snapshot) is True
    assert projector.apply(session, registration, registration_snapshot) is False

    quantity_transfer = _confirmed_event(
        "QuantityTransferred", pda,
        {
            "source_facility": manufacturer_wallet,
            "destination_facility": distributor_wallet,
            "quantity": 150,
            "source_available_after": 350,
            "destination_available_after": 150,
            "destination_total_received_after": 150,
        }, 1,
    )
    assert projector.apply(session, quantity_transfer, registration_snapshot) is True

    transfer_snapshot = BatchSnapshot(
        **{**registration_snapshot.__dict__, "current_custodian": distributor_wallet}
    )
    transfer = _confirmed_event(
        "CustodyTransferred", pda,
        {
            "previous_custodian": manufacturer_wallet, "next_custodian": distributor_wallet,
            "initial_quantity": 500, "expiry_day": 20_819, "batch_id": "PENTA-INDEX-001",
        }, 2,
    )
    assert projector.apply(session, transfer, transfer_snapshot) is True
    checkpoint = _confirmed_event(
        "TemperatureCheckpointRecorded", pda,
        {
            "checkpoint": _pubkey(), "recorded_by": distributor_wallet, "stage": 1,
            "captured_at": 1_792_800_000, "temperature_tenths": 89, "status": 1,
            "evidence_hash": "ab" * 32,
        }, 3,
    )
    assert projector.apply(session, checkpoint, transfer_snapshot) is True
    vial_opening_address = _pubkey()
    dose_payload = {
        "centre": centre_wallet,
        "vial_opening": vial_opening_address,
        "quantity": 5,
        "available_quantity_after": 145,
        "consumed_at": 1_792_800_100,
    }
    with pytest.raises(ProjectionError, match="does not match an indexed vial opening"):
        projector.apply(
            session,
            _confirmed_event("DosesConsumed", pda, dose_payload, 4),
            transfer_snapshot,
        )
    vial_opening = _confirmed_event(
        "VialOpeningRecorded",
        pda,
        {
            "vial_opening": vial_opening_address,
            "centre": centre_wallet,
            "opener": centre_wallet,
            "opened_at": 1_792_800_000,
            "usable_until": 1_792_886_400,
            "status": 0,
        },
        4,
    )
    assert projector.apply(session, vial_opening, transfer_snapshot) is True
    dose_consumption = _confirmed_event(
        "DosesConsumed",
        pda,
        dose_payload,
        5,
    )
    assert projector.apply(session, dose_consumption, transfer_snapshot) is True
    recall_snapshot = BatchSnapshot(**{**transfer_snapshot.__dict__, "recall_status": True})
    recall = _confirmed_event("BatchRecalled", pda, {"actor": admin_wallet, "batch_id": "PENTA-INDEX-001"}, 6)
    assert projector.apply(session, recall, recall_snapshot) is True
    session.commit()

    batch = session.scalar(select(Batch).where(Batch.batch_id == "PENTA-INDEX-001"))
    assert batch is not None and batch.recall_status is True
    assert batch.current_custodian_actor_id == distributor.id
    assert batch.manufacturer_wallet_address == manufacturer_wallet
    projected_transfers = session.scalars(select(CustodyTransfer).order_by(CustodyTransfer.quantity)).all()
    assert [transfer.quantity for transfer in projected_transfers] == [150, 500]
    stored_checkpoint = session.scalar(select(OperationalCheckpoint))
    assert stored_checkpoint is not None
    assert float(stored_checkpoint.temperature_c) == 8.9
    assert stored_checkpoint.status is CheckpointStatus.OUT_OF_RANGE
    assert stored_checkpoint.checkpoint_pda_address == checkpoint.event.payload["checkpoint"]
    indexed_events = session.scalars(select(IndexedChainEvent).order_by(IndexedChainEvent.event_index)).all()
    assert len(indexed_events) == 7
    assert indexed_events[4].raw_event["payload"]["vial_opening"] == vial_opening_address
    assert indexed_events[5].raw_event["payload"]["available_quantity_after"] == 145

    unknown_snapshot = BatchSnapshot(
        **{**registration_snapshot.__dict__, "batch_id": "PENTA-UNKNOWN-001", "manufacturer": _pubkey()}
    )
    with pytest.raises(ProjectionError, match="active mapped"):
        projector.apply(
            session,
            _confirmed_event(
                "BatchRegistered", pda,
                {
                    "manufacturer": unknown_snapshot.manufacturer, "initial_quantity": 500, "batch_id_digest": "00" * 32,
                    "batch_id": "PENTA-UNKNOWN-001", "product_code": "PENTAVALENT",
                    "manufacture_day": 20_454, "expiry_day": 20_819, "document_hash": None,
                }, 7,
            ),
            unknown_snapshot,
        )
