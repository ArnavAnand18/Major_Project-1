import csv
import subprocess
from collections import defaultdict
from pathlib import Path

from benchmark.generator.workloads import build_workload
from benchmark.runner.run_comparison import _write_csv


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "benchmark" / "custom_scheduler" / "vaccine_scheduler.cpp"


def test_custom_scheduler_preserves_every_job_and_never_overlaps_writable_accounts(tmp_path: Path) -> None:
    workload = build_workload(100, 90, seed=12)
    manifest = tmp_path / "workload.tsv"
    schedule = tmp_path / "schedule.tsv"
    binary = tmp_path / "vaccine_scheduler"
    _write_csv(manifest, [row.to_row() for row in workload], delimiter="\t")

    subprocess.run(
        ["g++", "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", str(SOURCE), "-o", str(binary)],
        check=True,
        capture_output=True,
        text=True,
    )
    subprocess.run(
        [str(binary), str(manifest), str(schedule), "--threads", "8"],
        check=True,
        capture_output=True,
        text=True,
    )

    by_id = {row.transaction_id: row for row in workload}
    with schedule.open(newline="", encoding="utf-8") as source:
        rows = list(csv.DictReader(source, delimiter="\t"))

    assert {row["transaction_id"] for row in rows} == set(by_id)
    assert len(rows) == len(workload)
    waves: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        waves[row["wave"]].append(row)
    for wave in waves.values():
        assert len(wave) <= 8
        held_accounts: set[str] = set()
        for row in wave:
            writable_accounts = set(by_id[row["transaction_id"]].writable_accounts)
            assert held_accounts.isdisjoint(writable_accounts)
            held_accounts.update(writable_accounts)
