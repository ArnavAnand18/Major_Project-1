"""Public, deterministic plans for wallet-signed Anchor instructions.

This module creates no transaction and has no access to private keys.  It is
shared by the API now and the wallet client that will be added in Phase 5.
"""

from __future__ import annotations

from datetime import date, datetime
from hashlib import sha256

from solders.pubkey import Pubkey


SYSTEM_PROGRAM = "11111111111111111111111111111111"
AUTHORITY_CONFIG_SEED = b"authority_config"
ROLE_ASSIGNMENT_SEED = b"role_assignment"
BATCH_SEED = b"vaccine_batch"
TEMPERATURE_CHECKPOINT_SEED = b"temperature_checkpoint"
INVENTORY_SEED = b"inventory"
VIAL_OPENING_SEED = b"vial_opening"
OPEN_VIAL_POLICY_SEED = b"open_vial_policy"


def checkpoint_preimage(
    batch_pda: str,
    recorder_wallet: str,
    stage_code: int,
    public_facility_code: str,
    captured_at_unix_seconds: int,
    temperature_tenths: int | None,
    status_code: int,
    evidence_hash: str | None,
) -> bytes:
    """Match the Rust checkpoint digest byte-for-byte without signing anything."""

    value = bytearray(bytes(Pubkey.from_string(batch_pda)))
    value.extend(bytes(Pubkey.from_string(recorder_wallet)))
    value.append(stage_code)
    encoded_facility_code = public_facility_code.encode("ascii")
    value.extend(len(encoded_facility_code).to_bytes(4, byteorder="little", signed=False))
    value.extend(encoded_facility_code)
    value.extend(captured_at_unix_seconds.to_bytes(8, byteorder="little", signed=True))
    if temperature_tenths is None:
        value.append(0)
    else:
        value.append(1)
        value.extend(temperature_tenths.to_bytes(2, byteorder="little", signed=True))
    value.append(status_code)
    if evidence_hash is None:
        value.append(0)
    else:
        value.append(1)
        value.extend(bytes.fromhex(evidence_hash))
    return bytes(value)


def day_from_unix_epoch(value: date) -> int:
    return (value - date(1970, 1, 1)).days


def derive_authority_config(program_id: str) -> str:
    return str(Pubkey.find_program_address([AUTHORITY_CONFIG_SEED], Pubkey.from_string(program_id))[0])


def derive_role_assignment(program_id: str, wallet_address: str) -> str:
    wallet = Pubkey.from_string(wallet_address)
    return str(
        Pubkey.find_program_address([ROLE_ASSIGNMENT_SEED, bytes(wallet)], Pubkey.from_string(program_id))[0]
    )


def derive_batch(program_id: str, batch_id: str) -> tuple[str, str]:
    digest = sha256(batch_id.encode("utf-8")).digest()
    pda = Pubkey.find_program_address([BATCH_SEED, digest], Pubkey.from_string(program_id))[0]
    return str(pda), digest.hex()


def derive_inventory(program_id: str, batch_pda: str, facility_wallet: str) -> str:
    """Derive one facility's program-owned stock account for a batch."""

    pda = Pubkey.find_program_address(
        [
            INVENTORY_SEED,
            bytes(Pubkey.from_string(batch_pda)),
            bytes(Pubkey.from_string(facility_wallet)),
        ],
        Pubkey.from_string(program_id),
    )[0]
    return str(pda)


def derive_open_vial_policy(program_id: str) -> str:
    return str(Pubkey.find_program_address([OPEN_VIAL_POLICY_SEED], Pubkey.from_string(program_id))[0])


def derive_vial_opening(program_id: str, batch_pda: str, centre_wallet: str, opening_nonce: bytes) -> str:
    if len(opening_nonce) != 32:
        raise ValueError("opening_nonce must be exactly 32 bytes")
    return str(Pubkey.find_program_address(
        [VIAL_OPENING_SEED, bytes(Pubkey.from_string(batch_pda)), bytes(Pubkey.from_string(centre_wallet)), opening_nonce],
        Pubkey.from_string(program_id),
    )[0])


def derive_temperature_checkpoint(
    program_id: str,
    batch_pda: str,
    recorder_wallet: str,
    stage_code: int,
    public_facility_code: str,
    captured_at: datetime,
    temperature_tenths: int | None,
    status_code: int,
    evidence_hash: str | None,
) -> tuple[str, str]:
    """Derive the PDA for one immutable manual observation.

    The timestamp is normalized to whole Unix seconds because the Anchor
    program stores an `i64`; the API rejects sub-second timestamps before this
    function is reached.
    """

    unix_seconds = int(captured_at.timestamp())
    digest = sha256(
        checkpoint_preimage(
            batch_pda, recorder_wallet, stage_code, public_facility_code, unix_seconds,
            temperature_tenths, status_code, evidence_hash,
        )
    ).digest()
    pda = Pubkey.find_program_address(
        [TEMPERATURE_CHECKPOINT_SEED, digest], Pubkey.from_string(program_id)
    )[0]
    return str(pda), digest.hex()
