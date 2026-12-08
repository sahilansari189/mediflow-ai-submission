from collections import defaultdict
from datetime import timedelta
from math import ceil
from time import perf_counter

from pydantic import BaseModel, ConfigDict, Field

from .planning import optimize, procurement_plan
from .projection import Lot, Snapshot

PRESETS = {
    "demand_surge": ("Demand surge", {"demand_increase": 30}),
    "outbreak": ("Outbreak demand scenario", {"demand_increase": 75, "duration": 30}),
    "seasonal": ("Seasonal demand increase", {"demand_increase": 20, "duration": 60}),
    "supplier_delay": ("Supplier delay", {"supplier_delay": 12}),
    "inventory_shortage": ("Inventory shortage", {"inventory_percent": 50}),
    "transport_disruption": ("Transportation disruption", {"capacity_percent": 25, "transport_cost_percent": 180}),
    "budget_reduction": ("Procurement budget reduction", {"budget_percent": 35}),
    "near_expiry": ("Large near-expiry batch", {"near_expiry": True}),
    "multiple_shortages": ("Multiple simultaneous shortages", {"inventory_percent": 60, "demand_increase": 45, "supplier_delay": 8}),
    "facility_unavailable": ("Facility unavailable", {"facility_unavailable": True}),
    "cold_chain_failure": ("Cold-chain failure", {"cold_chain_failure": True}),
    "custom": ("Custom scenario", {}),
}


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: str = Field(default="demand_surge")
    demand_increase: int = Field(30, ge=-50, le=300)
    supplier_delay: int = Field(0, ge=0, le=45)
    transport_cost_percent: int = Field(100, ge=10, le=500)
    capacity_percent: int = Field(100, ge=0, le=200)
    budget_percent: int = Field(100, ge=0, le=200)
    inventory_percent: int = Field(100, ge=0, le=200)
    safety_days: int | None = Field(None, ge=0, le=30)
    duration: int = Field(30, ge=7, le=60)
    facility_id: int | None = Field(None, gt=0)
    facility_unavailable: bool = False
    near_expiry: bool = False
    cold_chain_failure: bool = False


def calculate(snapshot, length, transfers, procurement, elapsed_ms):
    inbound, outbound, by_facility = defaultdict(list), defaultdict(int), defaultdict(lambda: [0.] * length)
    for index, p in enumerate(transfers):
        batch = snapshot.batch_ids[p["batch_id"]]
        outbound[batch.id] += p["quantity"]
        arrival = snapshot.today + timedelta(days=max(1, ceil(p["estimated_delivery_time"] / 24)))
        inbound[p["destination_facility_id"], p["medicine_id"]].append((arrival, Lot(-30_000_000 - index,
                                                                                   p["quantity"], batch.expiry_date)))
    within = []
    for index, recommendation in enumerate(procurement):
        qty = recommendation["recommended_quantity"]
        arrival = recommendation["expected_delivery_date"]
        if qty <= 0 or (arrival - snapshot.today).days > length:
            continue
        within.append(recommendation)
        inbound[recommendation["facility_id"], recommendation["medicine_id"]].append(
            (arrival, Lot(-40_000_000 - index, qty, arrival + timedelta(days=365))))
    timeline = [{"date": (snapshot.today + timedelta(days=i + 1)).isoformat(), "inventory": 0., "shortage": 0., "expiry": 0.}
                for i in range(length)]
    stockouts = stockout_days = 0
    total = shortage = expired = starting_capacity = wastage_value = 0.
    from .projection import project
    for key in snapshot.keys():
        if snapshot.facilities[key[0]].status != "active":
            continue
        lots = snapshot.lots(key)
        starting_capacity += sum(lot.quantity for lot in lots)
        lots = [Lot(lot.id, lot.quantity - outbound[lot.id], lot.expiry) for lot in lots]
        arrivals = [] if key[0] in snapshot.disabled else snapshot.deliveries(key)
        starting_capacity += sum(lot.quantity for day, lot in arrivals if (day - snapshot.today).days <= length)
        demand = snapshot.demand[key][:length]
        trend, _, waste = project(snapshot.today, lots, demand, arrivals + inbound[key])
        wastage_value += sum(quantity * (snapshot.batch_ids[lot_id].unit_cost if lot_id in snapshot.batch_ids
                                        else snapshot.medicines[key[1]].unit_cost) for lot_id, quantity in waste.items())
        total += sum(demand)
        stockouts += any(row["shortage"] > .001 for row in trend)
        for index, row in enumerate(trend):
            stockout_days += row["shortage"] > .001
            shortage += row["shortage"]
            expired += row["expired"]
            by_facility[key[0]][index] += row["inventory"]
            for name, value in (("inventory", row["inventory"]), ("shortage", row["shortage"]), ("expiry", row["expired"])):
                timeline[index][name] += value
    utilization_supply = starting_capacity + sum(p["recommended_quantity"] for p in within)
    returned = {"projected_stockouts": stockouts, "stockout_days": stockout_days,
                "demand_fulfillment": round(100 * max(0, total - shortage) / total, 2) if total else 100,
                "expiry_wastage": round(expired, 2), "expiry_wastage_value": round(wastage_value, 2),
                "procurement_expenditure": round(sum(p["estimated_cost"] for p in within), 2),
                "transportation_expenditure": round(sum(p["estimated_cost"] for p in transfers), 2),
                "emergency_procurement_units": ceil(shortage),
                "inventory_utilization": round(100 * max(0, total - shortage) / utilization_supply, 2) if utilization_supply else 0,
                "timeline": [{k: round(v, 2) if isinstance(v, float) else v for k, v in day.items()} for day in timeline],
                "facility_timelines": [{"id": key, "name": snapshot.facilities[key].name, "inventory": [round(v, 2) for v in values]}
                                       for key, values in by_facility.items()],
                "optimization_ms": elapsed_ms}
    return returned


