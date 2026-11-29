"""Evaluate one-month dose-use forecasts and produce synthetic stock proposals."""

import argparse
import hashlib
import json
import math
from dataclasses import asdict, dataclass
from datetime import date, timedelta
from pathlib import Path

import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder

from data.generators.generate_simulated_data import add_months

MODEL_VERSION = "monthly-dose-use-rf-v1"
SEED = 20261126
HOLDOUT_MONTHS = 12
CENTRE = "centre_actor_id"
TARGET = "doses_used"
STOCK = ["opening_stock", "confirmed_incoming", "expiring_stock", "days_to_earliest_expiry"]
LAGS = ["lag_1", "lag_2", "lag_3"]
NUMERIC = [*STOCK, *LAGS, "previous_stockout"]


def features(history: pd.DataFrame) -> pd.DataFrame:
    rows = history.sort_values([CENTRE, "period_start"]).copy()
    grouped = rows.groupby(CENTRE)
    for lag, name in enumerate(LAGS, start=1):
        rows[name] = grouped[TARGET].shift(lag)
    rows["previous_stockout"] = grouped["stockout_flag"].shift(1)
    rows["month"] = rows["period_start"].dt.month.astype(str)
    rows["moving_average"] = rows[LAGS].mean(axis=1, skipna=False)
    return rows.dropna(subset=LAGS)


def model():
    encoder = ColumnTransformer([
        ("categories", OneHotEncoder(handle_unknown="ignore"), [CENTRE, "month"]),
        ("numeric", "passthrough", NUMERIC),
    ])
    return make_pipeline(encoder, RandomForestRegressor(
        n_estimators=200, min_samples_leaf=3, random_state=SEED, n_jobs=1,
    ))


