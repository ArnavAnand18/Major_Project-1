from datetime import date

import pandas as pd

from ai.src.forecasting import CENTRE, Lot, features, propose, run
from data.generators.generate_forecasting_data import CENTRE_COUNT, MONTHS, generate


def test_forecast_features_only_use_prior_usage_and_stockouts(tmp_path):
    generate(tmp_path)
    rows = pd.read_csv(tmp_path / "centre_months.csv", parse_dates=["period_start", "snapshot_as_of"])
    assert len(rows) == CENTRE_COUNT * MONTHS
    assert (rows.snapshot_as_of < rows.period_start).all()
    first = rows.iloc[:4].copy()
    first["doses_used"] = [10, 20, 30, 999]
    first["stockout_flag"] = [0, 0, 0, 1]
    prediction = features(first).iloc[0]
    assert prediction["moving_average"] == 20
    assert prediction["previous_stockout"] == 0


def test_evaluation_reports_temporal_and_unseen_centre_holdouts(tmp_path):
    source = tmp_path / "data"
    output = tmp_path / "results"
    generate(source)
    report = run(source, output)
    assert (report["train_rows"], report["test_rows"]) == (990, 360)
    unseen = report["new_centre_evaluation"]
    assert (unseen["train_rows"], unseen["test_rows"]) == (792, 72)
    assert (unseen["training_centres"], unseen["testing_centres"]) == (24, 6)
    predictions = pd.read_csv(output / "new_centre_predictions.csv")
    assert set(predictions[CENTRE]) == set(report["held_out_centre_ids"])
    assert predictions.period_start.min() == report["holdout_start"]


def test_proposals_preserve_donor_demand_and_respect_arrival_expiry_and_recall():
    start = date(2026, 11, 1)
    end = date(2026, 11, 30)
    stock = [
        Lot("early", "source", 20, start, date(2026, 11, 10), False),
        Lot("later", "source", 20, start, end, False),
        Lot("future", "source", 100, date(2026, 11, 15), end, False),
        Lot("expired", "source", 100, start, date(2026, 10, 31), False),
        Lot("recalled", "source", 100, start, end, True),
    ]
    proposals = propose(stock, {"source": 30, "destination": 30, "other": 30}, start)
    assert [(row["batch_id"], row["quantity"]) for row in proposals] == [("early", 10), ("later", 16)]


def test_no_transfer_when_receiver_already_covers_demand_before_expiry():
    start = date(2026, 11, 1)
    stock = [
        Lot("donor", "source", 50, start, date(2026, 11, 10), False),
        Lot("receiver", "destination", 10, start, date(2026, 11, 30), False),
    ]
    assert propose(stock, {"source": 10, "destination": 30}, start) == []
