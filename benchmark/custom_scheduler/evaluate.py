"""Compare C++ planning policies on reproducible offline workloads."""
from __future__ import annotations

import argparse
import csv
from hashlib import sha256
import math
from pathlib import Path
import random
from statistics import median
import subprocess
import tempfile

from benchmark.generator.workloads import (
    SUPPORTED_CONFLICT_PERCENTS,
    SUPPORTED_WORKLOAD_SIZES,
    build_workload,
)


POLICIES = ("fifo", "legacy", "adaptive")
WORKERS = (2, 4, 8, 16, 32)
MANIFEST_FIELDS = ("transaction_id", "writable_accounts", "readonly_accounts")


def single_hot(size: int, percent: int, seed: int) -> list[dict[str, str]]:
    return [
        {
            "transaction_id": job.transaction_id,
            "writable_accounts": "|".join(job.writable_accounts),
            "readonly_accounts": "",
        }
        for job in build_workload(size, percent, seed=seed)
    ]


def mixed_accounts(size: int, percent: int, seed: int) -> list[dict[str, str]]:
    """Model independent jobs plus a pool of overlapping inventory accesses."""
    rng = random.Random(seed + size * 1009 + percent)
    pooled = set(rng.sample(range(size), size * percent // 100))
    inventory_count = max(8, size // 5)
    rows = []
    for index in range(size):
        writes = [f"payer-{index}"]
        reads = ["program-config"]
        if index in pooled:
            accounts = rng.sample(range(inventory_count), 3)
            writes.extend(f"inventory-{account}" for account in accounts[:1 + (index % 3 == 0)])
            reads.append(f"inventory-{accounts[-1]}")
        else:
            writes.append(f"unique-{index}")
        rows.append(
            {
                "transaction_id": f"tx-{index:04d}",
                "writable_accounts": "|".join(writes),
                "readonly_accounts": "|".join(reads),
            }
        )
    return rows


def inspect(manifest: list[dict[str, str]], schedule: Path, workers: int) -> dict[str, float | int | str]:
    by_id = {row["transaction_id"]: row for row in manifest}
    scheduled: dict[str, int] = {}
    held_writes: set[str] = set()
    held_reads: set[str] = set()
    wave = position = 0
    with schedule.open(newline="") as source:
        for row in csv.DictReader(source, delimiter="\t"):
            transaction_id = row["transaction_id"]
            job = by_id[transaction_id]
            if transaction_id in scheduled:
                raise ValueError("Scheduler repeated a transaction")
            actual_wave = int(row["wave"])
            if actual_wave == wave + 1:
                wave += 1
                position = 0
                held_writes.clear()
                held_reads.clear()
            position += 1
            if actual_wave != wave or position > workers or position != int(row["position"]):
                raise ValueError("Invalid wave number, position, or worker count")
            writes = set(job["writable_accounts"].split("|"))
            reads = set(filter(None, job["readonly_accounts"].split("|"))) - writes
            if (writes & (held_writes | held_reads)) or (reads & held_writes):
                raise ValueError("Scheduler placed a read/write conflict in one wave")
            held_writes.update(writes)
            held_reads.update(reads)
            scheduled[transaction_id] = wave
    if scheduled.keys() != by_id.keys():
        raise ValueError("Scheduler omitted a transaction")
    waits = sorted(value - 1 for value in scheduled.values())
    oldest = manifest[:len(manifest) // 4]
    return {
        "waves": wave,
        "worker_utilization_pct": round(len(manifest) * 100 / (wave * workers), 3),
        "mean_wait_waves": round(sum(waits) / len(waits), 3),
        "p95_wait_waves": waits[math.ceil(0.95 * len(waits)) - 1],
        "first_quarter_mean_wait_waves": round(
            sum(scheduled[row["transaction_id"]] - 1 for row in oldest) / len(oldest), 3
        ),
    }


def evaluate(binary: Path, output: Path, trials: int) -> None:
    results = []
    with tempfile.TemporaryDirectory(prefix="vaccine-planner-") as scratch:
        manifest_path = Path(scratch) / "workload.tsv"
        schedule_path = Path(scratch) / "schedule.tsv"
        for family in (single_hot, mixed_accounts):
            for size in SUPPORTED_WORKLOAD_SIZES:
                for percent in SUPPORTED_CONFLICT_PERCENTS:
                    for seed in (20261124, 20261127):
                        manifest = family(size, percent, seed)
                        with manifest_path.open("w", newline="") as target:
                            writer = csv.DictWriter(target, fieldnames=MANIFEST_FIELDS, delimiter="\t")
                            writer.writeheader()
                            writer.writerows(manifest)
                        manifest_hash = sha256(manifest_path.read_bytes()).hexdigest()
                        for workers in WORKERS:
                            metrics = {policy: [] for policy in POLICIES}
                            for trial in range(trials):
                                first = trial % len(POLICIES)
                                # Rotate the policy order to reduce systematic timing bias.
                                for policy in POLICIES[first:] + POLICIES[:first]:
                                    run = subprocess.run(
                                        [
                                            str(binary), str(manifest_path), str(schedule_path),
                                            "--threads", str(workers), "--policy", policy,
                                        ],
                                        check=True, capture_output=True, text=True,
                                    )
                                    stats = dict(item.split("=") for item in run.stdout.splitlines()[-1].split())
                                    record = inspect(manifest, schedule_path, workers)
                                    if int(stats["waves"]) != record["waves"] or int(stats["lower_bound"]) > record["waves"]:
                                        raise ValueError("Planner statistics do not match the schedule")
                                    record["schedule_sha256"] = sha256(schedule_path.read_bytes()).hexdigest()
                                    metrics[policy].append((record, stats))
                            for policy, runs in metrics.items():
                                record, stats = runs[0]
                                if any(run[0] != record or run[1]["strategy"] != stats["strategy"] for run in runs):
                                    raise ValueError("Policy produced inconsistent schedules across trials")
                                timings = [float(run[1]["planner_us"]) for run in runs]
                                results.append(
                                    {
                                        "workload": family.__name__, "size": size, "grouped_percent": percent,
                                        "seed": seed, "workers": workers, "policy": policy,
                                        "manifest_sha256": manifest_hash,
                                        "selected_strategy": stats["strategy"], "lower_bound": int(stats["lower_bound"]),
                                        **record, "trials": trials,
                                        "median_planner_us": round(median(timings), 3),
                                        "planner_trials_us": "|".join(map(str, timings)),
                                    }
                                )

    with output.open("w", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=list(results[0]))
        writer.writeheader()
        writer.writerows(results)
    print(f"Saved {len(results)} policy results to {output}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--trials", type=int, default=3)
    args = parser.parse_args()
    if args.trials < 1:
        parser.error("--trials must be at least 1")
    evaluate(args.binary.resolve(strict=True), args.output, args.trials)


if __name__ == "__main__":
    main()
