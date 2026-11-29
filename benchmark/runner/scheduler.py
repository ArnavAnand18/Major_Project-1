"""Validate writable-account dependencies before a localnet benchmark run.

This is an offline correctness model, not Solana timing and not a Sealevel
replacement. The C++ scheduler and TypeScript localnet sender consume the
same manifest for actual experiment runs.
"""

from __future__ import annotations

from dataclasses import dataclass
from time import perf_counter

from benchmark.generator.workloads import BenchmarkTransaction


@dataclass(frozen=True)
class ScheduleResult:
    mode: str
    transaction_count: int
    waves: int
    runner_wall_time_ms: float
    model_time_units: int
    throughput_transactions_per_unit: float


def run_serial(workload: list[BenchmarkTransaction]) -> ScheduleResult:
    """Model one transaction at a time for manifest validation."""
    started = perf_counter()
    return _result("serial_model", workload, len(workload), perf_counter() - started)


def run_parallel(workload: list[BenchmarkTransaction]) -> ScheduleResult:
    """Model maximal conflict-free waves using all declared writable accounts."""
    started = perf_counter()
    remaining = list(workload)
    waves = 0
    while remaining:
        held_accounts: set[str] = set()
        next_remaining: list[BenchmarkTransaction] = []
        for row in remaining:
            if held_accounts.isdisjoint(row.writable_accounts):
                held_accounts.update(row.writable_accounts)
            else:
                next_remaining.append(row)
        remaining = next_remaining
        waves += 1
    return _result("parallel_model", workload, waves, perf_counter() - started)


def compare(workload: list[BenchmarkTransaction]) -> tuple[ScheduleResult, ScheduleResult, float]:
    """Return manifest-model results; never report them as blockchain timing."""
    serial = run_serial(workload)
    parallel = run_parallel(workload)
    return serial, parallel, serial.model_time_units / parallel.model_time_units


def _result(
    mode: str,
    workload: list[BenchmarkTransaction],
    waves: int,
    elapsed_seconds: float,
) -> ScheduleResult:
    return ScheduleResult(
        mode=mode,
        transaction_count=len(workload),
        waves=waves,
        runner_wall_time_ms=elapsed_seconds * 1_000,
        model_time_units=waves,
        throughput_transactions_per_unit=len(workload) / waves,
    )
