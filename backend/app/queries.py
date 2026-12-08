import csv
import io
import re
from collections import Counter, defaultdict
from datetime import timedelta

from sqlalchemy import and_, case, func, or_, select

from .db import Accuracy, Batch, Consumption, DAY, Expiry, Facility, Forecast, Medicine, Procurement, Proposal, Route, Stockout, Supplier, serialize
from .projection import PENDING, RISK


def filtered(query, entity, facility_id=None, medicine_id=None):
    if facility_id:
        query = query.where(entity.facility_id == facility_id)
    if medicine_id:
        query = query.where(entity.medicine_id == medicine_id)
    return query


def page(db, query, limit, offset, parse=serialize):
    count = db.scalar(select(func.count()).select_from(query.order_by(None).subquery()))
    return {"items": [parse(row) for row in db.scalars(query.limit(limit).offset(offset))],
            "total": count, "limit": limit, "offset": offset}


def batches_query(facility_id=None, medicine_id=None, text=None, category=None, expiry_days=None, status=None):
    query = filtered(select(Batch).join(Medicine), Batch, facility_id, medicine_id)
    if text:
        query = query.where(or_(Medicine.name.ilike(f"%{text}%"), Batch.batch_number.ilike(f"%{text}%")))
    if category:
        query = query.where(Medicine.category == category)
    if expiry_days is not None:
        query = query.where(Batch.expiry_date <= DAY() + timedelta(days=expiry_days), Batch.expiry_date > DAY())
    if status == "expired":
        query = query.where(Batch.expiry_date <= DAY())
    elif status == "out_of_stock":
        query = query.where(Batch.quantity == Batch.reserved_quantity)
    elif status:
        query = query.where(Batch.quality_status == status)
    return query.order_by(Batch.facility_id, Batch.medicine_id, Batch.expiry_date, Batch.id)


def expiry_query(facility_id=None, medicine_id=None, days=90):
    return filtered(select(Expiry).join(Batch), Batch, facility_id, medicine_id).where(
        Batch.expiry_date <= DAY() + timedelta(days=days)).order_by(Expiry.estimated_loss.desc(), Expiry.id)


def proposal_query(facility_id=None, medicine_id=None):
    query = select(Proposal)
    if facility_id:
        query = query.where(or_(Proposal.source_facility_id == facility_id, Proposal.destination_facility_id == facility_id))
    if medicine_id:
        query = query.where(Proposal.medicine_id == medicine_id)
    return query.order_by(Proposal.id.desc())


def stockout_query(facility_id=None, medicine_id=None):
    return filtered(select(Stockout), Stockout, facility_id, medicine_id).order_by(
        case((Stockout.days_remaining.is_(None), 1), else_=0), Stockout.days_remaining, Stockout.estimated_shortage.desc())


def proc_query(facility_id=None, medicine_id=None):
    return filtered(select(Procurement), Procurement, facility_id, medicine_id).order_by(Procurement.id)


def selected_forecasts():
    return select(Forecast).join(Accuracy, and_(Forecast.facility_id == Accuracy.facility_id,
                  Forecast.medicine_id == Accuracy.medicine_id, Forecast.model_name == Accuracy.model_name)).where(
                      Accuracy.selected.is_(True))


def inventory_payload(db, rows):
    facilities = {r.id: r.name for r in db.scalars(select(Facility))}
    medicines = {r.id: r for r in db.scalars(select(Medicine))}
    suppliers = {r.id: r.name for r in db.scalars(select(Supplier))}
    for row in rows:
        medicine = medicines[row["medicine_id"]]
        row["facility"] = facilities[row["facility_id"]]
        row["medicine"] = medicine.name
        row["category"] = medicine.category
        row["supplier"] = suppliers[row["supplier_id"]]
        row["dosage_form"] = medicine.dosage_form
        row["strength"] = medicine.strength
        row["unit"] = medicine.unit
        row["usable_quantity"] = (row["quantity"] - row["reserved_quantity"]
                                  if row["quality_status"] == "released" and row["expiry_date"] > DAY() else 0)
    return rows