def run(db, parameters, policy):
    start = perf_counter()
    snapshot = Snapshot(db)
    values = parameters.model_dump()
    targeted = parameters.facility_id
    selected = lambda facility_id: targeted is None or facility_id == targeted
    if parameters.facility_unavailable:
        snapshot.disabled.add(targeted or min(snapshot.facilities, default=0))
    for key in snapshot.keys():
        if not selected(key[0]):
            continue
        snapshot.demand[key] = [v * (1 + parameters.demand_increase / 100) for v in snapshot.demand[key]]
        snapshot.order_deliveries[key] = [(day + timedelta(days=parameters.supplier_delay), lot)
                                          for day, lot in snapshot.order_deliveries[key]]
        for b in snapshot.batches[key]:
            snapshot.lot_adjustments[b.id] = max(0, int(snapshot.available(b) * parameters.inventory_percent / 100))
    if parameters.near_expiry:
        donor = next((b for key in snapshot.keys() if selected(key[0]) for b in snapshot.batches[key]
                      if snapshot.available(b) > 20 and b.expiry_date > snapshot.today + timedelta(days=20)), None)
        if donor:
            db.expunge(donor)
            donor.expiry_date = snapshot.today + timedelta(days=15)
    for route in snapshot.routes:
        db.expunge(route)
        route.capacity = round(route.capacity * parameters.capacity_percent / 100)
        route.transportation_cost *= parameters.transport_cost_percent / 100
        if parameters.cold_chain_failure:
            route.cold_chain_supported = False
    settings = policy.model_copy(update={"budget": policy.budget * values["budget_percent"] / 100,
                                         "safety_days": values["safety_days"] if values["safety_days"] is not None else policy.safety_days,
                                         "protection_days": max(policy.protection_days, parameters.duration)})
    baseline = calculate(snapshot, parameters.duration, [], [], 0)
    plans, elapsed = optimize(snapshot, settings, shortfall_horizon=parameters.duration)
    orders = procurement_plan(snapshot, settings, plans)
    improved = calculate(snapshot, parameters.duration, plans, orders, elapsed)
    procurement_only = procurement_plan(snapshot, settings, [])
    purchasing_without_transfers = sum(p["estimated_cost"] for p in procurement_only
                                       if (p["expected_delivery_date"] - snapshot.today).days <= parameters.duration)
    improved["procurement_savings_vs_purchase_only"] = round(purchasing_without_transfers - improved["procurement_expenditure"], 2)
    improved["simulation_ms"] = round((perf_counter() - start) * 1000, 1)
    improved["transfer_proposals"] = len(plans)
    improved["wastage_value_avoided"] = round(baseline["expiry_wastage_value"] - improved["expiry_wastage_value"], 2)
    return baseline, improved
