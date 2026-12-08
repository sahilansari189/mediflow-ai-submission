from datetime import date, timedelta
from types import SimpleNamespace

from app.forecasting import compare, metrics
from app.policy import Policy
from app.projection import Lot, project, safety_stock, severity
from app.planning import can_route, donor_surplus, optimize

TODAY = date(2026, 5, 8)


def test_fefo_expiry_and_incoming_inventory():
    lots = [Lot(1, 3, TODAY + timedelta(days=2)), Lot(2, 5, TODAY + timedelta(days=9))]
    arrival = [(TODAY + timedelta(days=3), Lot(3, 7, TODAY + timedelta(days=14)))]
    timeline, used, waste = project(TODAY, lots, [2, 3, 4, 8], arrival)
    assert used == {1: 2, 2: 5, 3: 7}
    assert waste == {1: 1}
    assert [p["inventory"] for p in timeline] == [6, 2, 5, 0]
    assert timeline[-1]["shortage"] == 3


def test_zero_and_missing_history():
    assert project(TODAY, [], [0., 1.])[0][-1]["shortage"] == 1
    future = [TODAY + timedelta(days=1)]
    name, all_models, _ = compare([], [], future)
    assert name == "fallback"
    assert all_models[name][0] == [0.]
    assert all_models[name][1] is None
    assert metrics([0, 0], [0, 1])["wape"] is None


def test_models_compare_chronological_folds_and_are_evaluated():
    days = [TODAY + timedelta(days=i - 119) for i in range(120)]
    values = [1 if d.weekday() >= 5 else 5 + i % 2 for i, d in enumerate(days)]
    best, candidates, model = compare(values, days, [TODAY + timedelta(days=i + 1) for i in range(60)])
    assert set(candidates) == {"moving_average", "exponential_smoothing", "xgboost"}
    assert candidates[best][2]["mae"] == min(values[2]["mae"] for values in candidates.values())
    for points, margin, score in candidates.values():
        assert len(points) == 60 and min(points) >= 0
        assert margin >= 0 and score["validation_days"] == 28
    assert model is not None


def test_risk_policy_and_surplus_protect_long_lived_stock():
    settings = Policy()
    med = SimpleNamespace(criticality=5)
    assert safety_stock([2.] * 60, med, settings) == 11
    assert severity(4, 12, 5, 6, settings) == "Critical"
    assert severity(None, 5, 1, 0, settings) == "Healthy"
    mock = SimpleNamespace(demand={(1, 1): [2.] * 60}, medicines={1: med}, today=TODAY,
                           lots=lambda _: [Lot(1, 42, TODAY + timedelta(days=2)), Lot(2, 25, TODAY + timedelta(days=90))])
    assert donor_surplus(mock, (1, 1), settings) == (0, 0, 39)


def test_mixed_recipient_optimization_respects_quantities_and_eligibility(api):
    from collections import defaultdict
    from app.db import Session
    from app.policy import policy
    from app.projection import Snapshot
    with Session() as db:
        snapshot = Snapshot(db)
        rules = policy(db)
        proposals, _ = optimize(snapshot, rules)
        assert proposals
        used = defaultdict(int)
        route_used = defaultdict(int)
        for p in proposals:
            batch = snapshot.batch_ids[p["batch_id"]]
            used[batch.id] += p["quantity"]
            route_used[p["route_id"]] += p["quantity"]
            assert p["medicine_id"] == batch.medicine_id
            assert snapshot.eligible(batch)
            assert used[batch.id] <= snapshot.available(batch)
            assert p["evidence"]["shortage_reduction"] > 0
        assert all(route_used[route.id] <= route.capacity for route in snapshot.routes)
        for route in snapshot.routes:
            db.expunge(route)
            route.status = "inactive"
        assert not optimize(snapshot, rules)[0]


def test_cold_chain_incompatible_route_and_shelf_life():
    snapshot = SimpleNamespace(today=TODAY, disabled=set(), eligible=lambda batch: batch.quality_status == "released",
                               facilities={2: SimpleNamespace(cold_chain_supported=True, status="active", id=2)})
    batch = SimpleNamespace(facility_id=1, expiry_date=TODAY + timedelta(days=20), storage_requirements="cold",
                            quality_status="released")
    route = SimpleNamespace(source_facility_id=1, destination_facility_id=2, status="active", estimated_duration=4,
                            cold_chain_supported=False)
    assert not can_route(snapshot, batch, route, Policy())
    route.cold_chain_supported = True
    assert can_route(snapshot, batch, route, Policy())
    batch.expiry_date = TODAY + timedelta(days=6)
    assert not can_route(snapshot, batch, route, Policy())