def dashboard(db, facility_id=None):
    today = DAY()
    facilities = db.scalars(select(Facility).where(Facility.id == facility_id) if facility_id else select(Facility)).all()
    rows = db.scalars(stockout_query(facility_id)).all()
    counts = Counter(r.risk_level for r in rows)
    severity = defaultdict(lambda: "Healthy")
    flags = defaultdict(int)
    surplus = defaultdict(int)
    timeline = defaultdict(float)
    for row in rows:
        f = row.facility_id
        if RISK.index(row.risk_level) > RISK.index(severity[f]):
            severity[f] = row.risk_level
        flags[f] += row.risk_level in ("Critical", "High")
        surplus[f] += row.evidence["surplus"]
        for point in row.evidence["projected_inventory"][:14]:
            timeline[point["date"]] += point["inventory"]
    expiry = db.scalars(expiry_query(facility_id)).all()
    expiry_weeks = [0.] * 13
    for row in expiry:
        days = row.evidence["shelf_life_days"]
        if 0 <= days <= 90:
            expiry_weeks[min(days // 7, 12)] += row.predicted_unused_quantity
    proposals = db.scalars(proposal_query(facility_id).where(Proposal.status.in_(PENDING))).all()
    budget = db.scalars(proc_query(facility_id)).all()
    demand = filtered(select(Forecast.forecast_date, func.sum(Forecast.predicted_demand)).join(Accuracy, and_(
        Forecast.facility_id == Accuracy.facility_id, Forecast.medicine_id == Accuracy.medicine_id,
        Forecast.model_name == Accuracy.model_name)).where(Accuracy.selected.is_(True),
        Forecast.forecast_date <= today + timedelta(days=14)), Forecast, facility_id).group_by(
            Forecast.forecast_date).order_by(Forecast.forecast_date)
    consumed = filtered(select(Consumption.consumption_date, func.sum(Consumption.quantity_consumed)).where(
        Consumption.consumption_date >= today - timedelta(days=14)), Consumption, facility_id).group_by(
            Consumption.consumption_date).order_by(Consumption.consumption_date)
    catalog_count = (db.scalar(select(func.count(func.distinct(Batch.medicine_id))).where(Batch.facility_id == facility_id))
                     if facility_id else db.scalar(select(func.count(Medicine.id))))
    severity_cost = {"Healthy": 0, "Low": 8, "Medium": 25, "High": 55, "Critical": 95}
    health = round(100 - sum(severity_cost[r.risk_level] for r in rows) / len(rows)) if rows else None
    return {
        "date": today, "synthetic": True,
        "kpis": {"facilities": len(facilities), "skus": catalog_count, "facilities_at_risk": len([f for f in flags if flags[f]]),
                 "predicted_stockouts": sum(r.days_remaining is not None and r.days_remaining <= 30 for r in rows),
                 "expiry_units": round(sum(r.predicted_unused_quantity for r in expiry)),
                 "surplus_units": sum(surplus.values()), "pending_proposals": len(proposals),
                 "avoidable_wastage": round(sum(p.evidence["wastage_value"] for p in proposals), 2),
                 "procurement": round(sum(p.estimated_cost for p in budget), 2)},
        "health": health, "health_formula": "100 minus mean SKU risk penalty. Healthy 0, Low 8, Medium 25, High 55, Critical 95.",
        "distribution": [{"name": r, "value": counts[r]} for r in reversed(RISK)],
        "facilities": [dict(**serialize(f), risk_level=severity[f.id], at_risk=flags[f.id], surplus=surplus[f.id]) for f in facilities],
        "demand": [{"date": day, "historical": value} for day, value in db.execute(consumed)]
                  + [{"date": day, "forecast": round(value, 1)} for day, value in db.execute(demand)],
        "inventory": [{"date": day, "inventory": round(qty)} for day, qty in sorted(timeline.items())],
        "expiry_timeline": [{"name": f"Week {i + 1}", "value": round(qty)} for i, qty in enumerate(expiry_weeks)],
        "priority": [{**serialize(row), "evidence": {k: v for k, v in row.evidence.items() if k != "projected_inventory"}}
                     for row in sorted(rows, key=lambda r: (-RISK.index(r.risk_level), r.days_remaining or 999))
                     if row.risk_level in ("Critical", "High")][:8],
        "recommendations": [serialize(row) for row in sorted(proposals, key=lambda p: -p.evidence["priority"])[:5]],
    }


def csv_text(rows):
    if not rows:
        return ""
    for row in rows:
        evidence = row.pop("evidence", None)
        if evidence:
            row.update({key: value for key, value in evidence.items() if not isinstance(value, (list, dict))})
    columns = list(dict.fromkeys(key for row in rows for key in row))
    output = io.StringIO()
    writer = csv.DictWriter(output, columns)
    writer.writeheader()
    for row in rows:
        # Neutralize spreadsheet formulas in free text originating from user records.
        writer.writerow({key: "'" + value if isinstance(value, str) and re.match(r"^[=+\-@\t\r\n]", value) else value
                         for key, value in row.items()})
    return output.getvalue()


def supply_topology(db, facility_ids):
    node_ids = {f"facility:{key}" for key in facility_ids}
    edges = []

    def connect(start, relation, end):
        node_ids.update((start, end))
        edges.append({"source": start, "relationship": relation, "target": end})

    stocks, suppliers = set(), set()
    for batch in db.scalars(select(Batch).where(Batch.facility_id.in_(facility_ids)).order_by(Batch.id)):
        facility, lot, medicine, supplier = (f"facility:{batch.facility_id}", f"batch:{batch.id}",
                                             f"medicine:{batch.medicine_id}", f"supplier:{batch.supplier_id}")
        connect(facility, "HOLDS", lot)
        connect(lot, "BELONGS_TO", medicine)
        stocks.add((facility, medicine))
        suppliers.add((supplier, medicine))
    for facility, medicine in sorted(stocks):
        connect(facility, "STOCKS", medicine)
    for supplier, medicine in sorted(suppliers):
        connect(supplier, "SUPPLIES", medicine)
    for f, m in db.execute(select(Stockout.facility_id, Stockout.medicine_id).where(
            Stockout.facility_id.in_(facility_ids), Stockout.risk_level.in_(("Critical", "High", "Medium")))):
        connect(f"facility:{f}", "NEEDS", f"medicine:{m}")
    for route in db.scalars(select(Route).where(Route.source_facility_id.in_(facility_ids), Route.destination_facility_id.in_(facility_ids))):
        source, destination = f"facility:{route.source_facility_id}", f"facility:{route.destination_facility_id}"
        connect(source, "CONNECTED_TO", destination)
        if route.status == "active":
            connect(source, "CAN_TRANSFER_TO", destination)
    return {"nodes": sorted(node_ids), "edges": edges}
