import csv
import io
from datetime import date, timedelta
from math import ceil, floor

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator
from sqlalchemy import func, select

from .auth import ADMIN, FACILITY, INVENTORY, allow, scope
from .db import Batch, DAY, Facility, GOOD, Medicine, Proposal, Route, Supplier, Transaction, acquire_write_lock, record
from .planning import can_route, donor_surplus, refresh
from .policy import policy as read_policy
from .projection import Snapshot


class Adjustment(BaseModel):
    batch_id: int = Field(gt=0)
    delta: int = Field(ge=-1000000, le=1000000)
    reason: str = Field(min_length=3, max_length=200)


class BatchRow(BaseModel):
    model_config = ConfigDict(extra="forbid")
    facility_id: int = Field(gt=0)
    medicine_id: int = Field(gt=0)
    supplier_id: int = Field(gt=0)
    batch_number: str = Field(min_length=1, max_length=100)
    quantity: int = Field(ge=0, le=1000000)
    reserved_quantity: int = Field(ge=0, default=0)
    manufacturing_date: date
    expiry_date: date
    unit_cost: float = Field(gt=0, le=1000000)
    quality_status: str = Field(default=GOOD, pattern="^(released|quarantined|recalled|expired)$")

    @model_validator(mode="after")
    def validate_accounting(self):
        if self.quantity < self.reserved_quantity or self.manufacturing_date > DAY() or self.expiry_date <= self.manufacturing_date:
            raise ValueError("Check reservation quantity and manufacturing and expiry dates")
        return self


def require(db, entity, key):
    row = db.get(entity, key)
    if row is None:
        raise HTTPException(404, f"{entity.__name__} {key} does not exist")
    return row


def inventory_log(db, batch, operation, quantity, reference=None):
    db.flush()
    db.add(Transaction(facility_id=batch.facility_id, batch_id=batch.id, medicine_id=batch.medicine_id,
                       transaction_type=operation, quantity=quantity, reference_id=reference))


def stock_count(db, facility_id):
    return db.scalar(select(func.coalesce(func.sum(Batch.quantity), 0)).where(Batch.facility_id == facility_id))


def adjust(db, user, payload):
    allow(user, ADMIN, FACILITY, INVENTORY)
    acquire_write_lock(db)
    batch = require(db, Batch, payload.batch_id)
    scope(user, batch.facility_id)
    old = batch.quantity
    new = old + payload.delta
    if not payload.delta or new < batch.reserved_quantity:
        raise HTTPException(409, "Adjustment must preserve nonnegative available inventory and reservations")
    if payload.delta > 0 and stock_count(db, batch.facility_id) + payload.delta > require(db, Facility, batch.facility_id).storage_capacity:
        raise HTTPException(409, "Facility storage capacity would be exceeded")
    batch.quantity = new
    inventory_log(db, batch, "adjustment", payload.delta)
    record(db, user, "adjust", "batch", batch.id, {"quantity": old}, {"quantity": new, "reason": payload.reason})
    refresh(db)
    return batch


