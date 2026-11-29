"""Allocate live batch stock using finalized usage history or demo forecasts."""

import hashlib
import json
import math
from datetime import date
from functools import lru_cache
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from app.onchain_ai import TrainingSnapshot

import joblib
import pandas as pd

from ai.src.forecasting import CENTRE, MODEL_VERSION, STOCK, Lot, add_months, cover_demand, features, propose
from app.core.config import PROJECT_ROOT


@lru_cache(maxsize=1)
def _inputs():
    folder = PROJECT_ROOT / "ai/artifacts/forecasting_large"
    report = json.loads((folder / "evaluation.json").read_text())
    history_path = PROJECT_ROOT / "data/forecasting_large/centre_months.csv"
    if (report["model_version"] != MODEL_VERSION
            or hashlib.sha256(history_path.read_bytes()).hexdigest() != report["input_sha256"][history_path.name]):
        raise ValueError("Forecast model metadata and synthetic history do not match.")
    history = pd.read_csv(history_path, parse_dates=["period_start"]).sort_values("period_start")
    recent = history.groupby(CENTRE).tail(3)
    rank = recent.groupby(CENTRE)["doses_used"].mean().sort_values(kind="stable")
    donor, recipient = rank.index[len(rank) // 4], rank.index[3 * len(rank) // 4]
    profiles = [donor, recipient]
    normally_stocked = history.loc[history[CENTRE].isin(profiles)
                                   & history["stockout_flag"].eq(0)
                                   & history["opening_stock"].gt(0)]
    stock_features = normally_stocked.groupby(CENTRE).tail(1).set_index(CENTRE).loc[profiles, STOCK].reset_index()
    return joblib.load(folder / "random_forest.joblib"), recent[recent[CENTRE].isin(profiles)], stock_features


def forecast_transfer(
    batch_id: str, start: date, expires: date, balances: tuple[int, int], *, replenishment: bool = False,
    snapshot: "TrainingSnapshot | None" = None, product: str = "",
    source_centre: tuple[str, str] | None = None, destination_centre: tuple[str, str] | None = None,
) -> dict:
    if snapshot and destination_centre and (replenishment or source_centre):
        recipient, recipient_wallet = destination_centre
        recipient_model = snapshot.forecasts.get((product, recipient_wallet))
        donor, donor_wallet = source_centre if source_centre else ("", "")
        donor_model = snapshot.forecasts.get((product, donor_wallet))
        recipient_usage = recipient_model.predict(start) if recipient_model else None
        donor_usage = donor_model.predict(start) if donor_model and not replenishment else None
        if recipient_usage is not None and (replenishment or donor_usage is not None):
            demand = {recipient: recipient_usage}
            if donor_usage is not None:
                demand[donor] = donor_usage
            version = "+".join(
                fit.version for fit in (None if replenishment else donor_model, recipient_model) if fit is not None
            )
            return _allocate(batch_id, start, expires, balances, demand, donor, recipient, replenishment,
                             version, "solana_finalized")

    model, history, stock_features = _inputs()
    donor, recipient = stock_features[CENTRE]
    if replenishment:
        stock_features = stock_features.loc[stock_features[CENTRE] == recipient]
        history = history.loc[history[CENTRE] == recipient]
    # Predict usage under a representative stocked scenario. Feeding in zero
    # opening stock made the model predict zero observed use at the centre
    # most in need of a transfer. Live stock constrains allocation below.
    rows = stock_features.assign(period_start=pd.Timestamp(start))
    offsets = 3 - history.groupby(CENTRE).cumcount()
    prior = history.assign(period_start=pd.to_datetime([add_months(start, -offset) for offset in offsets]))
    prepared = features(pd.concat([prior, rows], ignore_index=True))
    current = prepared[prepared["period_start"] == pd.Timestamp(start)]
    demand = dict(zip(current[CENTRE], map(math.ceil, model.predict(current))))
    return _allocate(batch_id, start, expires, balances, demand, donor, recipient, replenishment,
                     MODEL_VERSION, "synthetic_demo")


def _allocate(
    batch_id: str, start: date, expires: date, balances: tuple[int, int], demand: dict[str, int],
    donor: str, recipient: str, replenishment: bool, version: str, training_source: str,
) -> dict:
    destination_lot = Lot(batch_id, recipient, balances[1], start, expires, False)
    if replenishment:
        unmet, _ = cover_demand([destination_lot], demand[recipient], start)
        shortage_before_expiry = sum(units for day, units in unmet.items() if day <= expires)
        quantity = min(balances[0], shortage_before_expiry)
    else:
        source_lot = Lot(batch_id, donor, balances[0], start, expires, False)
        proposals = propose([source_lot, destination_lot], demand, start)
        quantity = next((item["quantity"] for item in proposals
                         if item["source_centre_actor_id"] == donor), 0)
    return {
        "forecast_start": start.isoformat(), "expiry": expires.isoformat(),
        "model_version": version, "training_source": training_source, "source_profile": None if replenishment else donor,
        "destination_profile": recipient,
        "source_stock": balances[0], "destination_stock": balances[1],
        "source_forecast": demand.get(donor), "destination_forecast": demand[recipient],
        "quantity": quantity,
    }
