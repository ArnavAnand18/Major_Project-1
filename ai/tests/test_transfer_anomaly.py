"""Tests for deterministic, advisory transfer anomaly scoring."""

from pathlib import Path

import pandas as pd

from ai.src.anomaly.transfer_anomaly import (
    FEATURE_VERSION,
    MODEL_VERSION,
    run_anomaly_job,
    train_and_score,
)


ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "data/fixtures/custody_transfers.csv"


def test_known_synthetic_long_transfer_is_high_review_risk_and_repeatable() -> None:
    transfers = pd.read_csv(FIXTURE)
    first = train_and_score(transfers)
    second = train_and_score(transfers)

    long_transfer = first.results.loc[first.results["chain_event_id"] == "known-long-transfer-001"].iloc[0]
    assert long_transfer["review_risk"] == "high"
    assert first.results[["chain_event_id", "review_score", "review_risk"]].equals(
        second.results[["chain_event_id", "review_score", "review_risk"]]
    )
    assert MODEL_VERSION == first.metadata["model_version"]
    assert FEATURE_VERSION == first.metadata["feature_version"]
    assert "not a fraud" in long_transfer["review_message"]


def test_job_persists_model_metadata_and_advisory_results(tmp_path: Path) -> None:
    run = run_anomaly_job(FIXTURE, tmp_path)

    assert (tmp_path / "transfer_anomaly_model.joblib").is_file()
    assert (tmp_path / "transfer_anomaly_metadata.json").is_file()
    assert (tmp_path / "transfer_anomaly_results.csv").is_file()
    assert run.metadata["data_version"].startswith("sha256:")
    assert set(run.results["review_risk"]).issubset({"low", "medium", "high"})


def test_invalid_transfer_time_is_rejected() -> None:
    transfers = pd.read_csv(FIXTURE).head(10).copy()
    transfers.loc[0, "confirmed_at"] = "2025-01-01T00:00:00Z"

    try:
        train_and_score(transfers)
    except ValueError as exc:
        assert "confirmed before" in str(exc)
    else:
        raise AssertionError("Expected invalid transfer time to be rejected.")
