"""Tests for deterministic simulated fixture generation."""

from datetime import datetime

from data.generators.generate_simulated_data import (
    CENTRE_COUNT,
    HISTORY_MONTHS,
    SIMULATION_SEED,
    build_fixture_bundle,
)


def test_fixture_generation_is_deterministic() -> None:
    first = build_fixture_bundle(SIMULATION_SEED)
    second = build_fixture_bundle(SIMULATION_SEED)

    assert first.tables == second.tables
    assert first.manifest == second.manifest


def test_fixture_contains_required_centres_and_history() -> None:
    bundle = build_fixture_bundle()
    centres = [row for row in bundle.tables["actors"] if row["role"] == "vaccination_centre"]

    assert len(centres) == CENTRE_COUNT
    assert len(bundle.tables["demand_history"]) == CENTRE_COUNT * HISTORY_MONTHS


def test_fixture_contains_known_long_transfer_and_near_expiry_surplus() -> None:
    bundle = build_fixture_bundle()
    long_transfer = next(
        row for row in bundle.tables["custody_transfers"] if row["chain_event_id"] == "known-long-transfer-001"
    )
    duration_hours = (
        datetime.fromisoformat(str(long_transfer["confirmed_at"]).replace("Z", "+00:00"))
        - datetime.fromisoformat(str(long_transfer["requested_at"]).replace("Z", "+00:00"))
    ).total_seconds() / 3600
    near_expiry_batch = next(
        row for row in bundle.tables["batches"] if row["batch_id"] == "PENTA-NEAR-EXPIRY-001"
    )
    near_expiry_inventory = next(
        row for row in bundle.tables["inventory"] if row["batch_id"] == near_expiry_batch["id"]
    )

    assert duration_hours == 96
    assert near_expiry_batch["expiry_date"] == "2026-11-15"
    assert near_expiry_inventory["usable_quantity"] == 850
