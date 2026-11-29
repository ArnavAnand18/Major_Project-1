"""Generate 50,000 synthetic vaccination-centre months for stress testing."""

import csv
import json
from datetime import date, timedelta
from pathlib import Path
from random import Random

from data.generators.generate_simulated_data import add_months, stable_id

SEED = 20261126
CENTRES = 1000
MONTHS = 50
START = date(2022, 9, 1)
REGIONS = 20


def generate(output: Path) -> None:
    rng = Random(SEED)
    months = [add_months(START, offset) for offset in range(MONTHS + 1)]
    regional_changes = [[rng.uniform(0.93, 1.07) for _ in months] for _ in range(REGIONS)]
    regional_delays = [[rng.random() < 0.08 for _ in months] for _ in range(REGIONS)]
    records = []
    lots = []
    held_out = []
    for number in range(CENTRES):
        centre = stable_id(f"synthetic-forecast-v4/centre-{number:04d}")
        region = number % REGIONS
        profile = (number // REGIONS) % 4
        if (number // REGIONS + region) % 5 == 4:
            held_out.append(centre)
        volume = rng.randint(*((35, 90), (70, 175), (150, 330), (270, 580))[profile])
        peak = rng.randrange(1, 13)
        amplitude = rng.uniform(0.08, 0.24)
        annual_growth = rng.uniform(-0.08, 0.13)
        supply_target = rng.uniform(0.95, 1.55)
        opening = round(volume * rng.uniform(0.45, 1.7))
        carryover_order = 0
        for offset, month in enumerate(months):
            days = (add_months(month, 1) - month).days
            peak_distance = min((month.month - peak) % 12, (peak - month.month) % 12)
            season = 1 + amplitude * (1 - peak_distance / 3)
            expected = volume * (1 + annual_growth) ** (offset / 12) * season
            order = max(0, round(expected * supply_target - opening - carryover_order))
            delayed = regional_delays[region][offset] or rng.random() < 0.05
            shipment = 0 if delayed else round(order * rng.uniform(0.85, 1.05))
            incoming = carryover_order + shipment
            carryover_order = order if delayed else 0

            expiry_days = rng.choice((5, 12, 20, 40, 70, 110)) if opening else 0
            expiring = round(opening * rng.uniform(0.04, 0.25)) if 0 < expiry_days < days else 0
            if expiring == 0 and 0 < expiry_days < days:
                expiry_days = 40
            if offset == MONTHS:
                for label, quantity, arrival, expiry in (
                    ("early", expiring, 0, expiry_days),
                    ("stock", opening - expiring, 0, 70 if expiring else expiry_days),
                    ("incoming", incoming, 10, 100),
                ):
                    if quantity:
                        lots.append({
                            "batch_id": f"SIM-V4-{number:04d}-{label}", "centre_actor_id": centre,
                            "quantity": quantity, "available_on": (month + timedelta(days=arrival)).isoformat(),
                            "expires_on": (month + timedelta(days=expiry)).isoformat(), "recalled": 0,
                        })
                break

            activity = rng.choices((0.65, 1.0, 1.4), weights=(4, 92, 4))[0]
            requested = max(0, round(expected * regional_changes[region][offset] * activity
                                     + rng.gauss(0, expected * 0.09)))
            used_before_expiry = min(expiring, requested * expiry_days // days)
            expired_unused = expiring - used_before_expiry
            available = opening + incoming - expired_unused
            administered = min(requested, available)
            records.append({
                "centre_actor_id": centre, "period_start": month.isoformat(),
                "snapshot_as_of": (month - timedelta(days=1)).isoformat(),
                "opening_stock": opening, "confirmed_incoming": incoming,
                "expiring_stock": expiring, "days_to_earliest_expiry": expiry_days,
                "doses_used": administered, "stockout_flag": int(requested > available),
            })
            opening = available - administered

    output.mkdir(parents=True, exist_ok=True)
    for name, rows in (("centre_months", records), ("planning_lots", lots)):
        with (output / f"{name}.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)
    metadata = {
        "dataset_version": "synthetic-centre-demand-v4", "seed": SEED, "synthetic": True,
        "centres": CENTRES, "months_per_centre": MONTHS, "rows": len(records),
        "held_out_centre_ids": held_out, "planning_period_start": months[-1].isoformat(),
        "centre_profiles": "Four overlapping volume bands, individual seasonal peaks, and twenty simulated regions.",
        "historical_incoming_assumption": "Confirmed incoming is counted in the monthly supply; delayed orders are carried into the next month.",
        "planning_snapshot": "Synthetic on-hand stock and scheduled receipts for the next month.",
        "limitations": "Stock rolls forward monthly. Expiry is approximated per snapshot, and historical inbound dates are unavailable. Activity shocks are scenarios, not labelled outliers.",
        "provenance": "All values and facility identifiers are generated; no real records were imported or copied.",
    }
    (output / "manifest.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    generate(Path(__file__).resolve().parents[1] / "forecasting_large")
