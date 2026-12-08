from collections import defaultdict
from datetime import timedelta
from math import ceil, floor
from time import perf_counter

from ortools.sat.python import cp_model
from sqlalchemy import delete, select, update

from .db import Alert, Expiry, Procurement, Proposal
from .policy import policy as read_policy
from .projection import Lot, PENDING, RISK, Snapshot, safety_stock, severity

MIN_TRANSFER_UNITS = 1


def donor_surplus(snapshot, key, policy):
    demand = snapshot.demand[key]
    horizon = policy.protection_days
    protected = ceil(sum(demand[:horizon])) + safety_stock(demand, snapshot.medicines[key[1]], policy)
    lots = snapshot.lots(key)
    durable = sum(lot.quantity for lot in lots if lot.expiry > snapshot.today + timedelta(days=horizon))
    # Long-lived stock protects the entire horizon without relying on future deliveries.
    transferable = max(0, floor(durable - protected))
    if durable >= protected:
        transferable += sum(lot.quantity for lot in lots if lot.expiry <= snapshot.today + timedelta(days=horizon))
    return int(transferable), max(0, floor(durable - protected)), protected


def risk_rows(snapshot, policy):
    for key in snapshot.keys():
        facility_id, medicine_id = key
        facility, medicine = snapshot.facilities[facility_id], snapshot.medicines[medicine_id]
        if facility.status != "active" or facility_id in snapshot.disabled:
            continue
        demand = snapshot.demand[key]
        trend, used, waste = snapshot.project(key, 60)
        first = next((i + 1 for i, row in enumerate(trend) if row["shortage"] > 0.0001), None)
        lead = snapshot.lead(key)
        risk = severity(first, lead, medicine.criticality, sum(demand[:14]) / 14, policy)
        usable = sum(lot.quantity for lot in snapshot.lots(key))
        surplus, _, protected = donor_surplus(snapshot, key, policy)
        batches = []
        expiry_used, longer_waste = used, waste
        if any(60 < (batch.expiry_date - snapshot.today).days <= 90 for batch in snapshot.batches[key]):
            from .projection import project
            _, expiry_used, longer_waste = project(snapshot.today, snapshot.lots(key), demand + demand[-30:], snapshot.deliveries(key))
        for batch in snapshot.batches[key]:
            days = (batch.expiry_date - snapshot.today).days
            if days > 90 or not batch.quantity:
                continue
            quantity = batch.quantity if days <= 0 else longer_waste.get(batch.id, 0.)
            eligible = bool(days > policy.shelf_days and snapshot.available(batch) and surplus)
            action = ("Review authorized disposal" if days <= 0 else "Review quality status" if not snapshot.eligible(batch)
                      else "Evaluate redistribution and prioritize FEFO" if eligible and quantity > 0
                      else "Check supplier return eligibility" if quantity > 0 else "Prioritize FEFO consumption")
            batches.append({"batch_id": batch.id, "predicted_unused_quantity": round(quantity, 3),
                            "estimated_loss": round(quantity * batch.unit_cost, 2),
                            "risk_level": "Critical" if days <= 7 else "High" if days <= 30 else "Medium",
                            "evidence": {"facility": facility.name, "facility_id": facility_id, "medicine": medicine.name,
                                         "medicine_id": medicine_id, "batch": batch.batch_number, "shelf_life_days": days,
                                         "expiry_date": batch.expiry_date.isoformat(), "expected_consumption": round(expiry_used.get(batch.id, 0), 3),
                                         "recoverable": min(floor(quantity), surplus, snapshot.available(batch)) if eligible else 0,
                                         "eligible": eligible, "action": action}})
        yield key, {"facility_id": facility_id, "medicine_id": medicine_id,
                    "predicted_stockout_date": snapshot.today + timedelta(days=first) if first else None,
                    "days_remaining": first, "estimated_shortage": round(sum(r["shortage"] for r in trend[:30]), 3),
                    "risk_level": risk, "stockout_probability": None,
                    "evidence": {"facility": facility.name, "medicine": medicine.name, "usable": usable, "lead_time": lead,
                                 "projected_inventory": trend, "safety_stock": safety_stock(demand, medicine, policy),
                                 "protected_stock": protected, "surplus": surplus, "daily_demand": round(sum(demand[:14]) / 14, 2),
                                 "intervention": "Evaluate transfer and supplier replenishment" if first else "Monitor planned inventory",
                                 "uncertainty": "Demand intervals are empirical validation bands. Stockout probability is unavailable."}}, batches


