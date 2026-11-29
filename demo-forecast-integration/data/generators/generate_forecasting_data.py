"""Generate versioned synthetic forecasting and redistribution fixtures."""

import csv
import json
from datetime import date, timedelta
from pathlib import Path
from random import Random

from data.generators.generate_simulated_data import add_months, stable_id

SEED = 20261126
MONTHS = 48
CENTRE_COUNT = 30
START = date(2022, 11, 1)
VERSION = "synthetic-centre-demand-v3"


def generate(output: Path) -> None:
    rng = Random(SEED)
    history = []
    lots = []
    held_out = []
    forecast_month = add_months(START, MONTHS)
    for centre in range(1, CENTRE_COUNT + 1):
        actor = stable_id(f"actor/centre-{centre:02d}")
        profile = (centre - 1) % 3
        base = (95, 165, 240)[profile] + rng.randint(-20, 20)
        growth = rng.choice((0, 1, 2, 3))
        stock_buffer = rng.choice((-30, 0, 20, 50))
        if centre > 24:
            held_out.append(actor)
        for offset in range(MONTHS):
            month = add_months(START, offset)
            expected = base + growth * (offset // 6)
            peak = ((7, 8, 9), (10, 11, 12), (3, 4, 5))[profile]
            seasonal = (15, 28, 42)[profile] if month.month in peak else -8
            # Generate stock before drawing this month's realised demand.
            opening = max(0, expected + stock_buffer + rng.randint(-65, 55))
            incoming = rng.choice([0, 0, 15, 30, 50])
            expiry_days = rng.choice([10, 18, 45, 90, 180])
            expiring = min(opening, rng.randint(5, 45)) if expiry_days < 28 else 0
            noise = (12, 19, 27)[profile]
            requested = max(0, expected + seasonal + rng.randint(-noise, noise))
            available = opening + incoming
            if expiring:
                expected_use_before_expiry = requested * expiry_days // (add_months(month, 1) - month).days
                available -= max(0, expiring - expected_use_before_expiry)
            history.append({
                "centre_actor_id": actor, "period_start": month.isoformat(),
                "snapshot_as_of": (month - timedelta(days=1)).isoformat(),
                "opening_stock": opening, "confirmed_incoming": incoming,
                "expiring_stock": expiring, "days_to_earliest_expiry": expiry_days,
                "doses_used": min(requested, available), "stockout_flag": int(requested > available),
            })
        specs = [(f"DEMO-{centre:02d}", base + rng.randint(-35, 65), 100, False, 0)]
        if centre == 1:
            specs = [("DEMO-EARLY", 180, 14, False, 0), ("DEMO-RESERVE", 220, 85, False, 0)]
        elif centre == 2:
            specs = [("DEMO-LOW", 12, 75, False, 0), ("DEMO-INCOMING", 10, 75, False, 8)]
        elif centre == 3:
            specs = [("DEMO-LOW-03", 29, 85, False, 0), ("DEMO-EXPIRED", 100, -1, False, 0),
                     ("DEMO-RECALLED", 100, 75, True, 0)]
        for batch, quantity, expiry, recalled, arrival in specs:
            lots.append({
                "batch_id": batch, "centre_actor_id": actor, "quantity": quantity,
                "available_on": (forecast_month + timedelta(days=arrival)).isoformat(),
                "expires_on": (forecast_month + timedelta(days=expiry)).isoformat(),
                "recalled": int(recalled),
            })
    output.mkdir(parents=True, exist_ok=True)
    for name, records in (("centre_months", history), ("planning_lots", lots)):
        with (output / f"{name}.csv").open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(records[0]))
            writer.writeheader()
            writer.writerows(records)
    metadata = {
        "dataset_version": VERSION, "seed": SEED, "synthetic": True,
        "centres": CENTRE_COUNT, "months_per_centre": MONTHS,
        "held_out_centre_ids": held_out,
        "centre_profiles": "Three volume and seasonal patterns, each represented by ten centres and two held-out centres.",
        "planning_period_start": forecast_month.isoformat(),
        "historical_incoming_assumption": "Confirmed at month opening and available during that month.",
        "planning_snapshot": "Standalone synthetic scenario; arrival and expiry are simulated dates.",
    }
    (output / "manifest.json").write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    generate(Path(__file__).resolve().parents[1] / "forecasting")
