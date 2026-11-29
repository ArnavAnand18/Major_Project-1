from datetime import date

import pytest

from ai.src.forecasting import Lot, propose
from ai.src.redistribution_evaluation import apply_transfers, evaluate, score, simple_surplus


def test_early_transfer_can_free_longer_lived_recipient_stock():
    start = date(2026, 11, 1)
    lots = [
        Lot("early", "donor", 10, start, date(2026, 11, 10), False),
        Lot("ordinary", "recipient", 10, start, date(2026, 12, 1), False),
    ]
    forecast = {"donor": 0, "recipient": 30}
    assert propose(lots, forecast, start) == []
    moved = apply_transfers(lots, simple_surplus(lots, forecast, start), start)
    assert sum(lot.quantity for lot in moved) == 20
    # The receiver consumes the expiring doses first and preserves its other lot.
    assert score(lots, forecast, start) == ({"donor": 0, "recipient": 20}, 10)
    assert score(moved, forecast, start) == ({"donor": 0, "recipient": 10}, 0)


def test_apply_rejects_transfers_from_future_deliveries():
    start = date(2026, 11, 1)
    future = Lot("future", "donor", 10, date(2026, 11, 2), date(2026, 12, 1), False)
    transfer = {"source_centre_actor_id": "donor", "destination_centre_actor_id": "recipient",
                "batch_id": "future", "quantity": 1}
    with pytest.raises(ValueError, match="Invalid transfer"):
        apply_transfers([future], [transfer], start)


def test_each_policy_faces_the_same_requests():
    rows = evaluate([], {"a": 20, "b": 40}, date(2026, 11, 1), 3)
    assert len(rows) == 27
    for trial in range(1, 4):
        assert len({row["requested_doses"] for row in rows if row["trial"] == trial}) == 1
    assert all(row["requested_doses"] == row["unmet_doses"] for row in rows)
