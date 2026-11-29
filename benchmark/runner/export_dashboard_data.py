"""Export the verified stock and custom Agave scheduler measurements."""

from __future__ import annotations

import json
import math
from hashlib import sha256
from itertools import product
from pathlib import Path
from statistics import median
from tempfile import NamedTemporaryFile


ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "benchmark/agave-fork/results"
OUTPUTS = (
    ROOT / "frontend/public/benchmark-results.json",
    ROOT / "demo-forecast-integration/frontend/public/benchmark-results.json",
)
SIZES = [100, 200, 400]
CONFLICTS = [10, 25, 50, 90]
WORKERS = [2, 4, 8, 16, 32]
MODES = ("stock", "custom")


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def build_snapshot(results: Path) -> dict:
    results = results.resolve()
    manifest_bytes = (results / "scheduler-benchmark-complete.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    require(manifest["status"] == "complete" and manifest["singleTrialPerMode"] is True,
            "Expected the completed single-trial benchmark.")
    require((manifest["transactionsPerRun"], manifest["conflictPercentages"], manifest["workerCounts"])
            == (SIZES, CONFLICTS, WORKERS), "The benchmark matrix differs from the reviewed design.")

    comparisons = []
    seen = set()
    finalized_submissions = 0
    for entry in manifest["pairs"]:
        condition = (entry["transactions"], entry["conflictPercent"], entry["workers"])
        size, conflict, workers = condition
        require(condition not in seen, f"Duplicate benchmark condition {condition}.")
        seen.add(condition)
        source = (results / entry["source"]).resolve()
        require(source.is_relative_to(results), f"Comparison report is outside the result directory for {condition}.")
        comparison_bytes = source.read_bytes()
        require(sha256(comparison_bytes).hexdigest() == entry["sourceSha256"],
                f"Comparison report checksum changed for {condition}.")
        pair = json.loads(comparison_bytes)
        require(pair["status"] == "verified" and pair["matching"] and all(pair["matching"].values()),
                f"Comparison did not pass verification for {condition}.")
        require(pair["transactionsPerRun"] == size
                and pair.get("conflictPercent", 90) == conflict
                and pair.get("workers", workers) == workers
                and pair["sharedBatchTransactions"] * 100 == size * conflict,
                f"Comparison condition differs for {condition}.")

        modes = {}
        raw_results = {}
        for mode in MODES:
            measured = pair["modes"][mode]
            raw_path = (source.parent / measured["rawReport"]).resolve()
            require(raw_path.parent == source.parent, f"Raw report is outside its comparison directory for {condition}.")
            raw = raw_results[mode] = json.loads(raw_path.read_bytes())
            elapsed = raw["elapsedMs"]
            scheduler_us = measured["scheduler"]["totalScheduleTimeUs"]
            require(raw["mode"] == mode and measured["workers"] == workers
                    and raw.get("workers", workers) == workers
                    and raw["confirmed"] == raw["finalized"] == measured["confirmed"] == measured["finalized"] == size
                    and len(raw["transactions"]) == len({tx["signature"] for tx in raw["transactions"]}) == size,
                    f"Finalized transaction count or execution mode differs for {condition}, {mode}.")
            require(math.isfinite(elapsed) and elapsed > 0 and math.isclose(elapsed, measured["elapsedMs"])
                    and math.isclose(elapsed, entry["modes"][mode]["elapsedMs"]),
                    f"Elapsed time differs for {condition}, {mode}.")
            tps = 1000 * size / elapsed
            require(math.isclose(tps, raw["tps"]) and math.isclose(tps, measured["tps"])
                    and math.isclose(tps, entry["modes"][mode]["tps"]),
                    f"Throughput differs for {condition}, {mode}.")
            require(scheduler_us == entry["modes"][mode]["schedulerTimeUs"]
                    and (scheduler_us is None or (type(scheduler_us) is int and scheduler_us >= 0)),
                    f"Scheduler call time differs for {condition}, {mode}.")
            modes[mode] = {"elapsedMs": elapsed, "tps": tps, "schedulerTimeUs": scheduler_us}
            finalized_submissions += raw["finalized"]

        stock, custom = raw_results["stock"], raw_results["custom"]
        require(stock["wireSetSha256"] and stock["wireSetSha256"] == custom["wireSetSha256"]
                and stock["startState"] == custom["startState"] and stock["finalBatches"] == custom["finalBatches"]
                and stock["artifacts"] == custom["artifacts"]
                and stock.get("maxConcurrentRpcBatches") == custom.get("maxConcurrentRpcBatches")
                and stock["submitBatchSize"] == custom["submitBatchSize"]
                and all({key: value for key, value in a.items() if key != "slot"}
                        == {key: value for key, value in b.items() if key != "slot"}
                        for a, b in zip(stock["transactions"], custom["transactions"])),
                f"Paired input, settings, or final records differ for {condition}.")
        speedup = stock["elapsedMs"] / custom["elapsedMs"]
        require(math.isclose(speedup, entry["customSpeedup"]) and math.isclose(speedup, pair["customSpeedup"]),
                f"Speedup differs for {condition}.")
        comparisons.append({
            "transactions": size,
            "conflictPercent": conflict,
            "workers": workers,
            "sharedBatchTransactions": pair["sharedBatchTransactions"],
            "customSpeedup": speedup,
            "modes": modes,
            "source": entry["source"],
            "sourceSha256": entry["sourceSha256"],
        })

    require(seen == set(product(SIZES, CONFLICTS, WORKERS)), "The benchmark matrix is incomplete or has unexpected conditions.")
    require(len(comparisons) == manifest["verifiedPairs"] and len(comparisons) * 2 == manifest["verifiedModeRuns"]
            and finalized_submissions == manifest["finalizedSubmissionsAcrossVerifiedRuns"],
            "The benchmark totals differ from the audited manifest.")
    speedups = [row["customSpeedup"] for row in comparisons]
    summary = {
        "pairs": len(comparisons),
        "customFaster": sum(value > 1 for value in speedups),
        "stockFaster": sum(value < 1 for value in speedups),
        "medianCustomSpeedup": median(speedups),
    }
    require(summary == manifest["timingsAcross60"], "The overall timing summary differs from the audited manifest.")

    return {
        "schemaVersion": 2,
        "sourceSha256": sha256(manifest_bytes).hexdigest(),
        "transactionsPerRun": SIZES,
        "conflictPercentages": CONFLICTS,
        "workerCounts": WORKERS,
        "verifiedModeRuns": manifest["verifiedModeRuns"],
        "finalizedSubmissions": finalized_submissions,
        "trialsPerScheduler": 1,
        "timings": summary,
        "comparisons": sorted(comparisons, key=lambda row: (row["transactions"], row["conflictPercent"], row["workers"])),
    }


def write_snapshot(payload: dict, output: Path) -> None:
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=output.parent, delete=False) as staging:
        temporary = Path(staging.name)
        try:
            json.dump(payload, staging, indent=2, allow_nan=False)
            staging.write("\n")
            staging.close()
            temporary.chmod(0o644)
            temporary.replace(output)
        finally:
            temporary.unlink(missing_ok=True)
    print(f"Verified {payload['timings']['pairs']} comparisons and wrote {output}")


def main() -> None:
    payload = build_snapshot(RESULTS)
    for output in OUTPUTS:
        write_snapshot(payload, output)


if __name__ == "__main__":
    main()
