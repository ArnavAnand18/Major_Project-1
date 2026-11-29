import csv
import subprocess
from collections import defaultdict
from pathlib import Path

import pytest

from benchmark.generator.workloads import build_workload
from benchmark.runner.run_comparison import _write_csv


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "benchmark" / "custom_scheduler" / "vaccine_scheduler.cpp"


@pytest.fixture(scope="module")
def scheduler_binary(tmp_path_factory: pytest.TempPathFactory) -> Path:
    binary = tmp_path_factory.mktemp("scheduler") / "vaccine_scheduler"
    subprocess.run(
        ["g++", "-std=c++20", "-O2", "-Wall", "-Wextra", "-Werror", str(SOURCE), "-o", str(binary)],
        check=True, capture_output=True, text=True,
    )
    return binary


def plan(
    temporary: Path, binary: Path, jobs: list[dict], workers: int, policy: str = "adaptive"
) -> list[dict[str, str]]:
    manifest = temporary / "workload.tsv"
    schedule = temporary / f"{policy}.tsv"
    _write_csv(manifest, jobs, delimiter="\t")
    subprocess.run(
        [str(binary), str(manifest), str(schedule), "--threads", str(workers), "--policy", policy],
        check=True, capture_output=True, text=True,
    )
    with schedule.open(newline="", encoding="utf-8") as source:
        return list(csv.DictReader(source, delimiter="\t"))


def test_custom_scheduler_preserves_every_job_and_never_overlaps_writable_accounts(
    tmp_path: Path, scheduler_binary: Path,
) -> None:
    workload = build_workload(100, 90, seed=12)
    rows = plan(tmp_path, scheduler_binary, [row.to_row() for row in workload], 8)
    by_id = {row.transaction_id: row for row in workload}
    assert {row["transaction_id"] for row in rows} == set(by_id)
    assert len(rows) == len(workload)
    waves: dict[str, list[dict[str, str]]] = defaultdict(list)
    for row in rows:
        waves[row["wave"]].append(row)
    assert len(waves) == 90
    for wave in waves.values():
        assert len(wave) <= 8
        held_accounts: set[str] = set()
        for row in wave:
            writable_accounts = set(by_id[row["transaction_id"]].writable_accounts)
            assert held_accounts.isdisjoint(writable_accounts)
            held_accounts.update(writable_accounts)


@pytest.mark.parametrize("policy", ["adaptive", "legacy", "fifo"])
def test_reads_may_share_but_must_wait_for_a_writer(
    tmp_path: Path, scheduler_binary: Path, policy: str,
) -> None:
    rows = plan(tmp_path, scheduler_binary, [
        {"transaction_id": "reader-1", "writable_accounts": "payer-1", "readonly_accounts": "batch"},
        {"transaction_id": "reader-2", "writable_accounts": "payer-2", "readonly_accounts": "batch"},
        {"transaction_id": "writer", "writable_accounts": "batch", "readonly_accounts": "batch"},
    ], 2, policy)
    wave = {row["transaction_id"]: row["wave"] for row in rows}
    assert wave["reader-1"] == wave["reader-2"] != wave["writer"]


def test_adaptive_recovers_two_waves_on_interleaved_conflicts(
    tmp_path: Path, scheduler_binary: Path,
) -> None:
    # Crown graph with the non-conflicting pairs presented one after another.
    # Greedy FIFO and legacy each fill a separate wave with each pair.
    jobs = []
    for index in range(4):
        for side in ("left", "right"):
            edges = [f"edge-{index}-{other}" if side == "left" else f"edge-{other}-{index}"
                     for other in range(4) if other != index]
            jobs.append({"transaction_id": f"tx-{index}-{side}", "writable_accounts": "|".join(edges)})
    for policy, expected_waves in (("fifo", 4), ("legacy", 4), ("adaptive", 2)):
        rows = plan(tmp_path, scheduler_binary, jobs, 4, policy)
        assert len({row["wave"] for row in rows}) == expected_waves
        assert rows == plan(tmp_path, scheduler_binary, jobs, 4, policy)
        if policy == "adaptive":
            assert {row["scheduler"] for row in rows} == {"adaptive:dsatur"}


def test_duplicate_jobs_are_rejected(tmp_path: Path, scheduler_binary: Path) -> None:
    row = {"transaction_id": "duplicate", "writable_accounts": "batch"}
    with pytest.raises(subprocess.CalledProcessError) as caught:
        plan(tmp_path, scheduler_binary, [row, row], 2)
    assert "Duplicate transaction ID" in caught.value.stderr
