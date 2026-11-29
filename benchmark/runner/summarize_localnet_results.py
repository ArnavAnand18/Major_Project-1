"""Summarize only complete, provenance-compatible localnet benchmark trials.

This script intentionally rejects legacy schema-v1 JSON results.  That stops
old exploratory runs from being mixed into the final experiment report.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
from statistics import median
from typing import Any

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Summarize compatible localnet benchmark JSON results.")
    parser.add_argument("--input", type=Path, default=PROJECT_ROOT / "benchmark/results-v2/localnet")
    parser.add_argument("--output", type=Path, default=PROJECT_ROOT / "benchmark/results-v2/localnet/summary-v2.csv")
    parser.add_argument("--comparison-output", type=Path, default=PROJECT_ROOT / "benchmark/results-v2/localnet/comparison-v2.csv")
    args = parser.parse_args()

    groups: dict[tuple[str, str, int, str], list[dict[str, Any]]] = defaultdict(list)
    skipped: list[str] = []
    for path in sorted(args.input.glob("*.json")):
        # Final-protocol labels begin with ``f``: ``f...`` for the 180-run
        # matrix and ``fw...`` for the focused worker sweep.  ``b...`` files
        # are earlier valid pilot measurements and must not create a fourth
        # trial for a final-protocol condition.
        if not path.stem.startswith("f"):
            skipped.append(path.name)
            continue
        result = json.loads(path.read_text(encoding="utf-8"))
        if result.get("schemaVersion") != 2 or result.get("status") != "success":
            skipped.append(path.name)
            continue
        if result.get("confirmedCount") != result.get("transactionCount") or result.get("failedCount") != 0:
            skipped.append(path.name)
            continue
        manifest = result.get("manifest", {})
        if not manifest.get("sha256"):
            skipped.append(path.name)
            continue
        config = {
            "cluster": result.get("cluster"),
            "rpcEndpoint": result.get("rpcEndpoint"),
            "genesisHash": result.get("genesisHash"),
            "validatorVersion": result.get("validatorVersion"),
            "programId": result.get("programId"),
            "machine": result.get("machine"),
            "manifest": {key: manifest.get(key) for key in ("sha256", "seed", "transactionCount", "conflictPercent", "operations")},
        }
        schedule_hash = (result.get("schedule") or {}).get("sha256", "")
        groups[(canonical(config), result["mode"], int(result["workers"]), schedule_hash)].append({**result, "file": path.name})

    summary_rows: list[dict[str, Any]] = []
    comparison_groups: dict[str, dict[tuple[str, int], list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for (config_key, mode, workers, schedule_hash), results in sorted(groups.items()):
        totals = [float(row["endToEndElapsedMs"]) for row in results]
        throughputs = [float(row["throughputTransactionsPerSecond"]) for row in results]
        latencies = [float(row["medianPerTransactionConfirmationMs"]) for row in results]
        config = json.loads(config_key)
        row = {
            "manifest_sha256": config["manifest"]["sha256"],
            "program_id": config["programId"],
            "validator_version": canonical(config["validatorVersion"]),
            "transaction_count": config["manifest"]["transactionCount"],
            "conflict_percent": config["manifest"]["conflictPercent"],
            "mode": mode,
            "workers": workers,
            "schedule_sha256": schedule_hash,
            "trial_count": len(results),
            "median_total_elapsed_ms": median(totals),
            "median_throughput_tps": median(throughputs),
            "median_transaction_confirmation_ms": median(latencies),
            "result_files": "|".join(row["file"] for row in results),
        }
        summary_rows.append(row)
        comparison_groups[config_key][(mode, workers)].append(row)

    write_csv(args.output, summary_rows)
    comparisons: list[dict[str, Any]] = []
    for config_key, modes in comparison_groups.items():
        serial_groups = modes.get(("serial", 1), [])
        normal_groups = modes.get(("normal", 32), [])
        custom_groups = modes.get(("custom", 32), [])
        if len(serial_groups) != 1 or len(normal_groups) != 1 or len(custom_groups) != 1:
            continue
        serial, normal, custom = serial_groups[0], normal_groups[0], custom_groups[0]
        if {serial["trial_count"], normal["trial_count"], custom["trial_count"]} != {3}:
            continue
        comparisons.append({
            "manifest_sha256": serial["manifest_sha256"],
            "transaction_count": serial["transaction_count"],
            "conflict_percent": serial["conflict_percent"],
            "serial_trials": serial["trial_count"],
            "normal_32_trials": normal["trial_count"],
            "custom_32_trials": custom["trial_count"],
            "serial_ms": serial["median_total_elapsed_ms"],
            "normal_32_ms": normal["median_total_elapsed_ms"],
            "custom_32_ms": custom["median_total_elapsed_ms"],
            "normal_speedup_over_serial": serial["median_total_elapsed_ms"] / normal["median_total_elapsed_ms"],
            "custom_32_speedup_over_serial": serial["median_total_elapsed_ms"] / custom["median_total_elapsed_ms"],
            "custom_32_improvement_over_normal_32": normal["median_total_elapsed_ms"] / custom["median_total_elapsed_ms"],
        })
    write_csv(args.comparison_output, comparisons)
    print(json.dumps({"summarized_groups": len(summary_rows), "comparisons": len(comparisons), "skipped_legacy_or_incomplete_files": skipped}, indent=2))


def write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0]) if rows else ["manifest_sha256", "transaction_count", "conflict_percent", "mode", "workers", "trial_count"]
    with path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