def import_csv(db, user, content):
    allow(user, ADMIN, FACILITY, INVENTORY)
    reader = csv.DictReader(io.StringIO(content.lstrip("\ufeff")))
    input_rows = []
    index = 1
    try:
        for index, data in enumerate(reader, start=2):
            if index > 1001:
                raise HTTPException(422, "CSV imports support up to 1,000 rows")
            input_rows.append(BatchRow.model_validate({k: v for k, v in data.items() if v not in ("", None)}))
    except (ValidationError, csv.Error) as error:
        raise HTTPException(422, f"Invalid CSV row {index}. Check the column names and field values.") from error
    if not input_rows:
        raise HTTPException(422, "CSV contains no inventory records")
    acquire_write_lock(db)
    for row in input_rows:
        facility = require(db, Facility, row.facility_id)
        scope(user, facility.id)
        medicine = require(db, Medicine, row.medicine_id)
        require(db, Supplier, row.supplier_id)
        if medicine.storage_requirements == "cold" and not facility.cold_chain_supported:
            raise HTTPException(409, f"{facility.name} does not support cold storage")
        existing = db.scalar(select(Batch).filter_by(facility_id=row.facility_id, medicine_id=row.medicine_id,
                                                    batch_number=row.batch_number))
        if existing:
            raise HTTPException(409, f"Batch {row.batch_number} already exists")
        if stock_count(db, facility.id) + row.quantity > facility.storage_capacity:
            raise HTTPException(409, f"{facility.name} has insufficient storage")
        batch = Batch(**row.model_dump(), storage_requirements=medicine.storage_requirements)
        db.add(batch)
        inventory_log(db, batch, "csv_import", batch.quantity)
        record(db, user, "import", "batch", batch.id, after={"batch_number": batch.batch_number, "quantity": batch.quantity})
    refresh(db)
    return len(input_rows)


def proposal_scope(user, proposal):
    if user.facility_id not in (None, proposal.source_facility_id, proposal.destination_facility_id):
        raise HTTPException(403, "This proposal is outside your assigned scope")


def revalidate(db, proposal, stage):
    snapshot = Snapshot(db)
    policy = read_policy(db)
    batch = require(db, Batch, proposal.batch_id)
    route = require(db, Route, proposal.route_id)
    donor = batch.facility_id, batch.medicine_id
    destination = proposal.destination_facility_id, proposal.medicine_id
    if (donor != (proposal.source_facility_id, proposal.medicine_id) or route.destination_facility_id != destination[0]
            or not can_route(snapshot, batch, route, policy)):
        raise HTTPException(409, "The batch, route, storage, or shelf-life checks no longer pass")
    committed = sum(p.quantity for p in snapshot.approved if p.route_id == route.id and p.id != proposal.id)
    if committed + proposal.quantity > route.capacity:
        raise HTTPException(409, "The route no longer has enough capacity")
    cap = snapshot.facilities[destination[0]].storage_capacity
    incoming = sum(lot.quantity for key in snapshot.keys() if key[0] == destination[0] for _, lot in snapshot.deliveries(key))
    if stage == "approval":
        incoming += proposal.quantity
    if stock_count(db, destination[0]) + incoming > cap:
        raise HTTPException(409, "Recipient storage capacity would be exceeded")
    arrival = max(1, ceil(route.estimated_duration / 24))
    last = min(60, (batch.expiry_date - snapshot.today).days - 1)
    trend = snapshot.project(destination)[0]
    if stage == "dispatch":
        prior = snapshot.approved_deliveries[destination]
        snapshot.approved_deliveries[destination] = [(day, lot) for day, lot in prior if lot.id != -10_000_000 - proposal.id]
        trend = snapshot.project(destination)[0]
    if floor(sum(r["shortage"] for r in trend[arrival - 1:last])) < proposal.quantity:
        raise HTTPException(409, "Recipient demand cannot absorb the transfer before expiry")
    if stage == "dispatch":
        if batch.reserved_quantity < proposal.quantity or batch.quantity < proposal.quantity:
            raise HTTPException(409, "Approved stock reservation is no longer available")
        without_transfer = snapshot.project(donor, policy.protection_days)[0]
        if any(day["shortage"] for day in without_transfer) or without_transfer[-1]["inventory"] < 0:
            raise HTTPException(409, "Donor stock protection would no longer hold")
        remaining = sum(lot.quantity for lot in snapshot.lots(donor)
                        if lot.expiry > snapshot.today + timedelta(days=policy.protection_days))
        _, _, protect = donor_surplus(snapshot, donor, policy)
        if remaining < protect:
            raise HTTPException(409, "Donor safety stock would be breached")
    else:
        surplus, durable, _ = donor_surplus(snapshot, donor, policy)
        available = snapshot.available(batch)
        limit = durable if batch.expiry_date > snapshot.today + timedelta(days=policy.protection_days) else surplus
        if proposal.quantity > min(available, limit):
            raise HTTPException(409, "Donor availability or safety stock would be breached")
    return batch


