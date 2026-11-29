"""Generate deterministic, non-sensitive fixtures for the local prototype.

The generated records are deliberately synthetic. They are not patient data,
clinical records, real organisations, or evidence of vaccine quality.
"""

from __future__ import annotations

import csv
import json
import random
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from uuid import NAMESPACE_URL, uuid5


SIMULATION_SEED = 20261021
REFERENCE_DATE = date(2026, 10, 21)
HISTORY_START = date(2024, 11, 1)
HISTORY_MONTHS = 24
CENTRE_COUNT = 10


@dataclass(frozen=True)
class FixtureBundle:
    """Tables and metadata that can be written to CSV fixtures."""

    tables: dict[str, list[dict[str, object]]]
    manifest: dict[str, object]


def stable_id(name: str) -> str:
    """Make repeatable UUIDs without using a secret or a real identifier."""

    return str(uuid5(NAMESPACE_URL, f"vaccine-prototype/{name}"))


def utc_timestamp(day: date, hour: int = 9) -> str:
    """Return an ISO-8601 UTC timestamp accepted by the future API."""

    return datetime(day.year, day.month, day.day, hour, tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


def add_months(start: date, months: int) -> date:
    """Return the first day of a month offset from another first-of-month date."""

    absolute_month = (start.year * 12 + start.month - 1) + months
    return date(absolute_month // 12, absolute_month % 12 + 1, 1)


def build_fixture_bundle(seed: int = SIMULATION_SEED) -> FixtureBundle:
    """Build a deterministic dataset with known evaluation scenarios."""

    rng = random.Random(seed)
    manufacturer_id = stable_id("actor/manufacturer-001")
    distributor_ids = [stable_id("actor/distributor-001"), stable_id("actor/distributor-002")]
    centre_ids = [stable_id(f"actor/centre-{number:02d}") for number in range(1, CENTRE_COUNT + 1)]

    actors: list[dict[str, object]] = [
        {"id": manufacturer_id, "role": "manufacturer", "display_name": "Simulated Manufacturer", "wallet_address": None, "is_active": True},
        {"id": distributor_ids[0], "role": "distributor", "display_name": "Simulated Distributor North", "wallet_address": None, "is_active": True},
        {"id": distributor_ids[1], "role": "distributor", "display_name": "Simulated Distributor South", "wallet_address": None, "is_active": True},
    ]
    actors.extend(
        {
            "id": centre_id,
            "role": "vaccination_centre",
            "display_name": f"Simulated Vaccination Centre {number:02d}",
            "wallet_address": None,
            "is_active": True,
        }
        for number, centre_id in enumerate(centre_ids, start=1)
    )

    batches: list[dict[str, object]] = []
    transfers: list[dict[str, object]] = []
    checkpoints: list[dict[str, object]] = []

    for sequence in range(1, 31):
        is_near_expiry_surplus = sequence == 1
        batch_id = "PENTA-NEAR-EXPIRY-001" if is_near_expiry_surplus else f"PENTA-SIM-{sequence:03d}"
        batch_uuid = stable_id(f"batch/{batch_id}")
        distributor_id = distributor_ids[(sequence - 1) % len(distributor_ids)]
        centre_id = centre_ids[(sequence - 1) % CENTRE_COUNT]
        manufacture_date = date(2026, 1, 1) + timedelta(days=(sequence - 1) * 8)
        expiry_date = date(2026, 11, 15) if is_near_expiry_surplus else manufacture_date + timedelta(days=730)
        quantity = 900 if is_near_expiry_surplus else 500 + (sequence % 4) * 100
        registration_time = utc_timestamp(manufacture_date)

        batches.append(
            {
                "id": batch_uuid,
                "batch_id": batch_id,
                "pda_address": f"SIMULATED_PDA_{sequence:03d}",
                "product_code": "PENTAVALENT",
                "manufacture_date": manufacture_date.isoformat(),
                "expiry_date": expiry_date.isoformat(),
                "initial_quantity": quantity,
                "current_custodian_actor_id": centre_id,
                "recall_status": False,
                "document_hash": None,
                "registration_signature": f"SIMULATED_REGISTER_{sequence:03d}",
                "registration_slot": 10_000 + sequence,
                "registered_at": registration_time,
            }
        )

        dispatch_day = manufacture_date + timedelta(days=2)
        first_duration_hours = rng.randint(3, 12)
        transfers.append(
            {
                "id": stable_id(f"transfer/{batch_id}/manufacturer-to-distributor"),
                "batch_id": batch_uuid,
                "origin_actor_id": manufacturer_id,
                "destination_actor_id": distributor_id,
                "quantity": quantity,
                "expiry_days_at_transfer": (expiry_date - dispatch_day).days,
                "requested_at": utc_timestamp(dispatch_day, 8),
                "confirmed_at": (datetime.fromisoformat(utc_timestamp(dispatch_day, 8).replace("Z", "+00:00")) + timedelta(hours=first_duration_hours)).isoformat().replace("+00:00", "Z"),
                "transaction_signature": f"SIMULATED_TRANSFER_{sequence:03d}_A",
                "chain_event_id": f"sim-transfer-{sequence:03d}-a",
                "chain_slot": 20_000 + sequence * 2,
            }
        )

        centre_dispatch_day = dispatch_day + timedelta(days=1)
        long_transfer = sequence == 2
        second_duration_hours = 96 if long_transfer else rng.randint(4, 18)
        transfers.append(
            {
                "id": stable_id(f"transfer/{batch_id}/distributor-to-centre"),
                "batch_id": batch_uuid,
                "origin_actor_id": distributor_id,
                "destination_actor_id": centre_id,
                "quantity": quantity,
                "expiry_days_at_transfer": (expiry_date - centre_dispatch_day).days,
                "requested_at": utc_timestamp(centre_dispatch_day, 8),
                "confirmed_at": (datetime.fromisoformat(utc_timestamp(centre_dispatch_day, 8).replace("Z", "+00:00")) + timedelta(hours=second_duration_hours)).isoformat().replace("+00:00", "Z"),
                "transaction_signature": f"SIMULATED_TRANSFER_{sequence:03d}_B",
                "chain_event_id": "known-long-transfer-001" if long_transfer else f"sim-transfer-{sequence:03d}-b",
                "chain_slot": 20_001 + sequence * 2,
            }
        )

        checkpoints.append(
            {
                "id": stable_id(f"checkpoint/{batch_id}/manufacturer-release"),
                "batch_id": batch_uuid,
                "recorded_by_actor_id": manufacturer_id,
                "stage": "manufacturer_release",
                "captured_at": utc_timestamp(dispatch_day, 7),
                "temperature_c": "5.0",
                "status": "in_range",
                "location_label": "Simulated manufacturer dispatch area",
                "evidence_hash": None,
                "notes": "Synthetic staff-entered checkpoint.",
            }
        )

    inventory: list[dict[str, object]] = []
    for centre_number, centre_id in enumerate(centre_ids, start=1):
        sequence = 1 if centre_number == 1 else centre_number + 1
        batch = batches[sequence - 1]
        inventory.append(
            {
                "id": stable_id(f"inventory/{centre_number}/{batch['batch_id']}"),
                "centre_actor_id": centre_id,
                "batch_id": batch["id"],
                "usable_quantity": 850 if centre_number == 1 else 100 + centre_number * 10,
                "reorder_level": 120,
                "confirmed_incoming_quantity": 0,
                "source": "simulated_fixture",
                "updated_at": utc_timestamp(REFERENCE_DATE),
            }
        )

    demand_history: list[dict[str, object]] = []
    for centre_number, centre_id in enumerate(centre_ids, start=1):
        base_demand = 95 + centre_number * 7
        for offset in range(HISTORY_MONTHS):
            period_start = add_months(HISTORY_START, offset)
            seasonal_adjustment = 14 if period_start.month in {7, 8, 9} else -8 if period_start.month in {1, 2} else 0
            doses_used = max(0, base_demand + seasonal_adjustment + rng.randint(-12, 12))
            stockout = centre_number in {8, 10} and offset in {7, 19}
            demand_history.append(
                {
                    "id": stable_id(f"demand/{centre_number}/{period_start.isoformat()}"),
                    "centre_actor_id": centre_id,
                    "period_start": period_start.isoformat(),
                    "doses_used": doses_used,
                    "stockout_flag": stockout,
                    "calendar_month": period_start.month,
                }
            )

    tables = {
        "actors": actors,
        "batches": batches,
        "custody_transfers": transfers,
        "operational_checkpoints": checkpoints,
        "inventory": inventory,
        "demand_history": demand_history,
    }
    manifest = {
        "seed": seed,
        "reference_date": REFERENCE_DATE.isoformat(),
        "history_start": HISTORY_START.isoformat(),
        "history_months": HISTORY_MONTHS,
        "vaccination_centre_count": CENTRE_COUNT,
        "known_scenarios": {
            "long_transfer_event_id": "known-long-transfer-001",
            "long_transfer_duration_hours": 96,
            "near_expiry_surplus_batch_id": "PENTA-NEAR-EXPIRY-001",
            "near_expiry_surplus_centre": "Simulated Vaccination Centre 01",
            "near_expiry_surplus_usable_quantity": 850,
        },
        "row_counts": {table_name: len(rows) for table_name, rows in tables.items()},
    }
    return FixtureBundle(tables=tables, manifest=manifest)


def write_fixture_bundle(output_dir: Path, seed: int = SIMULATION_SEED) -> FixtureBundle:
    """Write all fixture tables and a manifest, returning the generated bundle."""

    bundle = build_fixture_bundle(seed)
    output_dir.mkdir(parents=True, exist_ok=True)
    for table_name, rows in bundle.tables.items():
        if not rows:
            continue
        with (output_dir / f"{table_name}.csv").open("w", newline="", encoding="utf-8") as fixture_file:
            writer = csv.DictWriter(fixture_file, fieldnames=list(rows[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
    with (output_dir / "manifest.json").open("w", encoding="utf-8") as manifest_file:
        json.dump(bundle.manifest, manifest_file, indent=2, sort_keys=True)
        manifest_file.write("\n")
    return bundle


if __name__ == "__main__":
    project_root = Path(__file__).resolve().parents[2]
    bundle = write_fixture_bundle(project_root / "data" / "fixtures")
    print(f"Generated {sum(len(rows) for rows in bundle.tables.values())} simulated rows with seed {bundle.manifest['seed']}.")
