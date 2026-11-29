"""Evaluate real district Penta3 counts and build a separate synthetic planning scenario."""

import argparse
import hashlib
import json
from datetime import timedelta
from pathlib import Path
from random import Random

import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import OneHotEncoder

from ai.src.forecasting import Lot, propose

SEED = 20261126
DISTRICT = "district_id"
MONTH = "month_start"
TARGET = "penta3_doses_administered"
LAGS = ["lag_1", "lag_2", "lag_3"]
MIN_DISTRICTS_PER_MONTH = 30


def select_evaluation_window(history: pd.DataFrame) -> pd.DataFrame:
    """Choose the longest uninterrupted span meeting the coverage floor."""
    coverage = history.groupby(MONTH)[TARGET].count().sort_index()
    spans = []
    for month in coverage[coverage >= MIN_DISTRICTS_PER_MONTH].index:
        if not spans or month != spans[-1][-1] + pd.offsets.MonthBegin(1):
            spans.append([])
        spans[-1].append(month)
    if not spans:
        raise ValueError("No month meets the minimum district coverage.")
    window = max(spans, key=lambda span: (len(span), span[-1]))
    return history.loc[history[MONTH].isin(window)]


def lag_features(history: pd.DataFrame) -> pd.DataFrame:
    """Create lags using exact earlier calendar months within the same district."""
    rows = history.copy()
    counts = history.set_index([DISTRICT, MONTH])[TARGET]
    for lag, name in enumerate(LAGS, 1):
        keys = pd.MultiIndex.from_arrays([rows[DISTRICT], rows[MONTH] - pd.DateOffset(months=lag)])
        rows[name] = counts.reindex(keys).to_numpy()
    rows["calendar_month"] = rows[MONTH].dt.month.astype(str)
    rows["moving_average"] = rows[LAGS].mean(axis=1, skipna=False)
    return rows.dropna(subset=LAGS)


def fit(train: pd.DataFrame):
    encoder = ColumnTransformer([
        ("calendar_month", OneHotEncoder(handle_unknown="ignore"), ["calendar_month"]),
        ("lags", "passthrough", LAGS),
    ])
    return make_pipeline(encoder, RandomForestRegressor(
        n_estimators=120, min_samples_leaf=5, random_state=SEED, n_jobs=1,
    )).fit(train, train[TARGET])