def transition(db, user, proposal_id, action):
    allow(user, ADMIN, FACILITY)
    proposal = require(db, Proposal, proposal_id)
    proposal_scope(user, proposal)
    if user.role == FACILITY and user.facility_id != proposal.source_facility_id:
        raise HTTPException(403, "Only the source facility manager or network administrator can change transfers")
    expected, target = {
        "submit": (("draft",), "pending_approval"), "approve": (("pending_approval",), "approved"),
        "reject": (("pending_approval",), "rejected"), "cancel": (("draft", "pending_approval", "approved"), "cancelled"),
        "dispatch": (("approved",), "dispatched"), "receive": (("dispatched",), "received"),
        "complete": (("received",), "completed"),
    }[action]
    if proposal.status == target or action in ("dispatch", "receive") and proposal.status == "completed":
        return proposal
    if proposal.status not in expected:
        raise HTTPException(409, f"Cannot {action} a {proposal.status} proposal")
    old = proposal.status
    if action == "approve":
        batch = revalidate(db, proposal, "approval")
        batch.reserved_quantity += proposal.quantity
        proposal.approved_by = user.id
        inventory_log(db, batch, "transfer_reservation", 0, proposal.id)
    elif action == "dispatch":
        batch = revalidate(db, proposal, "dispatch")
        batch.quantity -= proposal.quantity
        batch.reserved_quantity -= proposal.quantity
        inventory_log(db, batch, "simulated_dispatch", -proposal.quantity, proposal.id)
    elif action == "receive":
        source = require(db, Batch, proposal.batch_id)
        if stock_count(db, proposal.destination_facility_id) + proposal.quantity > require(db, Facility, proposal.destination_facility_id).storage_capacity:
            raise HTTPException(409, "Recipient storage capacity would be exceeded")
        destination = Batch(facility_id=proposal.destination_facility_id, medicine_id=source.medicine_id,
                            supplier_id=source.supplier_id, batch_number=f"TRANSFER-{proposal.id}-{source.id}",
                            quantity=proposal.quantity, reserved_quantity=0, manufacturing_date=source.manufacturing_date,
                            expiry_date=source.expiry_date, unit_cost=source.unit_cost, storage_requirements=source.storage_requirements,
                            quality_status=GOOD if source.expiry_date > DAY() and source.quality_status == GOOD else "quarantined")
        db.add(destination)
        inventory_log(db, destination, "simulated_receipt", proposal.quantity, proposal.id)
    elif action == "cancel" and old == "approved":
        batch = require(db, Batch, proposal.batch_id)
        batch.reserved_quantity -= proposal.quantity
        inventory_log(db, batch, "transfer_release", 0, proposal.id)
    proposal.status = target
    record(db, user, action, "proposal", proposal.id, {"status": old}, {"status": target, "quantity": proposal.quantity})
    db.flush()
    return proposal


def apply_transfer_action(db, user, proposal_id, action):
    acquire_write_lock(db)
    proposal = require(db, Proposal, proposal_id)
    proposal_scope(user, proposal)
    prior_status = proposal.status

    if action == "simulate-completion":
        remaining_steps = {
            "approved": ("dispatch", "receive", "complete"),
            "dispatched": ("receive", "complete"),
            "received": ("complete",),
            "completed": (),
        }
        if prior_status not in remaining_steps:
            raise HTTPException(409, "Approve the transfer before simulated completion")
        for step in remaining_steps[prior_status]:
            proposal = transition(db, user, proposal_id, step)
    else:
        proposal = transition(db, user, proposal_id, action)

    changed = proposal.status != prior_status
    if changed:
        refresh(db, reoptimize=proposal.status == "completed")
    return proposal, changed
