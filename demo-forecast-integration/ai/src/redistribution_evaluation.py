"""Compare redistribution policies against simulated requests and inventory."""

import argparse
import csv
import json
from collections import defaultdict
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from random import Random
from statistics import mean

from ai.src.forecasting import Lot, cover_demand, propose
from data.generators.generate_simulated_data import add_months

SEED = 20261126
POLICIES = ("no_redistribution", "simple_surplus", "expiry_aware")


def simple_surplus(lots: list[Lot], forecast: dict[str, int], start: date) -> list[dict]:
    """Transfer pooled surplus to the largest pooled shortages, using batch ID order."""
    totals = defaultdict(int)
    end = add_months(start, 1)
    available_now = []
    for lot in lots:
        if lot.recalled or lot.expires_on < max(start, lot.available_on) or lot.available_on >= end:
            continue
        totals[lot.centre_actor_id] += lot.quantity
        if lot.available_on <= start:
            available_now.append(lot)
    surplus = {centre: max(0, totals[centre] - doses) for centre, doses in forecast.items()}
    shortage = {centre: max(0, doses - totals[centre]) for centre, doses in forecast.items()}
    proposals = []
    for lot in sorted(available_now, key=lambda lot: (lot.centre_actor_id, lot.batch_id)):
        source = lot.centre_actor_id
        remaining = min(lot.quantity, surplus[source])
        if not remaining:
            continue
        for destination in sorted(shortage, key=lambda centre: (-shortage[centre], centre)):
            if not remaining or not shortage[destination]:
                break
            quantity = min(remaining, shortage[destination])
            proposals.append({
                "source_centre_actor_id": source, "destination_centre_actor_id": destination,
                "batch_id": lot.batch_id, "quantity": quantity,
            })
            remaining -= quantity
            shortage[destination] -= quantity
            surplus[source] -= quantity
    return proposals


def apply_transfers(lots: list[Lot], proposals: list[dict], start: date) -> list[Lot]:
    stock = {(lot.centre_actor_id, lot.batch_id): lot for lot in lots}
    if len(stock) != len(lots):
        raise ValueError("Inventory keys must be unique within each centre.")
    transferred = []
    for proposal in proposals:
        key = (proposal["source_centre_actor_id"], proposal["batch_id"])
        destination = proposal["destination_centre_actor_id"]
        lot = stock[key]
        quantity = proposal["quantity"]
        if (not 0 < quantity <= lot.quantity or lot.recalled or destination == key[0]
                or not lot.available_on <= start <= lot.expires_on):
            raise ValueError(f"Invalid transfer from batch {lot.batch_id}.")
        stock[key] = replace(lot, quantity=lot.quantity - quantity)
        transferred.append(replace(lot, centre_actor_id=destination, quantity=quantity, available_on=start))
    return [lot for lot in [*stock.values(), *transferred] if lot.quantity]


def score(lots: list[Lot], requests: dict[str, int], start: date) -> tuple[dict[str, int], int]:
    by_centre = defaultdict(list)
    for lot in lots:
        if not lot.recalled and lot.expires_on >= max(start, lot.available_on):
            by_centre[lot.centre_actor_id].append(lot)
    gaps = {}
    expired = 0
    end = add_months(start, 1)
    for centre, requested in requests.items():
        eligible = sorted(by_centre[centre], key=lambda lot: (lot.expires_on, lot.batch_id))
        unmet, remaining = cover_demand(eligible, requested, start)
        gaps[centre] = sum(unmet.values())
        expired += sum(units for lot, units in zip(eligible, remaining) if lot.expires_on < end)
    return gaps, expired


