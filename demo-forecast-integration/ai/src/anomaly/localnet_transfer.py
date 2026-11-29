"""Train the Isolation Forest used for advisory localnet transfer review."""

import hashlib
import json
from pathlib import Path
from random import Random

import joblib
import pandas as pd
from sklearn.ensemble import IsolationForest
from sklearn.metrics import average_precision_score, precision_recall_fscore_support
from sklearn.model_selection import train_test_split

from ai.src.anomaly.transfer_anomaly import CONTAMINATION, RANDOM_SEED

MODEL_VERSION = "localnet-transfer-isolation-forest-v1"
FEATURES = ["quantity", "expiry_days_at_transfer"]
ARTIFACT = "ai/artifacts/anomaly/localnet_transfer.joblib"
DATASET = "data/anomaly/localnet_transfers.csv"


def generate_dataset(root: Path) -> Path:
    """Generate 47,500 nominal scenarios and 2,500 labelled challenge cases."""
    fixture = pd.read_csv(root / "data/fixtures/custody_transfers.csv", usecols=["quantity"])
    scale = fixture["quantity"].tolist()
    random = Random(RANDOM_SEED)
    rows = []
    for index in range(50_000):
        # Most shipments are fractions of the source fixture's lot sizes.
        base = random.choice(scale)
        quantity = round(base * random.triangular(0.03, 1.0, 0.75))
        days = round(random.triangular(7, 730, 280))
        scenario = "nominal"
        if index < 2_500:
            scenario = ("large_shipment", "short_remaining_expiry")[index % 2]
            if scenario == "large_shipment":
                quantity = round(base * random.uniform(1.2, 4.0))
            else:
                days = random.randint(0, 10)
        rows.append((f"SIM-{index + 1:05}", quantity, days, scenario))
    random.shuffle(rows)
    path = root / DATASET
    path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(rows, columns=["transfer_id", *FEATURES, "scenario"]).to_csv(path, index=False)
    return path


def train(root: Path) -> dict:
    fixture = generate_dataset(root)
    transfers = pd.read_csv(fixture)
    labels = transfers["scenario"].ne("nominal")
    training, holdout = train_test_split(
        transfers, test_size=0.2, random_state=RANDOM_SEED, stratify=labels,
    )
    model = IsolationForest(
        n_estimators=200, contamination=CONTAMINATION, random_state=RANDOM_SEED, n_jobs=1,
    ).fit(training[FEATURES])
    scores = pd.Series(-model.decision_function(training[FEATURES]))
    expected = holdout["scenario"].ne("nominal")
    held_scores = -model.decision_function(holdout[FEATURES])
    precision, recall, f1, _ = precision_recall_fscore_support(
        expected, held_scores > 0, average="binary", zero_division=0,
    )
    artifact = {
        "version": MODEL_VERSION,
        "features": FEATURES,
        "dataset_rows": len(transfers),
        "training_rows": len(training),
        "holdout_rows": len(holdout),
        "injected_rows": int(labels.sum()),
        "training_sha256": hashlib.sha256(fixture.read_bytes()).hexdigest(),
        "medium_cutoff": float(scores.quantile(0.75)),
        "model": model,
    }
    path = root / ARTIFACT
    path.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(artifact, path)
    report = {key: value for key, value in artifact.items() if key != "model"}
    report["holdout_metrics"] = {
        "precision": precision, "recall": recall, "f1": f1,
        "average_precision": average_precision_score(expected, held_scores),
    }
    path.with_name("localnet_transfer_evaluation.json").write_text(json.dumps(report, indent=2) + "\n")
    return artifact


def score(artifact: dict, values: list[tuple[int, int]]) -> list[tuple[float, str]]:
    if not values:
        return []
    model = artifact["model"]
    decision = model.decision_function(pd.DataFrame(values, columns=FEATURES))
    return [
        (float(-value), "high" if value < 0 else "medium" if -value >= artifact["medium_cutoff"] else "low")
        for value in decision
    ]


if __name__ == "__main__":
    trained = train(Path(__file__).resolve().parents[3])
    print(f"Saved {trained['version']} using {trained['training_rows']} of {trained['dataset_rows']} simulated transfer records.")