def transfer_factors(snapshot, key, trend, batch, route, cap, policy):
    first = next((i + 1 for i, row in enumerate(trend) if row["shortage"]), 60)
    med = snapshot.medicines[key[1]]
    risk = severity(first, snapshot.lead(key), med.criticality, sum(snapshot.demand[key][:14]) / 14, policy)
    age = (batch.expiry_date - snapshot.today).days
    factors = {"severity": RISK.index(risk) / 4, "criticality": med.criticality / 5,
               "proximity": max(0, 1 - first / 30), "expiry": max(0, 1 - age / 90),
               "transport": max(0, 1 - route.distance_km / 180)}
    score = sum(factors[name] * w for name, w in policy.weights.items()) / sum(policy.weights.values())
    return factors, round(score, 4)


def can_route(snapshot, batch, route, policy):
    destination = snapshot.facilities[route.destination_facility_id]
    if not snapshot.eligible(batch) or destination.status != "active" or destination.id in snapshot.disabled:
        return False
    if route.status != "active" or batch.facility_id != route.source_facility_id:
        return False
    if batch.storage_requirements == "cold" and not (route.cold_chain_supported and destination.cold_chain_supported):
        return False
    arrival = max(1, ceil(route.estimated_duration / 24))
    return batch.expiry_date >= snapshot.today + timedelta(days=arrival + policy.shelf_days)