def evaluate(train: pd.DataFrame, test: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    predictions = test.copy()
    predictions["random_forest"] = model().fit(train, train[TARGET]).predict(test)
    metrics = {
        "train_rows": len(train),
        "test_rows": len(test),
        "training_centres": train[CENTRE].nunique(),
        "testing_centres": test[CENTRE].nunique(),
        "moving_average_mae": mean_absolute_error(predictions[TARGET], predictions["moving_average"]),
        "random_forest_mae": mean_absolute_error(predictions[TARGET], predictions["random_forest"]),
    }
    return predictions, metrics


@dataclass(frozen=True)
class Lot:
    batch_id: str
    centre_actor_id: str
    quantity: int
    available_on: date
    expires_on: date
    recalled: bool


def cover_demand(lots: list[Lot], demand: int, start: date) -> tuple[dict[date, int], list[int]]:
    """Spread integer monthly demand across days, consuming eligible lots earliest-expiry-first."""
    days = (add_months(start, 1) - start).days
    remaining = [lot.quantity for lot in lots]
    unmet = {}
    for offset in range(days):
        day = start + timedelta(days=offset)
        need = ((offset + 1) * demand // days) - (offset * demand // days)
        for index, lot in enumerate(lots):
            if not lot.available_on <= day <= lot.expires_on:
                continue
            consumed = min(need, remaining[index])
            remaining[index] -= consumed
            need -= consumed
            if not need:
                break
        if need:
            unmet[day] = need
    return unmet, remaining


def propose(lots: list[Lot], demand: dict[str, int], start: date) -> list[dict]:
    """Allocate immediately available donor surplus to unmet demand before each lot expires."""
    gaps = {}
    surplus = []
    for centre, quantity in sorted(demand.items()):
        eligible = sorted(
            (lot for lot in lots if lot.centre_actor_id == centre and not lot.recalled and lot.expires_on >= start),
            key=lambda lot: (lot.expires_on, lot.batch_id),
        )
        unmet, remaining = cover_demand(eligible, quantity, start)
        gaps[centre] = unmet
        if not unmet:
            surplus.extend((lot, units) for lot, units in zip(eligible, remaining) if units and lot.available_on <= start)
    proposals = []
    for lot, units in sorted(surplus, key=lambda entry: (entry[0].expires_on, entry[0].batch_id, entry[0].centre_actor_id)):
        for centre, unmet in sorted(gaps.items(), key=lambda entry: (-sum(entry[1].values()), entry[0])):
            if centre == lot.centre_actor_id or not units:
                continue
            shortage = sum(unmet.values())
            available = units
            for day in sorted(unmet):
                if day > lot.expires_on or not units:
                    break
                allocated = min(units, unmet[day])
                units -= allocated
                unmet[day] -= allocated
            if units < available:
                proposals.append({
                    "source_centre_actor_id": lot.centre_actor_id, "destination_centre_actor_id": centre,
                    "batch_id": lot.batch_id, "expires_on": lot.expires_on.isoformat(),
                    "quantity": available - units, "remaining_shortage_before_proposal": shortage,
                    "available_source_surplus_before_proposal": available, "status": "proposed",
                })
    return proposals


def run(source: Path, output: Path) -> dict:
    history_path = source / "centre_months.csv"
    lots_path = source / "planning_lots.csv"
    manifest = json.loads((source / "manifest.json").read_text(encoding="utf-8"))
    history = pd.read_csv(history_path, parse_dates=["period_start", "snapshot_as_of"])
    if history.duplicated([CENTRE, "period_start"]).any() or not (history.snapshot_as_of < history.period_start).all():
        raise ValueError("Centre-month records must be unique and snapshots must precede the forecast month.")
    planning_start = date.fromisoformat(manifest["planning_period_start"])
    expected_months = pd.date_range(end=pd.Timestamp(planning_start) - pd.offsets.MonthBegin(1),
                                    periods=manifest["months_per_centre"], freq="MS")
    if any(not pd.DatetimeIndex(sorted(rows.period_start)).equals(expected_months) for _, rows in history.groupby(CENTRE)):
        raise ValueError("Each centre must have uninterrupted history ending before the planning month.")
    centres = set(history[CENTRE])
    # Version 2 fixtures predate the explicit centre split.
    held_out_ids = manifest.get("held_out_centre_ids", sorted(centres)[-max(1, len(centres) // 5):])
    held_out = set(held_out_ids)
    if len(centres) != manifest["centres"] or not held_out or not held_out < centres:
        raise ValueError("The manifest must identify a nonempty held-out subset of the recorded centres.")
    rows = features(history)
    cutoff = pd.Timestamp(add_months(planning_start, -HOLDOUT_MONTHS))
    train = rows.loc[rows.period_start < cutoff]
    test = rows.loc[rows.period_start >= cutoff]
    temporal_predictions, temporal = evaluate(train, test)
    new_centre_predictions, new_centres = evaluate(
        train.loc[~train[CENTRE].isin(held_out)], test.loc[test[CENTRE].isin(held_out)],
    )
    # The demo forecasts centres with known histories, matching the temporal test.
    selected = "random_forest" if temporal["random_forest_mae"] < temporal["moving_average_mae"] else "moving_average"
    final_model = model().fit(rows, rows[TARGET])
    lots = [Lot(row.batch_id, row.centre_actor_id, row.quantity, row.available_on.date(),
                row.expires_on.date(), bool(row.recalled))
            for row in pd.read_csv(lots_path, parse_dates=["available_on", "expires_on"]).itertuples(index=False)]
    future_rows = []
    for centre in sorted(history[CENTRE].unique()):
        eligible = [lot for lot in lots if lot.centre_actor_id == centre and not lot.recalled and lot.expires_on >= lot.available_on and lot.expires_on >= planning_start]
        opening = [lot for lot in eligible if lot.available_on <= planning_start]
        month_end = add_months(planning_start, 1)
        future_rows.append({
            CENTRE: centre, "period_start": pd.Timestamp(planning_start),
            "opening_stock": sum(lot.quantity for lot in opening),
            "confirmed_incoming": sum(lot.quantity for lot in eligible if planning_start < lot.available_on < month_end),
            "expiring_stock": sum(lot.quantity for lot in opening if lot.expires_on < month_end),
            "days_to_earliest_expiry": min(((lot.expires_on - planning_start).days for lot in opening), default=0),
        })
    future = features(pd.concat([history, pd.DataFrame(future_rows)], ignore_index=True))
    future = future.loc[future.period_start == pd.Timestamp(planning_start)].copy()
    future["random_forest"] = final_model.predict(future)
    demand = dict(zip(future[CENTRE], future[selected].map(math.ceil)))
    proposals = propose(lots, demand, planning_start)
    report = {
        "dataset_version": manifest["dataset_version"], "model_version": MODEL_VERSION,
        "dataset_seed": manifest["seed"], "model_seed": SEED,
        "input_sha256": {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in (history_path, lots_path)},
        **temporal, "holdout_start": cutoff.date().isoformat(),
        "test_protocol": "One-month-ahead predictions with previous completed months available. The temporal test covers all centres. The separate new-centre test trains on earlier months from the other centres only.",
        "held_out_centre_ids": sorted(held_out),
        "new_centre_evaluation": new_centres,
        "target": "Simulated doses used; stockouts can suppress observed usage.",
        "selected_for_demo": selected, "planning_period_start": planning_start.isoformat(),
        "final_refit_rows": len(rows),
        "planning_assumptions": "Uniform daily expected use, inclusive expiry, immediate hypothetical transfers, simulated stock only. Staff review required.",
        "recommendation_count": len(proposals),
    }
    output.mkdir(parents=True, exist_ok=True)
    prediction_columns = [CENTRE, "period_start", TARGET, "moving_average", "random_forest"]
    temporal_predictions[prediction_columns].to_csv(output / "holdout_predictions.csv", index=False)
    new_centre_predictions[prediction_columns].to_csv(output / "new_centre_predictions.csv", index=False)
    future[[CENTRE, "period_start", *STOCK, "moving_average", "random_forest"]].assign(
        selected_demand=future[CENTRE].map(demand),
    ).to_csv(output / "next_month_forecasts.csv", index=False)
    (output / "evaluation.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (output / "redistribution_proposals.json").write_text(json.dumps(proposals, indent=2) + "\n", encoding="utf-8")
    joblib.dump(final_model, output / "random_forest.joblib")
    return report


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=root / "data/forecasting")
    parser.add_argument("--output", type=Path, default=root / "ai/artifacts/forecasting")
    args = parser.parse_args()
    print(json.dumps(run(args.source, args.output), indent=2))
