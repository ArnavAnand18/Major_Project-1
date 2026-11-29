from benchmark.generator.workloads import (
    SUPPORTED_CONFLICT_PERCENTS,
    VACCINE_OPERATIONS,
    build_workload,
    measured_conflict_percent,
)
from benchmark.runner.scheduler import compare


def test_workloads_are_deterministic_and_match_requested_conflict_levels() -> None:
    for percentage in SUPPORTED_CONFLICT_PERCENTS:
        first = build_workload(100, percentage, seed=7)
        second = build_workload(100, percentage, seed=7)

        assert first == second
        assert measured_conflict_percent(first) == percentage
        assert {row.operation for row in first} == set(VACCINE_OPERATIONS)


def test_zero_conflict_workload_has_no_shared_writable_account() -> None:
    workload = build_workload(100, 0)
    seen: set[str] = set()
    for row in workload:
        assert seen.isdisjoint(row.writable_accounts)
        seen.update(row.writable_accounts)


def test_conflicting_rows_share_only_the_intended_hot_batch() -> None:
    workload = build_workload(200, 90)
    hot_rows = [row for row in workload if row.is_conflicting]

    assert len(hot_rows) == 180
    assert {row.batch_label for row in hot_rows} == {"batch:hot"}
    assert len({row.fee_payer_label for row in workload}) == len(workload)


def test_declared_writable_accounts_match_anchor_instruction_mutability() -> None:
    """Vial opening reads, but does not mutate, centre inventory in Anchor."""
    opening = next(row for row in build_workload(100, 0) if row.operation == "record_vial_opening")

    assert not any(account.startswith("centre-inventory:") for account in opening.writable_accounts)


def test_model_confirms_parallelism_falls_as_vaccine_batch_conflicts_increase() -> None:
    _serial_zero, parallel_zero, speedup_zero = compare(build_workload(100, 0))
    _serial_hot, parallel_hot, speedup_hot = compare(build_workload(100, 90))

    assert parallel_zero.waves == 1
    assert speedup_zero == 100
    assert parallel_hot.waves == 90
    assert speedup_hot < speedup_zero
