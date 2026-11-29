"""Strict decoding for this project's generated Anchor account and events."""

import base64
import struct
from datetime import date, timedelta

from solders.pubkey import Pubkey

from app.chain.models import AnchorEvent, BatchSnapshot


BATCH_ACCOUNT_DISCRIMINATOR = bytes([156, 194, 70, 44, 22, 88, 137, 44])
INVENTORY_ACCOUNT_DISCRIMINATOR = bytes([97, 218, 167, 233, 216, 170, 49, 27])
EVENT_DISCRIMINATORS = {
    bytes([125, 239, 216, 76, 8, 32, 199, 204]): "BatchRegistered",
    bytes([165, 204, 218, 131, 126, 81, 159, 23]): "CustodyTransferred",
    bytes([184, 55, 70, 55, 40, 122, 94, 114]): "QuantityTransferred",
    bytes([138, 15, 242, 154, 225, 223, 46, 90]): "BatchRecalled",
    bytes([1, 150, 237, 191, 243, 36, 54, 172]): "TemperatureCheckpointRecorded",
    bytes([98, 138, 53, 171, 38, 62, 210, 134]): "VialOpeningRecorded",
    bytes([218, 216, 233, 96, 203, 14, 191, 77]): "DosesConsumed",
}
UNIX_EPOCH_DATE = date(1970, 1, 1)


class AnchorDecodeError(ValueError):
    """The RPC bytes did not match the account/event schema we expect."""


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.offset = 0

    def take(self, count: int) -> bytes:
        value = self.data[self.offset : self.offset + count]
        if len(value) != count:
            raise AnchorDecodeError("Unexpected end of Anchor-encoded data.")
        self.offset += count
        return value

    def u8(self) -> int:
        return self.take(1)[0]

    def i32(self) -> int:
        return struct.unpack("<i", self.take(4))[0]

    def i16(self) -> int:
        return struct.unpack("<h", self.take(2))[0]

    def i64(self) -> int:
        return struct.unpack("<q", self.take(8))[0]

    def u32(self) -> int:
        return struct.unpack("<I", self.take(4))[0]

    def u64(self) -> int:
        return struct.unpack("<Q", self.take(8))[0]

    def pubkey(self) -> str:
        return str(Pubkey.from_bytes(self.take(32)))

    def string(self) -> str:
        raw = self.take(self.u32())
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise AnchorDecodeError("Anchor string is not valid UTF-8.") from exc

    def finish(self, allow_zero_padding: bool = False) -> None:
        trailing = self.data[self.offset :]
        if trailing and (not allow_zero_padding or any(trailing)):
            raise AnchorDecodeError("Unexpected trailing bytes in Anchor data.")


def decode_inventory_balance(data: bytes, batch: str, facility: str) -> int:
    reader = _Reader(data)
    if (reader.take(8) != INVENTORY_ACCOUNT_DISCRIMINATOR
            or reader.pubkey() != batch or reader.pubkey() != facility):
        raise AnchorDecodeError("Inventory PDA data does not match the batch and facility.")
    return reader.u64()


def decode_batch_account(data: bytes, pda_address: str) -> BatchSnapshot:
    """Decode and validate the exact MVP `Batch` layout emitted by Anchor."""

    reader = _Reader(data)
    if reader.take(8) != BATCH_ACCOUNT_DISCRIMINATOR:
        raise AnchorDecodeError("Account is not this program's Batch account.")
    batch_id = reader.string()
    product_code = reader.string()
    manufacture_day = reader.i32()
    expiry_day = reader.i32()
    initial_quantity = reader.u64()
    manufacturer = reader.pubkey()
    current_custodian = reader.pubkey()
    recall_byte = reader.u8()
    if recall_byte not in (0, 1):
        raise AnchorDecodeError("Recall status must be encoded as a boolean.")
    has_document_hash = reader.u8()
    if has_document_hash == 0:
        document_hash = None
    elif has_document_hash == 1:
        document_hash = reader.take(32).hex()
    else:
        raise AnchorDecodeError("Document-hash option flag is invalid.")
    reader.u8()  # PDA bump
    reader.u8()  # account version
    # The first 28 bytes are activity counters or zero padding on older batches.
    reader.take(28)
    shipment_locked = reader.u8() == 1
    reader.u8()  # reserved
    # `InitSpace` allocates room for maximum-length strings. Anchor leaves the
    # unused portion zero-filled; non-zero trailing bytes remain invalid.
    reader.finish(allow_zero_padding=True)
    manufacture_date = UNIX_EPOCH_DATE + timedelta(days=manufacture_day)
    expiry_date = UNIX_EPOCH_DATE + timedelta(days=expiry_day)
    if not batch_id or not product_code or initial_quantity <= 0 or manufacture_date > expiry_date:
        raise AnchorDecodeError("Batch account violates its documented invariants.")
    return BatchSnapshot(
        pda_address=pda_address,
        batch_id=batch_id,
        product_code=product_code,
        manufacture_date=manufacture_date,
        expiry_date=expiry_date,
        initial_quantity=initial_quantity,
        manufacturer=manufacturer,
        current_custodian=current_custodian,
        recall_status=bool(recall_byte),
        document_hash=document_hash,
        shipment_locked=shipment_locked,
    )