def planning_scenario(history: pd.DataFrame, rows: pd.DataFrame, method: str) -> dict:
    """Scale fictional centre profiles using forecast-to-history ratios observed in HMIS."""
    month = history[MONTH].max() + pd.offsets.MonthBegin(1)
    recent = history.loc[history[MONTH] >= month - pd.DateOffset(months=12)]
    typical = recent.groupby(DISTRICT)[TARGET].median()
    candidates = typical[(typical > 0) & (recent.groupby(DISTRICT)[TARGET].count() == 12)]
    future = pd.DataFrame({DISTRICT: candidates.index, MONTH: month})
    future = lag_features(pd.concat([history, future], ignore_index=True))
    future = future.loc[future[MONTH] == month].sort_values(DISTRICT)
    if len(future) < 2:
        raise ValueError("At least two districts need twelve recent months for the planning scenario.")
    selected = future.sample(n=min(30, len(future)), random_state=SEED).sort_values(DISTRICT)
    future_counts = fit(rows).predict(selected) if method == "random_forest" else selected[method]
    selected = selected.assign(projected_district_doses=future_counts)
    rng = Random(SEED)
    start = month.date()
    centres = []
    lots = []
    demand = {}
    for number, row in enumerate(selected.itertuples(index=False), 1):
        centre = f"SIM-HMIS-CENTRE-{number:02}"
        base = rng.randint(100, 260)
        ratio = float(row.projected_district_doses / typical[row.district_id])
        demand[centre] = round(base * ratio)
        centres.append({
            "synthetic_centre_id": centre, "hmis_reference_district_id": row.district_id,
            "district_forecast_to_recent_median_ratio": ratio,
            "synthetic_base_monthly_use": base, "synthetic_projected_doses": demand[centre],
        })
        # Include both plentiful and scarce stock cases. Stock is generated
        # from fictional capacity separately from the HMIS forecast adjustment.
        opening = round(base * rng.choice((0.25, 0.6, 1.1, 1.8, 2.4)))
        lots.extend([
            Lot(f"{centre}-EARLY", centre, opening // 3, start, start + timedelta(days=14), False),
            Lot(f"{centre}-REGULAR", centre, opening - opening // 3, start, start + timedelta(days=90), False),
            Lot(f"{centre}-INCOMING", centre, rng.choice((0, 15, 30)), start + timedelta(days=8),
                start + timedelta(days=90), False),
        ])
    return {
        "data_kind": "synthetic_facility_inventory_and_demand",
        "planning_month": start.isoformat(), "seed": SEED, "district_forecast_method": method,
        "method": "Fictional centre capacity multiplied by a real district forecast-to-recent-median ratio. District references supply a trend only and do not establish facility identity.",
        "centres": centres,
        "inventory": [{
            "batch_id": lot.batch_id, "centre_id": lot.centre_actor_id, "quantity": lot.quantity,
            "available_on": lot.available_on.isoformat(), "expires_on": lot.expires_on.isoformat(),
        } for lot in lots],
        "proposals": propose(lots, demand, start),
    }


def run(input_csv: Path, source: str, output: Path, holdout_months: int = 6) -> dict:
    history = pd.read_csv(input_csv, usecols=[DISTRICT, MONTH, TARGET], dtype={DISTRICT: str})
    history[MONTH] = pd.to_datetime(history[MONTH], format="%Y-%m-%d", errors="raise")
    counts = pd.to_numeric(history[TARGET], errors="raise")
    if (history[[DISTRICT, MONTH]].isna().any().any() or not history[MONTH].dt.is_month_start.all()
            or history.duplicated([DISTRICT, MONTH]).any() or not counts.dropna().mod(1).eq(0).all()
            or counts.lt(0).any()):
        raise ValueError("Expected unique district-month rows with nonnegative integer counts.")
    if holdout_months < 1:
        raise ValueError("Holdout length must be positive.")
    history[TARGET] = counts
    history = select_evaluation_window(history)
    rows = lag_features(history).dropna(subset=[TARGET])
    cutoff = history[MONTH].max() - pd.DateOffset(months=holdout_months - 1)
    train = rows.loc[rows[MONTH] < cutoff]
    test = rows.loc[rows[MONTH] >= cutoff].copy()
    if train.empty or test.empty:
        raise ValueError("Insufficient consecutive monthly data for the requested holdout.")
    test["random_forest"] = fit(train).predict(test)
    errors = {name: float(mean_absolute_error(test[TARGET], test[name]))
              for name in ("moving_average", "random_forest", "lag_1")}
    selected_method = min(errors, key=errors.get)
    scenario = planning_scenario(history, rows, selected_method)
    report = {
        "data_kind": "reported_hmis_district_penta3_counts", "source": source,
        "input_sha256": hashlib.sha256(input_csv.read_bytes()).hexdigest(), "model_seed": SEED,
        "month_first": history[MONTH].min().date().isoformat(),
        "month_last": history[MONTH].max().date().isoformat(),
        "source_observations": int(counts.count()),
        "observations_in_evaluation_window": int(history[TARGET].count()),
        "districts": history[DISTRICT].nunique(),
        "window_selection": f"Longest consecutive period with at least {MIN_DISTRICTS_PER_MONTH} districts per month. Ties use the most recent period.",
        "holdout_start": cutoff.date().isoformat(), "train_rows": len(train), "test_rows": len(test),
        "test_districts": test[DISTRICT].nunique(), "mean_absolute_error_doses": errors,
        "protocol": "Fixed model fitted before holdout. Each one-month forecast uses previously reported doses and calendar month.",
        "selected_for_synthetic_scenario": selected_method,
        "synthetic_proposals": len(scenario["proposals"]),
    }
    output.mkdir(parents=True, exist_ok=True)
    test[[DISTRICT, MONTH, TARGET, "lag_1", "moving_average", "random_forest"]].sort_values(
        [DISTRICT, MONTH]).to_csv(output / "holdout_predictions.csv", index=False)
    for name, artifact in (("evaluation", report), ("synthetic_redistribution", scenario)):
        (output / f"{name}.json").write_text(json.dumps(artifact, indent=2) + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_csv", type=Path)
    parser.add_argument("--source", required=True)
    parser.add_argument("--output", type=Path, default=Path("ai/artifacts/hmis"))
    parser.add_argument("--holdout-months", type=int, default=6)
    args = parser.parse_args()
    print(json.dumps(run(args.input_csv, args.source, args.output, args.holdout_months), indent=2))
