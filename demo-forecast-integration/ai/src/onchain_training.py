"""Train the local AI models from normalized finalized vaccine events."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import json
import math

import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.linear_model import Ridge

from ai.src.anomaly.localnet_transfer import FEATURES
from ai.src.anomaly.transfer_anomaly import CONTAMINATION, RANDOM_SEED
from ai.src.forecasting import add_months


MIN_TRANSFER_EVENTS = 20
MIN_FORECAST_MONTHS = 6
FORECAST_LAGS = 3


@dataclass(frozen=True)
class TrainingRecord:
    signature: str
    event_index: int
    slot: int
    kind: str
    product: str
    recorded_on: date
    clinic: str | None
    quantity: int
    days_remaining: int

    @property
    def identity(self) -> tuple[str, int]:
        return self.signature, self.event_index


@dataclass(frozen=True)
class UsageForecast:
    version: str
    last_closed_month: date
    latest_usage: tuple[int, ...]
    training_rows: int
    holdout_absolute_error: float
    model: Ridge

    def predict(self, start: date) -> int | None:
        """Project through the current and next months from fresh closed history."""
        horizon = (start.year - self.last_closed_month.year) * 12 + start.month - self.last_closed_month.month
        if not 1 <= horizon <= 2:
            return None
        values = list(self.latest_usage)
        for _ in range(horizon):
            prediction = max(0, math.ceil(float(self.model.predict([values[-FORECAST_LAGS:]])[0])))
            values.append(prediction)
        return values[-1]


def _version(name: str, dataset: object) -> str:
    digest = sha256(json.dumps(dataset, default=str, separators=(",", ":")).encode()).hexdigest()
    return f"{name}:{digest[:16]}"


def train_forecasts(
    records: list[TrainingRecord], finalized_on: date, previous: dict[tuple[str, str], UsageForecast],
) -> dict[tuple[str, str], UsageForecast]:
    current_month = finalized_on.replace(day=1)
    last_closed = add_months(current_month, -1)
    monthly: dict[tuple[str, str], dict[date, int]] = defaultdict(lambda: defaultdict(int))
    for row in records:
        if row.kind == "DosesConsumed" and row.clinic is not None:
            period = row.recorded_on.replace(day=1)
            if period < current_month:
                monthly[(row.product, row.clinic)][period] += row.quantity

    models = {}
    for key, usage in monthly.items():
        month = last_closed
        months = []
        while month in usage:
            months.append(month)
            month = add_months(month, -1)
        if len(months) < MIN_FORECAST_MONTHS:
            continue
        months.reverse()
        totals = [usage[period] for period in months]
        version = _version("finalized-usage-ridge-v1", [key, list(zip(months, totals))])
        prior = previous.get(key)
        if prior is not None and prior.version == version:
            models[key] = prior
            continue
        lagged = [totals[index - FORECAST_LAGS:index] for index in range(FORECAST_LAGS, len(totals))]
        targets = totals[FORECAST_LAGS:]
        training_model = Ridge().fit(lagged[:-1], targets[:-1])
        error = abs(float(training_model.predict(lagged[-1:])[0]) - targets[-1])
        models[key] = UsageForecast(
            version, last_closed, tuple(totals[-FORECAST_LAGS:]), len(targets), error,
            Ridge().fit(lagged, targets),
        )
    return models


def train_transfer_anomaly(records: list[TrainingRecord], previous: dict | None) -> dict | None:
    transfers = [row for row in records if row.kind == "QuantityTransferred"]
    if len(transfers) < MIN_TRANSFER_EVENTS:
        return None
    samples = [(row.signature, row.event_index, row.quantity, row.days_remaining) for row in transfers]
    version = _version("finalized-transfer-isolation-forest-v1", samples)
    if previous is not None and previous["version"] == version:
        return previous
    data = pd.DataFrame([(row.quantity, row.days_remaining) for row in transfers], columns=FEATURES)
    holdout_rows = math.ceil(len(data) / 5)
    training = data.iloc[:-holdout_rows]
    holdout = data.iloc[-holdout_rows:]
    model = IsolationForest(
        n_estimators=200, contamination=CONTAMINATION, random_state=RANDOM_SEED, n_jobs=1,
    ).fit(training)
    scores = pd.Series(-model.decision_function(training))
    return {
        "version": version, "features": FEATURES, "dataset_rows": len(data),
        "training_rows": len(training), "holdout_rows": len(holdout),
        "holdout_flagged": int(sum(model.decision_function(holdout) < 0)),
        "medium_cutoff": float(scores.quantile(0.75)), "model": model,
    }