def decode_event_data(encoded_data: str) -> AnchorEvent:
    """Decode one `Program data: <base64>` payload emitted by this program."""

    try:
        raw = base64.b64decode(encoded_data, validate=True)
    except Exception as exc:  # binascii's error type is implementation detail.
        raise AnchorDecodeError("Event payload is not valid base64.") from exc
    reader = _Reader(raw)
    event_name = EVENT_DISCRIMINATORS.get(reader.take(8))
    if event_name is None:
        raise AnchorDecodeError("Unknown event discriminator for this program.")
    if event_name == "BatchRegistered":
        batch = reader.pubkey()
        manufacturer_inventory = reader.pubkey()
        digest = reader.take(32).hex()
        manufacturer = reader.pubkey()
        initial_quantity = reader.u64()
        batch_id = reader.string()
        product_code = reader.string()
        manufacture_day = reader.i32()
        expiry_day = reader.i32()
        document_hash_flag = reader.u8()
        if document_hash_flag == 0:
            document_hash = None
        elif document_hash_flag == 1:
            document_hash = reader.take(32).hex()
        else:
            raise AnchorDecodeError("Event document-hash option flag is invalid.")
        payload: dict[str, str | int | bool | None] = {
            "manufacturer_inventory": manufacturer_inventory,
            "batch_id_digest": digest,
            "manufacturer": manufacturer,
            "initial_quantity": initial_quantity,
            "batch_id": batch_id,
            "product_code": product_code,
            "manufacture_day": manufacture_day,
            "expiry_day": expiry_day,
            "document_hash": document_hash,
        }
    elif event_name == "CustodyTransferred":
        batch = reader.pubkey()
        payload = {
            "previous_custodian": reader.pubkey(),
            "next_custodian": reader.pubkey(),
            "initial_quantity": reader.u64(),
            "expiry_day": reader.i32(),
            "batch_id": reader.string(),
        }
    elif event_name == "QuantityTransferred":
        batch = reader.pubkey()
        payload = {
            "source_facility": reader.pubkey(),
            "destination_facility": reader.pubkey(),
            "quantity": reader.u64(),
            "source_available_after": reader.u64(),
            "destination_available_after": reader.u64(),
            "destination_total_received_after": reader.u64(),
        }
    elif event_name == "BatchRecalled":
        batch = reader.pubkey()
        payload = {"actor": reader.pubkey(), "batch_id": reader.string()}
    elif event_name == "TemperatureCheckpointRecorded":
        checkpoint = reader.pubkey()
        batch = reader.pubkey()
        recorded_by = reader.pubkey()
        stage = reader.u8()
        public_facility_code = reader.string()
        captured_at = reader.i64()
        temperature_flag = reader.u8()
        if temperature_flag == 0:
            temperature_tenths = None
        elif temperature_flag == 1:
            temperature_tenths = reader.i16()
        else:
            raise AnchorDecodeError("Checkpoint temperature option flag is invalid.")
        status = reader.u8()
        evidence_hash_flag = reader.u8()
        if evidence_hash_flag == 0:
            evidence_hash = None
        elif evidence_hash_flag == 1:
            evidence_hash = reader.take(32).hex()
        else:
            raise AnchorDecodeError("Checkpoint evidence-hash option flag is invalid.")
        if (
            stage not in (0, 1, 2, 3)
            or status not in (0, 1, 2)
            or not 2 <= len(public_facility_code) <= 32
            or any(not (character.isupper() or character.isdigit() or character in "_-") for character in public_facility_code)
        ):
            raise AnchorDecodeError("Checkpoint enum value is invalid.")
        payload = {
            "checkpoint": checkpoint,
            "recorded_by": recorded_by,
            "stage": stage,
            "public_facility_code": public_facility_code,
            "captured_at": captured_at,
            "temperature_tenths": temperature_tenths,
            "status": status,
            "evidence_hash": evidence_hash,
        }
    elif event_name == "VialOpeningRecorded":
        vial_opening = reader.pubkey()
        batch = reader.pubkey()
        centre = reader.pubkey()
        opener = reader.pubkey()
        opened_at = reader.i64()
        usable_until = reader.i64()
        opening_status = reader.u8()
        if opener != centre or usable_until <= opened_at or opening_status != 0:
            raise AnchorDecodeError("Vial-opening event violates its public invariants.")
        payload = {
            "vial_opening": vial_opening,
            "centre": centre,
            "opener": opener,
            "opened_at": opened_at,
            "usable_until": usable_until,
            "status": opening_status,
        }
    elif event_name == "DosesConsumed":
        batch = reader.pubkey()
        centre = reader.pubkey()
        vial_opening = reader.pubkey()
        quantity = reader.u64()
        available_quantity_after = reader.u64()
        consumed_at = reader.i64()
        if quantity <= 0:
            raise AnchorDecodeError("Dose-consumption quantity must be positive.")
        payload = {
            "centre": centre,
            "vial_opening": vial_opening,
            "quantity": quantity,
            "available_quantity_after": available_quantity_after,
            "consumed_at": consumed_at,
        }
    else:  # All known discriminators are handled explicitly above.
        raise AnchorDecodeError(f"Unsupported event layout: {event_name}")
    reader.finish()
    return AnchorEvent(name=event_name, batch_pda_address=batch, payload=payload)
