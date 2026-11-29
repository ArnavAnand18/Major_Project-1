"""Build deterministic, vaccine-lifecycle benchmark manifests.

This module never contacts a validator. It describes the same future localnet
transactions for every execution mode so a sender and scheduler can be
compared fairly. Each row contains only synthetic labels; the localnet runner
resolves them to disposable keys and Batch PDAs.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from random import Random
from typing import Final

SUPPORTED_CONFLICT_PERCENTS: Final[tuple[int, ...]] = (0, 10, 25, 50, 90)
SUPPORTED_WORKLOAD_SIZES: Final[tuple[int, ...]] = (100, 200, 400, 800)
VACCINE_OPERATIONS: Final[tuple[str, ...]] = (
    "record_temperature_checkpoint",
    "transfer_quantity",
    "record_vial_opening",
    "consume_doses",
)
DEFAULT_SEED: Final[int] = 20261124


@dataclass(frozen=True)
class BenchmarkTransaction:
    """A planned real vaccine-lifecycle transaction."""

    transaction_id: str
    operation: str
    batch_label: str
    authority_label: str
    fee_payer_label: str
    writable_accounts: tuple[str, ...]
    is_conflicting: bool
    seed: int

    def to_row(self) -> dict[str, str | bool]:
        row = asdict(self)
        row["writable_accounts"] = "|".join(self.writable_accounts)
        return row


def build_workload(
    size: int,
    conflict_percent: int,
    *,
    seed: int = DEFAULT_SEED,
) -> list[BenchmarkTransaction]:
    """Return a deterministic workload with an exact hot-Batch percentage.

    A shared Batch PDA is the deliberate source of contention. Other rows get
    a separate vaccine batch. Every transaction receives a unique temporary
    fee payer, preventing payment-account overlap from distorting the study.
    """
    if size not in SUPPORTED_WORKLOAD_SIZES:
        raise ValueError(f"size must be one of {SUPPORTED_WORKLOAD_SIZES}")
    if conflict_percent not in SUPPORTED_CONFLICT_PERCENTS:
        raise ValueError(f"conflict_percent must be one of {SUPPORTED_CONFLICT_PERCENTS}")

    conflict_count = size * conflict_percent // 100
    random = Random(seed + size * 1_009 + conflict_percent)
    conflict_positions = set(random.sample(range(size), conflict_count))
    operation_offset = random.randrange(len(VACCINE_OPERATIONS))

    rows: list[BenchmarkTransaction] = []
    for index in range(size):
        number = index + 1
        is_conflicting = index in conflict_positions
        operation = VACCINE_OPERATIONS[(index + operation_offset) % len(VACCINE_OPERATIONS)]
        batch_label = "batch:hot" if is_conflicting else f"batch:unique:{number:04d}"
        authority_label = _authority_for(operation, number, is_conflicting)
        fee_payer_label = f"fee-payer:{number:04d}"
        rows.append(
            BenchmarkTransaction(
                transaction_id=f"vax-tx-{number:04d}",
                operation=operation,
                batch_label=batch_label,
                authority_label=authority_label,
                fee_payer_label=fee_payer_label,
                writable_accounts=_writable_accounts(operation, batch_label, fee_payer_label, number),
                is_conflicting=is_conflicting,
                seed=seed,
            )
        )
    return rows


def measured_conflict_percent(workload: list[BenchmarkTransaction]) -> int:
    """Return the proportion deliberately assigned to the shared Batch PDA."""
    if not workload:
        raise ValueError("workload must not be empty")
    return sum(row.is_conflicting for row in workload) * 100 // len(workload)


def _authority_for(operation: str, number: int, is_conflicting: bool) -> str:
    # All hot-batch rows use the same authorised manufacturer/centre because
    # the real Batch stores one current custodian. Their role PDA is read-only;
    # the deliberate write conflict remains the shared Batch account.
    if is_conflicting:
        return "manufacturer:001" if operation in {"record_temperature_checkpoint", "transfer_quantity"} else "centre:001"
    actor = number % 100 + 1
    if operation in {"record_temperature_checkpoint", "transfer_quantity"}:
        return f"manufacturer:{actor:03d}"
    return f"centre:{actor:03d}"


def _writable_accounts(
    operation: str,
    batch_label: str,
    fee_payer_label: str,
    number: int,
) -> tuple[str, ...]:
    """Declare the writable accounts the planned Anchor instruction needs."""
    unique_suffix = f"{number:04d}"
    if operation == "record_temperature_checkpoint":
        return (batch_label, fee_payer_label, f"checkpoint:{unique_suffix}")
    if operation == "transfer_quantity":
        return (
            batch_label,
            f"manufacturer-inventory:{batch_label}",
            fee_payer_label,
            # Transfer destinations are vaccination-centre inventories in this
            # workload.  Use the same logical account label as vial/consume
            # rows so the custom scheduler sees the real shared PDA.
            f"centre-inventory:{batch_label}",
        )
    if operation == "record_vial_opening":
        return (
            batch_label,
            fee_payer_label,
            f"vial-opening:{unique_suffix}",
        )
    if operation == "consume_doses":
        return (batch_label, f"centre-inventory:{batch_label}", fee_payer_label)
    raise ValueError(f"Unsupported vaccine operation: {operation}")
