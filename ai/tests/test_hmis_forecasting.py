import pandas as pd

from ai.src.hmis_forecasting import DISTRICT, MONTH, TARGET, lag_features, select_evaluation_window
from data.generators.import_hmis_penta3 import aggregate


def test_aggregation_preserves_confirmed_zero_and_excludes_partial_district_month():
    def row(subdistrict, month, count):
        return {"state_code": "1", "district_code": "2", "subdistrict_code": subdistrict,
                "date": month, "child_penta3": count}

    panel, metadata = aggregate([
        row("3", "2020-01-01", 0), row("4", "2020-01-01", 10),
        row("3", "2020-02-01", 6), row("4", "2020-02-01", None),
        row("3", "2020-03-01", 2), row("3", "2020-03-01", 3), row("4", "2020-03-01", 10),
    ])
    assert panel[[MONTH, TARGET]].to_dict("records") == [{MONTH: "2020-01-01", TARGET: 10}]
    assert metadata["excluded_incomplete_district_months"] == 2


def test_lags_do_not_bridge_missing_months_or_use_current_counts():
    history = pd.DataFrame({
        DISTRICT: ["1:2"] * 7,
        MONTH: pd.to_datetime(["2020-01-01", "2020-02-01", "2020-03-01", "2020-04-01",
                               "2020-06-01", "2020-07-01", "2020-08-01"]),
        TARGET: [10, 20, 30, 999, 10, 20, 30],
    })
    result = lag_features(history)
    assert result[MONTH].dt.month.to_list() == [4]
    assert result["moving_average"].to_list() == [20]


def test_window_selects_longest_covered_span_without_bridging_sparse_months():
    months = pd.date_range("2020-01-01", periods=6, freq="MS")
    history = pd.DataFrame([
        {DISTRICT: str(district), MONTH: month, TARGET: 1}
        for month, coverage in zip(months, [30, 30, 1, 30, 30, 30])
        for district in range(coverage)
    ])
    assert list(select_evaluation_window(history)[MONTH].unique()) == list(months[3:])
