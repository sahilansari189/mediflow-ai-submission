from collections import defaultdict
from dataclasses import dataclass
from datetime import timedelta
from math import ceil

from sqlalchemy import and_, select

from .db import Accuracy, Batch, CONFIRMED, DAY, Facility, Forecast, GOOD, Medicine, Order, Proposal, Route, Supplier

RISK = ("Healthy", "Low", "Medium", "High", "Critical")
ACTIVE = ("approved", "dispatched", "received")
PENDING = ("draft", "pending_approval")


@dataclass(frozen=True)
class Lot:
    id: int
    quantity: float
    expiry: object


def project(today, lots, demand, deliveries=(), final_day=None):
    available = {lot.id: [float(lot.quantity), lot.expiry] for lot in lots if lot.quantity > 0}
    dates = defaultdict(list)
    for day, lot in deliveries:
        dates[max(today + timedelta(days=1), day)].append(lot)
    used, wasted, trend = defaultdict(float), defaultdict(float), []
    end = final_day or today + timedelta(days=len(demand))
    for offset in range(1, (end - today).days + 1):
        date = today + timedelta(days=offset)
        expected = demand[offset - 1] if offset <= len(demand) else 0.
        for lot in dates[date]:
            available[lot.id] = [lot.quantity, lot.expiry]
        expired = 0.
        for key, (quantity, expiry) in list(available.items()):
            if expiry <= date:
                wasted[key] += quantity
                expired += quantity
                del available[key]
        rest = expected
        for key in sorted(available, key=lambda k: (available[k][1], k)):
            if rest <= 1e-8:
                break
            quantity = min(rest, available[key][0])
            available[key][0] -= quantity
            rest -= quantity
            used[key] += quantity
        trend.append({"date": date.isoformat(), "inventory": round(sum(v[0] for v in available.values()), 3),
                      "demand": round(expected, 3), "shortage": round(max(0, rest), 3), "expired": round(expired, 3)})
    return trend, used, wasted


def safety_stock(demand, medicine, policy):
    return ceil(sum(demand[:policy.safety_days]) * (1 + (medicine.criticality - 1) * .08))


def severity(days, lead, criticality, demand, policy):
    if days is None or demand <= 0:
        return "Healthy"
    modifier = (criticality >= 4) + (lead >= 10) + (demand >= 5)
    boundaries = (policy.critical_days + modifier, max(policy.high_days, lead) + modifier,
                  max(policy.medium_days, lead + 4) + modifier)
    return next((risk for risk, boundary in zip(("Critical", "High", "Medium"), boundaries) if days <= boundary), "Low")


class Snapshot:
    def __init__(self, db, today=None):
        self.today = today or DAY()
        self.facilities = {f.id: f for f in db.scalars(select(Facility))}
        self.medicines = {m.id: m for m in db.scalars(select(Medicine))}
        self.suppliers = {s.id: s for s in db.scalars(select(Supplier))}
        self.routes = list(db.scalars(select(Route).where(Route.status == "active")))
        self.batches = defaultdict(list)
        self.batch_ids = {}
        self.demand = defaultdict(lambda: [0.] * 60)
        self.order_deliveries = defaultdict(list)
        self.approved_deliveries = defaultdict(list)
        self.approved = []
        self.lot_adjustments = {}
        self.disabled = set()
        for b in db.scalars(select(Batch)):
            self.batches[b.facility_id, b.medicine_id].append(b)
            self.batch_ids[b.id] = b
        query = select(Forecast.facility_id, Forecast.medicine_id, Forecast.forecast_date, Forecast.predicted_demand).join(
            Accuracy, and_(Forecast.facility_id == Accuracy.facility_id, Forecast.medicine_id == Accuracy.medicine_id,
                           Forecast.model_name == Accuracy.model_name)).where(Accuracy.selected.is_(True))
        for f, m, day, predicted in db.execute(query):
            offset = (day - self.today).days - 1
            if 0 <= offset < 60:
                self.demand[f, m][offset] = predicted
        for order in db.scalars(select(Order).where(Order.status.in_(CONFIRMED))):
            if order.expected_delivery_date >= self.today:
                lot = Lot(-order.id, order.quantity, order.expected_delivery_date + timedelta(days=365))
                self.order_deliveries[order.facility_id, order.medicine_id].append((order.expected_delivery_date, lot))
        for p in db.scalars(select(Proposal).where(Proposal.status.in_(("approved", "dispatched")))):
            batch = self.batch_ids.get(p.batch_id)
            if batch and self.eligible(batch):
                arrival = self.today + timedelta(days=max(1, ceil(p.estimated_delivery_time / 24)))
                self.approved_deliveries[p.destination_facility_id, p.medicine_id].append(
                    (arrival, Lot(-10_000_000 - p.id, p.quantity, batch.expiry_date)))
                self.approved.append(p)

    def eligible(self, batch):
        facility = self.facilities[batch.facility_id]
        return (batch.quality_status == GOOD and batch.expiry_date > self.today
                and facility.status == "active" and facility.id not in self.disabled
                and (batch.storage_requirements != "cold" or facility.cold_chain_supported))

    def available(self, batch):
        if not self.eligible(batch):
            return 0
        return self.lot_adjustments.get(batch.id, batch.quantity - batch.reserved_quantity)

    def lots(self, key):
        return [Lot(b.id, self.available(b), b.expiry_date) for b in self.batches[key] if self.available(b) > 0]

    def deliveries(self, key):
        return self.order_deliveries[key] + self.approved_deliveries[key]

    def keys(self):
        return sorted(set(self.batches) | set(self.demand) | set(self.order_deliveries) | set(self.approved_deliveries))

    def lead(self, key):
        medicine = self.medicines[key[1]]
        return min((s.average_lead_time for s in self.suppliers.values() if s.status == "active"
                    and (medicine.storage_requirements != "cold" or s.cold_chain_supported)), default=30)

    def project(self, key, length=60, additional=()):
        return project(self.today, self.lots(key), self.demand[key][:length], self.deliveries(key) + list(additional))
