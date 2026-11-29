# Transfer anomaly detection

**Status:** Initial offline, simulated-data implementation.

## Purpose

The model ranks unusual **synthetic custody-transfer patterns** for staff review.
It does not detect fraud and does not determine vaccine quality, potency, safety,
or clinical suitability.

## Input and features

The local job reads `data/fixtures/custody_transfers.csv` and uses:

- origin and destination actor IDs (one-hot encoded);
- whole-dose quantity;
- simulated travel-duration proxy (`confirmed_at - requested_at`);
- expiry days at transfer; and
- missing-value indicators for origin, destination, and transfer duration.

The fixture is deterministic and non-sensitive. Duration is a simulated proxy,
not proof of real transport duration.

## Reproducibility and thresholds

The model is `IsolationForest` with fixed seed `20261021`, 200 trees, and
contamination `0.05`. The output is review prioritisation:

| Review risk | Rule |
|---|---|
| High | Isolation Forest outlier prediction at the configured contamination fraction. |
| Medium | Review score at or above the training-set 75th percentile, excluding high. |
| Low | Below the medium threshold. |

Scores are not probabilities and must not be interpreted as a diagnosis or a
finding of wrongdoing.

## Run locally

From the project root:

```sh
PYTHONPATH=. .venv/bin/python -m ai.src.anomaly.transfer_anomaly
```

This writes ignored local artefacts under `ai/artifacts/anomaly/`:

- `transfer_anomaly_model.joblib`
- `transfer_anomaly_metadata.json`
- `transfer_anomaly_results.csv`

The metadata stores data SHA-256, feature/model versions, seed, contamination,
and risk-threshold definitions. The known synthetic 96-hour transfer,
`known-long-transfer-001`, is covered by an automated high-review-risk test.