def evaluate(lots: list[Lot], forecast: dict[str, int], start: date, repetitions: int) -> list[dict]:
    rng = Random(SEED)
    # Use the same request draws across scenarios as well as policies.
    requests = [
        {centre: max(0, round(rng.gauss(doses, doses * 0.15))) for centre, doses in sorted(forecast.items())}
        for _ in range(repetitions)
    ]
    delayed_centres = set(rng.sample(sorted(forecast), max(1, len(forecast) // 5)))
    close_to_expiry = {(lot.centre_actor_id, lot.batch_id) for lot in lots
                       if lot.available_on <= start and lot.expires_on > start + timedelta(days=7)
                       and rng.random() < 0.20}
    scenarios = {
        "original_snapshot": lots,
        "delayed_deliveries": [
            replace(lot, available_on=lot.available_on + timedelta(days=14))
            if lot.available_on > start and lot.centre_actor_id in delayed_centres else lot
            for lot in lots
        ],
        "near_expiry_stock": [
            replace(lot, expires_on=start + timedelta(days=7))
            if (lot.centre_actor_id, lot.batch_id) in close_to_expiry else lot
            for lot in lots
        ],
    }
    results = []
    for scenario, inventory in scenarios.items():
        plans = {
            "no_redistribution": [],
            "simple_surplus": simple_surplus(inventory, forecast, start),
            "expiry_aware": propose(inventory, forecast, start),
        }
        baseline = [score(inventory, draw, start)[0] for draw in requests]
        for policy in POLICIES:
            proposals = plans[policy]
            donors = {proposal["source_centre_actor_id"] for proposal in proposals}
            after = apply_transfers(inventory, proposals, start)
            for trial, (draw, original_gaps) in enumerate(zip(requests, baseline), 1):
                gaps, expired = score(after, draw, start)
                results.append({
                    "scenario": scenario, "policy": policy, "trial": trial,
                    "requested_doses": sum(draw.values()),
                    "unmet_doses": sum(gaps.values()), "expired_doses": expired,
                    "donors_with_new_shortages": sum(gaps[donor] > 0 and original_gaps[donor] == 0 for donor in donors),
                    "donor_added_unmet_doses": sum(max(0, gaps[donor] - original_gaps[donor]) for donor in donors),
                    "proposals": len(proposals), "transferred_doses": sum(row["quantity"] for row in proposals),
                })
    return results


def run(forecasts: Path, inventory: Path, output: Path, repetitions: int) -> dict:
    if repetitions < 1:
        raise ValueError("At least one repetition is required.")
    with forecasts.open(newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    months = {row["period_start"] for row in rows}
    forecast = {row["centre_actor_id"]: int(row["selected_demand"]) for row in rows}
    if not rows or len(months) != 1 or len(forecast) != len(rows) or min(forecast.values()) < 0:
        raise ValueError("Expected unique centre forecasts for a single month.")
    start = date.fromisoformat(months.pop())
    with inventory.open(newline="", encoding="utf-8") as handle:
        lots = [Lot(row["batch_id"], row["centre_actor_id"], int(row["quantity"]),
                    date.fromisoformat(row["available_on"]), date.fromisoformat(row["expires_on"]),
                    row["recalled"] == "1") for row in csv.DictReader(handle)]
    if any(lot.quantity < 0 or lot.centre_actor_id not in forecast for lot in lots):
        raise ValueError("Inventory must be nonnegative and belong to a forecast centre.")
    results = evaluate(lots, forecast, start, repetitions)
    groups = defaultdict(list)
    for row in results:
        groups[row["scenario"], row["policy"]].append(row)
    metrics = ("unmet_doses", "expired_doses", "donors_with_new_shortages", "donor_added_unmet_doses",
               "proposals", "transferred_doses")
    report = {
        "data_kind": "synthetic policy simulation",
        "planning_month": start.isoformat(), "centres": len(forecast), "seed": SEED, "repetitions": repetitions,
        "assumptions": "Plans use forecast counts and scenario inventory. All policies face the same simulated monthly requests, drawn around the forecast with 15% standard deviation and spread evenly over the month. Transfers occur immediately at month start. Delays and shortened expiry are visible during planning. Expiry totals count doses expiring within the month.",
        "summary": [
            {"scenario": scenario, "policy": policy,
             **{f"mean_{metric}": mean(row[metric] for row in group) for metric in metrics}}
            for (scenario, policy), group in groups.items()
        ],
    }
    output.mkdir(parents=True, exist_ok=True)
    with (output / "trials.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)
    (output / "evaluation.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--forecasts", type=Path, default=Path("ai/artifacts/forecasting_large/next_month_forecasts.csv"))
    parser.add_argument("--inventory", type=Path, default=Path("data/forecasting_large/planning_lots.csv"))
    parser.add_argument("--output", type=Path, default=Path("ai/artifacts/redistribution_evaluation"))
    parser.add_argument("--repetitions", type=int, default=20)
    args = parser.parse_args()
    print(json.dumps(run(args.forecasts, args.inventory, args.output, args.repetitions), indent=2))