def optimize(snapshot, policy, shortfall_horizon=30):
    start = perf_counter()
    keys = snapshot.keys()
    trends = {key: snapshot.project(key, 60) for key in keys}
    recipient_shortage = {key: sum(row["shortage"] for row in value[0][:shortfall_horizon]) for key, value in trends.items()}
    limits = {key: donor_surplus(snapshot, key, policy) for key in keys}
    facilities_used = defaultdict(int)
    for key in keys:
        facilities_used[key[0]] += sum(b.quantity for b in snapshot.batches[key])
        facilities_used[key[0]] += sum(lot.quantity for _, lot in snapshot.deliveries(key))
    booked = defaultdict(int)
    for pending in snapshot.approved:
        booked[pending.route_id] += pending.quantity
    constrained = defaultdict(list)
    model = cp_model.CpModel()
    candidates, objectives = [], []
    threshold = snapshot.today + timedelta(days=policy.protection_days)
    batches_by_source = defaultdict(list)
    for key, batches in snapshot.batches.items():
        if limits[key][0] > 0:
            batches_by_source[key[0]].extend(batches)
    for route in snapshot.routes:
        remaining_route = route.capacity - booked[route.id]
        destination = route.destination_facility_id
        free_space = snapshot.facilities[destination].storage_capacity - facilities_used[destination]
        if remaining_route <= 0 or free_space <= 0:
            continue
        arrival = max(1, ceil(route.estimated_duration / 24))
        for batch in batches_by_source[route.source_facility_id]:
            available = snapshot.available(batch)
            other = destination, batch.medicine_id
            if not available or recipient_shortage.get(other, 0) < 1 or not can_route(snapshot, batch, route, policy):
                continue
            donor = batch.facility_id, batch.medicine_id
            expiry_days = min(shortfall_horizon, (batch.expiry_date - snapshot.today).days - 1)
            recipient_trend, _, _ = trends[other]
            consumption_capacity = sum(row["shortage"] for row in recipient_trend[arrival - 1:expiry_days])
            quantity = min(available, limits[donor][0], floor(consumption_capacity), floor(recipient_shortage[other]),
                           remaining_route, free_space)
            if batch.expiry_date > threshold:
                quantity = min(quantity, limits[donor][1])
            if quantity < MIN_TRANSFER_UNITS:
                continue
            factors, priority = transfer_factors(snapshot, other, recipient_trend, batch, route, quantity, policy)
            cost = round(route.transportation_cost / max(1, route.capacity), 4)
            score = max(1, round(150 + 600 * priority - cost * 4 - route.estimated_duration))
            variable = model.new_int_var(0, quantity, f"b{batch.id}_r{route.id}")
            objectives.append(score * variable)
            group_limits = [(("batch", batch.id), available), (("donor", donor), limits[donor][0]),
                            (("recipient", other), floor(recipient_shortage[other])), (("route", route.id), remaining_route),
                            (("facility", destination), int(free_space))]
            if batch.expiry_date > threshold:
                group_limits.append((("durable", donor), limits[donor][1]))
            for group, limit in group_limits:
                constrained[group, limit].append(variable)
            candidates.append((variable, batch, route, arrival, expiry_days, cost, priority, factors))
    if not candidates:
        return [], round((perf_counter() - start) * 1000, 1)

    # Aggregate shelf-life budgets across overlapping batches going to the same SKU at a recipient.
    by_recipient = defaultdict(list)
    for variable, batch, route, arrival, expiry, *_ in candidates:
        by_recipient[route.destination_facility_id, batch.medicine_id].append((variable, arrival, expiry))
    for key, windows in by_recipient.items():
        recipient_trend = trends[key][0]
        for expiry in {window[2] for window in windows}:
            upper = floor(sum(row["shortage"] for row in recipient_trend[:expiry]))
            model.add(sum(v for v, _, end in windows if end <= expiry) <= upper)
        for arrival in {window[1] for window in windows}:
            for expiry in {window[2] for window in windows}:
                if arrival <= expiry:
                    slots = floor(sum(row["shortage"] for row in recipient_trend[arrival - 1:expiry]))
                    model.add(sum(v for v, begin, end in windows if begin >= arrival and end <= expiry) <= slots)
    for (_, limit), variables in constrained.items():
        model.add(sum(variables) <= limit)
    model.maximize(sum(objectives))
    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = 4
    solver.parameters.num_search_workers = 1
    result = solver.solve(model)
    if result not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return [], round((perf_counter() - start) * 1000, 1)

    proposals = []
    consumed_waste = defaultdict(int)
    for variable, batch, route, arrival, _, cost, priority, factors in candidates:
        quantity = solver.value(variable)
        if not quantity:
            continue
        source = batch.facility_id, batch.medicine_id
        recipient = route.destination_facility_id, batch.medicine_id
        before = sum(lot.quantity for lot in snapshot.lots(source))
        recipient_before = sum(lot.quantity for lot in snapshot.lots(recipient))
        wastage = max(0, min(quantity, floor(trends[source][2].get(batch.id, 0)) - consumed_waste[batch.id]))
        consumed_waste[batch.id] += wastage
        after, _, _ = snapshot.project(recipient, shortfall_horizon, [(snapshot.today + timedelta(days=arrival),
                                                                     Lot(-30_000_000 - batch.id, quantity, batch.expiry_date))])
        reduction = round(sum(a["shortage"] - b["shortage"] for a, b in zip(trends[recipient][0], after)), 3)
        evidence = {
            "source": snapshot.facilities[source[0]].name, "destination": snapshot.facilities[recipient[0]].name,
            "medicine": snapshot.medicines[batch.medicine_id].name, "batch": batch.batch_number,
            "distance_km": route.distance_km, "arrival_date": (snapshot.today + timedelta(days=arrival)).isoformat(),
            "expiry_date": batch.expiry_date.isoformat(), "donor_before": before, "donor_after": before - quantity,
            "donor_protected": limits[source][2], "recipient_before": recipient_before,
            "recipient_after": recipient_before + quantity, "shortage_reduction": reduction,
            "wastage_prevented": wastage, "wastage_value": round(wastage * batch.unit_cost, 2),
            "priority": priority, "priority_factors": factors, "solver_status": solver.status_name(result),
            "before_timeline": trends[recipient][0][:shortfall_horizon], "after_timeline": after,
            "constraints": {"batch_eligible": True, "donor_protected": True, "route_capacity": True,
                            "storage_compatible": True, "shelf_life": True, "recipient_capacity": True,
                            "exact_sku": True, "allocation_unique": True},
        }
        why = (f"{evidence['source']} can offer {quantity} units of {evidence['medicine']} from batch "
               f"{batch.batch_number}. The transfer is projected to cover {reduction:g} units of unmet demand "
               f"at {evidence['destination']}; {wastage} donor units had projected expiry exposure.")
        proposals.append(dict(source_facility_id=source[0], destination_facility_id=recipient[0],
                              medicine_id=batch.medicine_id, batch_id=batch.id, route_id=route.id, quantity=quantity,
                              estimated_cost=round(cost * quantity, 2), estimated_delivery_time=route.estimated_duration,
                              status="pending_approval", explanation=why, evidence=evidence))
    return sorted(proposals, key=lambda p: (-p["evidence"]["priority"], p["batch_id"])), round((perf_counter() - start) * 1000, 1)


