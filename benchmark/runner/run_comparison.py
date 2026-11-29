"""Create validated deterministic vaccine-operation benchmark manifests."""

from __future__ import annotations

import argparse
import csv
from dataclasses import asdict
from pathlib import Path

from benchmark.generator.workloads import (
    DEFAULT_SEED,
    SUPPORTED_CONFLICT_PERCENTS,
    SUPPORTED_WORKLOAD_SIZES,
    build_workload,
    measured_conflict_percent,
)
from benchmark.runner.scheduler import compare


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate validated vaccine-operation benchmark manifests.")
    parser.add_argument(
        "--sizes",
        type=int,
        nargs="+",
        default=SUPPORTED_WORKLOAD_SIZES,
        help="Transaction counts to generate (default: 100 200 400 800).",
    )
    parser.add_argument("--output", type=Path, default=Path("benchmark/results"))
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    args = parser.parse_args()

    args.output.mkdir(parents=True, exist_ok=True)
    result_rows: list[dict[str, object]] = []
    for size in args.sizes:
        for conflict_percent in SUPPORTED_CONFLICT_PERCENTS:
            workload = build_workload(size, conflict_percent, seed=args.seed)
            serial, parallel, speedup = compare(workload)
            _write_csv(
                args.output / f"workload_{size}_{conflict_percent}.tsv",
                [row.to_row() for row in workload],
                delimiter="\t",
            )
            for result in (serial, parallel):
                result_rows.append(
                    {
                        **asdict(result),
                        "target_conflict_percent": conflict_percent,
                        "measured_conflict_percent": measured_conflict_percent(workload),
                        "seed": args.seed,
                        "modelled_speedup": speedup,
                    }
                )
    _write_csv(args.output / "comparison.csv", result_rows)


def _write_csv(path: Path, rows: list[dict[str, object]], *, delimiter: str = ",") -> None:
    with path.open("w", newline="", encoding="utf-8") as output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]), delimiter=delimiter)
        writer.writeheader()
        writer.writerows(rows)


if __name__ == "__main__":
    main()