def procurement_plan(snapshot, policy, proposals):
    pending = defaultdict(list)
    for row in proposals:
        med = snapshot.medicines[row["medicine_id"]]
        if row["estimated_cost"] <= row["quantity"] * med.unit_cost:
            batch = snapshot.batch_ids[row["batch_id"]]
            arrival = snapshot.today + timedelta(days=max(1, ceil(row["estimated_delivery_time"] / 24)))
            pending[row["destination_facility_id"], row["medicine_id"]].append((arrival, Lot(-20_000_000 - batch.id, row["quantity"], batch.expiry_date)))
    candidates = []
    for key in snapshot.keys():
        facility = snapshot.facilities[key[0]]
        if facility.status != "active" or facility.id in snapshot.disabled:
            continue
        medicine = snapshot.medicines[key[1]]
        if medicine.storage_requirements == "cold" and not facility.cold_chain_supported:
            continue
        suppliers = [s for s in snapshot.suppliers.values() if s.status == "active"
                     and (medicine.storage_requirements != "cold" or s.cold_chain_supported)]
        if not suppliers:
            continue
        supplier = min(suppliers, key=lambda s: (s.average_lead_time / s.reliability_score, s.transportation_cost))
        lead = supplier.average_lead_time
        target_days = min(60, lead + 21)
        demand = snapshot.demand[key]
        if not sum(demand[:target_days]):
            continue
        baseline, _, _ = snapshot.project(key, target_days)
        with_transfer, _, _ = snapshot.project(key, target_days, pending[key])
        safety = safety_stock(demand, medicine, policy)
        reorder = ceil(sum(demand[:lead])) + safety
        usable = sum(lot.quantity for lot in snapshot.lots(key))
        first = next((i + 1 for i, day in enumerate(with_transfer) if day["shortage"]), None)
        if with_transfer[lead - 1]["inventory"] >= safety and not first and usable >= reorder:
            continue
        unmet = sum(row["shortage"] for row in with_transfer[lead - 1:])
        qty = max(0, ceil(unmet + safety - with_transfer[-1]["inventory"]))
        if not qty:
            continue
        candidates.append((RISK.index(severity(first, lead, medicine.criticality, sum(demand[:7]) / 7, policy)),
                           medicine.criticality, first or 60, qty, key, supplier, reorder, baseline, with_transfer))
    remaining = policy.budget
    recommendations = []
    for rank, _, _, qty, key, supplier, reorder, baseline, with_transfer in sorted(
            candidates, key=lambda c: (-c[0], -c[1], c[2], c[4])):
        medicine = snapshot.medicines[key[1]]
        max_qty = max(0, floor((remaining - supplier.transportation_cost) / medicine.unit_cost))
        required = max(qty, supplier.minimum_order_quantity)
        quantity = min(max_qty, required) if max_qty >= supplier.minimum_order_quantity else 0
        cost = round(quantity * medicine.unit_cost + supplier.transportation_cost, 2) if quantity else 0
        remaining -= cost
        uncovered = round(sum(row["shortage"] for row in with_transfer), 2)
        recommendations.append(dict(
            facility_id=key[0], medicine_id=key[1], supplier_id=supplier.id, recommended_quantity=quantity,
            estimated_cost=cost, recommended_order_date=snapshot.today,
            expected_delivery_date=snapshot.today + timedelta(days=supplier.average_lead_time), urgency=RISK[rank],
            explanation=f"Reorder point is {reorder} units. Projected unmet demand after feasible transfers is {uncovered:g} units.",
            status="recommended" if quantity >= required else "budget_limited",
            evidence={"facility": snapshot.facilities[key[0]].name, "medicine": medicine.name, "supplier": supplier.name,
                      "reorder_point": reorder, "required_quantity": required, "unmet_without_procurement": uncovered,
                      "redistribution_units": sum(lot.quantity for _, lot in pending[key]),
                      "shortage_before_redistribution": round(sum(r["shortage"] for r in baseline), 2)}))
    return recommendations


def refresh(db, reoptimize=True, submit=True):
    from .db import Stockout, serialize
    policy = read_policy(db)
    snapshot = Snapshot(db)
    for entity in (Stockout, Expiry, Alert, Procurement):
        db.execute(delete(entity))
    for key, stockout, expiries in risk_rows(snapshot, policy):
        db.add(Stockout(**stockout))
        db.add_all(Expiry(**row) for row in expiries)
        if stockout["risk_level"] in ("Critical", "High"):
            db.add(Alert(facility_id=key[0], medicine_id=key[1], alert_type="stockout",
                         severity=stockout["risk_level"], status="open",
                         message=f"{stockout['evidence']['medicine']} shortage projected in {stockout['days_remaining']} days"))
    if reoptimize:
        db.execute(update(Proposal).where(Proposal.status.in_(PENDING)).values(status="cancelled"))
        plans, elapsed = optimize(snapshot, policy)
        if not submit:
            for plan in plans:
                plan["status"] = "draft"
        db.add_all(Proposal(**plan) for plan in plans)
    else:
        plans = [serialize(row) for row in db.scalars(select(Proposal).where(Proposal.status.in_(PENDING)))]
        elapsed = 0
    db.add_all(Procurement(**row) for row in procurement_plan(snapshot, policy, [p for p in plans if p["status"] != "draft"]))
    return {"proposals": len(plans), "elapsed_ms": elapsed}
