import re
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from threading import Lock
from time import monotonic
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import distinct, func, select

from . import copilot, forecasting, operations, queries, simulation
from .auth import (ADMIN, ANALYST, FACILITY, PROCUREMENT, ROLES, VIEWER, allow, current, passwords, profile,
                   scope, session, token, verify)
from .db import (Accuracy, Alert, Audit, Batch, Consumption, DAY, Facility, Forecast, Medicine, Proposal, Procurement,
                 Session, Setting, Simulation, Stockout, Supplier, Transaction, User, acquire_write_lock, record, serialize)
from .planning import refresh
from .policy import Policy, policy

router = APIRouter()
UserDep = Annotated[User, Depends(current)]
DB = Annotated[Session, Depends(session)]
Limit = Annotated[int, Query(ge=1, le=250)]
Offset = Annotated[int, Query(ge=0)]
Risk = Literal["Critical", "High", "Medium", "Low", "Healthy"]
overview_cache = {}
cache_guard = Lock()
jobs = {}
jobs_guard = Lock()
worker = ThreadPoolExecutor(max_workers=2, thread_name_prefix="mediflow")
DUMMY_HASH = passwords.hash("verification-placeholder-for-unknown-accounts")


def invalidate():
    with cache_guard:
        overview_cache.clear()


def job(user, kind, function, *args):
    with jobs_guard:
        pending = [j for j in jobs.values() if j["status"] in ("running", "queued")]
        if len(pending) >= 8 or kind != "simulation" and any(j["kind"] == kind for j in pending):
            raise HTTPException(409, f"A {kind} job is already running or the queue is full")
        if len(jobs) >= 200:
            old = next((k for k, j in jobs.items() if j["status"] in ("completed", "failed")), None)
            if old:
                del jobs[old]
        identifier = uuid4().hex
        jobs[identifier] = {"id": identifier, "owner": user.id, "kind": kind, "status": "queued"}
    def execute():
        import logging
        with jobs_guard:
            jobs[identifier]["status"] = "running"
        try:
            result = function(*args)
            with jobs_guard:
                jobs[identifier].update(status="completed", result=result)
        except Exception:
            logging.getLogger(__name__).exception("Background job failed: %s", kind)
            with jobs_guard:
                jobs[identifier].update(status="failed", message="The job failed. See server logs for details.")
    worker.submit(execute)
    return {"id": identifier, "status": "queued"}


def run_forecast(facility_id, medicine_id):
    result = forecasting.generate(facility_id, medicine_id)
    invalidate()
    return result


def run_planning(submit=True):
    with Session.begin() as db:
        acquire_write_lock(db)
        data = refresh(db, submit=submit)
    invalidate()
    return data


def run_simulation(owner, params):
    with Session.begin() as db:
        baseline, optimized = simulation.run(db, params, policy(db))
        saved = Simulation(owner_id=owner, scenario_name=simulation.PRESETS[params.scenario][0],
                           scenario_parameters=params.model_dump(), baseline_results=baseline, optimized_results=optimized)
        db.add(saved)
        db.flush()
        return {"result_id": saved.id}


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=5, max_length=240, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=8, max_length=128)


class Registration(Credentials):
    name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=12, max_length=128)


class CsvPayload(BaseModel):
    content: str = Field(min_length=1, max_length=1000000)


class ChatPayload(BaseModel):
    question: str = Field(min_length=2, max_length=1500)
    context: copilot.ChatContext | None = None


class UserUpdate(BaseModel):
    role: Literal["network_admin", "facility_manager", "inventory_manager", "procurement_officer", "supply_chain_analyst", "viewer"]
    facility_id: int | None = Field(None, gt=0)


class FacilityUpdate(BaseModel):
    status: Literal["active", "inactive"]
    cold_chain_supported: bool
    storage_capacity: int = Field(ge=1, le=100000000)


class SupplierUpdate(BaseModel):
    status: Literal["active", "inactive"]
    average_lead_time: int = Field(ge=1, le=60)
    minimum_order_quantity: int = Field(ge=1, le=1000000)
    transportation_cost: float = Field(ge=0, le=1000000)
    reliability_score: float = Field(gt=0, le=1)
    cold_chain_supported: bool


@router.post("/auth/login")
def login(payload: Credentials, db: DB):
    user = db.scalar(select(User).where(User.email == payload.email.strip().lower()))
    if not verify(payload.password, user.password_hash if user else DUMMY_HASH) or not user:
        raise HTTPException(401, "Incorrect email or password")
    return {"access_token": token(user), "token_type": "bearer", "user": profile(user)}


@router.post("/auth/register", status_code=201)
def register(payload: Registration, db: DB, actor: UserDep):
    allow(actor, ADMIN)
    email = payload.email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "Email already registered")
    user = User(name=payload.name.strip(), email=email, password_hash=passwords.hash(payload.password), role=VIEWER)
    db.add(user)
    db.flush()
    record(db, actor, "register", "user", user.id, after=profile(user))
    db.commit()
    return profile(user)


@router.get("/auth/me")
def me(user: UserDep):
    return profile(user)


@router.get("/dashboard/overview")
def overview(db: DB, user: UserDep):
    key = scope(user)
    timestamp = monotonic()
    revision = db.scalar(select(Setting.revision).where(Setting.id == 1))
    with cache_guard:
        cached = overview_cache.get(key)
        if cached and cached[0] >= timestamp and cached[1] == revision:
            return cached[2]
    data = queries.dashboard(db, key)
    with cache_guard:
        overview_cache[key] = (timestamp + 60, revision, data)
    return data


@router.get("/dashboard/network-health")
def health(db: DB, user: UserDep):
    result = overview(db, user)
    return {k: result[k] for k in ("health", "health_formula", "distribution", "facilities")}


@router.get("/dashboard/alerts")
def alerts(db: DB, user: UserDep, facility_id: int | None = None, limit: Limit = 25, offset: Offset = 0):
    return queries.page(db, queries.filtered(select(Alert), Alert, scope(user, facility_id)).order_by(Alert.id), limit, offset)


@router.get("/facilities")
def facilities(db: DB, user: UserDep):
    return {"items": overview(db, user)["facilities"]}


@router.get("/medicines")
def medicines(db: DB, user: UserDep):
    return {"items": [serialize(row) for row in db.scalars(select(Medicine).order_by(Medicine.id))]}


@router.get("/facilities/{facility_id}")
def one_facility(facility_id: int, db: DB, user: UserDep):
    scope(user, facility_id)
    return serialize(operations.require(db, Facility, facility_id))


@router.get("/facilities/{facility_id}/inventory")
def facility_inventory(facility_id: int, db: DB, user: UserDep, limit: Limit = 25, offset: Offset = 0):
    return inventory(db, user, facility_id=facility_id, limit=limit, offset=offset)


@router.get("/facilities/{facility_id}/risk")
def facility_risk(facility_id: int, db: DB, user: UserDep, limit: Limit = 25, offset: Offset = 0):
    return stockouts(db, user, facility_id=facility_id, limit=limit, offset=offset)


@router.get("/network/graph")
def graph(db: DB, user: UserDep, include_topology: bool = False):
    result = overview(db, user)
    identifiers = {f["id"] for f in result["facilities"]}
    route_rows = [serialize(p) for p in db.scalars(queries.proposal_query(scope(user)).where(
        Proposal.status.in_(("pending_approval", "approved", "dispatched"))))]
    data = {"facilities": result["facilities"], "proposals": route_rows, "facility_ids": sorted(identifiers), "synthetic": True}
    if include_topology:
        data["topology"] = queries.supply_topology(db, identifiers)
    return data


@router.get("/inventory")
@router.get("/inventory/batches")
def inventory(db: DB, user: UserDep, facility_id: int | None = None, medicine_id: int | None = None,
              search: Annotated[str | None, Query(max_length=120)] = None, category: str | None = None,
              expiry_days: Annotated[int | None, Query(ge=1, le=365)] = None,
              status: str | None = None, limit: Limit = 25, offset: Offset = 0):
    result = queries.page(db, queries.batches_query(scope(user, facility_id), medicine_id, search, category,
                                                   expiry_days, status), limit, offset)
    result["items"] = queries.inventory_payload(db, result["items"])
    return result


@router.post("/inventory/import", status_code=201)
def import_inventory(payload: CsvPayload, db: DB, user: UserDep):
    count = operations.import_csv(db, user, payload.content)
    db.commit()
    invalidate()
    return {"imported": count}


@router.post("/inventory/adjustments")
def adjust_inventory(payload: operations.Adjustment, db: DB, user: UserDep):
    batch = operations.adjust(db, user, payload)
    db.commit()
    invalidate()
    return serialize(batch)


@router.get("/inventory/transactions")
def transactions(db: DB, user: UserDep, facility_id: int | None = None, batch_id: int | None = None,
                 limit: Limit = 25, offset: Offset = 0):
    query = queries.filtered(select(Transaction), Transaction, scope(user, facility_id))
    if batch_id:
        query = query.where(Transaction.batch_id == batch_id)
    return queries.page(db, query.order_by(Transaction.id.desc()), limit, offset)


@router.post("/forecasts/generate", status_code=202)
def generate_forecast(db: DB, user: UserDep, facility_id: int | None = None, medicine_id: int | None = None):
    allow(user, ADMIN, ANALYST, FACILITY)
    return job(user, "forecast", run_forecast, scope(user, facility_id), medicine_id)


@router.get("/forecasts")
def forecasts(db: DB, user: UserDep, facility_id: int, medicine_id: int, horizon: int = 30,
              model: Literal["selected", "moving_average", "exponential_smoothing", "xgboost", "fallback"] = "selected"):
    if horizon not in forecasting.HORIZONS:
        raise HTTPException(422, "Choose a forecast horizon of 7, 14, 30, or 60 days")
    f = scope(user, facility_id)
    end = DAY() + timedelta(days=horizon)
    query = queries.selected_forecasts() if model == "selected" else select(Forecast).where(Forecast.model_name == model)
    predicted = db.scalars(queries.filtered(query, Forecast, f, medicine_id).where(
        Forecast.forecast_date > DAY(), Forecast.forecast_date <= end).order_by(Forecast.forecast_date)).all()
    history = db.scalars(queries.filtered(select(Consumption), Consumption, f, medicine_id)
                         .order_by(Consumption.consumption_date.desc()).limit(90)).all()
    return {"items": [serialize(r) for r in predicted], "history": [serialize(r) for r in reversed(history)],
            "interval_basis": "80th percentile absolute error across two 14-day rolling-origin validation folds."}


@router.get("/forecasts/accuracy")
def accuracy(db: DB, user: UserDep, facility_id: int | None = None, medicine_id: int | None = None,
             limit: Limit = 25, offset: Offset = 0):
    query = queries.filtered(select(Accuracy), Accuracy, scope(user, facility_id), medicine_id)
    return queries.page(db, query.order_by(Accuracy.facility_id, Accuracy.medicine_id, Accuracy.model_name), limit, offset)


@router.get("/predictions/stockouts")
def stockouts(db: DB, user: UserDep, facility_id: int | None = None, medicine_id: int | None = None,
              risk: Risk | None = None, limit: Limit = 25, offset: Offset = 0):
    query = queries.stockout_query(scope(user, facility_id), medicine_id)
    if risk:
        query = query.where(Stockout.risk_level == risk)
    return queries.page(db, query, limit, offset)


@router.get("/expiry/risks")
@router.get("/expiry/recommendations")
def expiry(db: DB, user: UserDep, facility_id: int | None = None, medicine_id: int | None = None,
           days: int = 90, limit: Limit = 25, offset: Offset = 0):
    if days not in (7, 15, 30, 60, 90):
        raise HTTPException(422, "Choose an expiry window of 7, 15, 30, 60, or 90 days")
    return queries.page(db, queries.expiry_query(scope(user, facility_id), medicine_id, days), limit, offset)


@router.post("/redistribution/optimize", status_code=202)
def run_optimization(user: UserDep, submit: bool = True):
    allow(user, ADMIN, ANALYST)
    return job(user, "optimization", run_planning, submit)


@router.get("/redistribution/proposals")
def proposals(db: DB, user: UserDep, facility_id: int | None = None, medicine_id: int | None = None,
              status: str | None = None, limit: Limit = 25, offset: Offset = 0):
    query = queries.proposal_query(scope(user, facility_id), medicine_id)
    query = query.where(Proposal.status == status) if status else query.where(Proposal.status != "cancelled")
    return queries.page(db, query, limit, offset)


@router.get("/redistribution/proposals/{proposal_id}")
def proposal(proposal_id: int, db: DB, user: UserDep):
    row = operations.require(db, Proposal, proposal_id)
    operations.proposal_scope(user, row)
    return serialize(row)


@router.post("/redistribution/proposals/{proposal_id}/{action}")
def transfer(proposal_id: int, action: Literal["submit", "approve", "reject", "cancel", "dispatch", "receive", "complete", "simulate-completion"],
             db: DB, user: UserDep):
    allow(user, ADMIN, FACILITY)
    acquire_write_lock(db)
    row = operations.require(db, Proposal, proposal_id)
    operations.proposal_scope(user, row)
    prior = row.status
    if action == "simulate-completion":
        if row.status not in ("approved", "dispatched", "received", "completed"):
            raise HTTPException(409, "Approve the transfer before simulated completion")
        order = {"approved": ("dispatch", "receive", "complete"), "dispatched": ("receive", "complete"),
                 "received": ("complete",), "completed": ()}
        for step in order[row.status]:
            row = operations.transition(db, user, proposal_id, step)
    else:
        row = operations.transition(db, user, proposal_id, action)
    if row.status != prior:
        refresh(db, reoptimize=row.status == "completed")
    db.commit()
    if row.status != prior:
        invalidate()
    return serialize(row)


@router.post("/procurement/generate", status_code=202)
def generate_procurement(user: UserDep):
    allow(user, ADMIN, PROCUREMENT, ANALYST)
    def update():
        with Session.begin() as db:
            acquire_write_lock(db)
            result = refresh(db, reoptimize=False)
        invalidate()
        return result
    return job(user, "procurement", update)


@router.get("/procurement/recommendations")
def procurement(db: DB, user: UserDep, facility_id: int | None = None, medicine_id: int | None = None,
                limit: Limit = 25, offset: Offset = 0):
    return queries.page(db, queries.proc_query(scope(user, facility_id), medicine_id), limit, offset)


@router.get("/procurement/budget")
def budget(db: DB, user: UserDep):
    total = policy(db).budget
    proposed = db.scalar(queries.filtered(select(func.coalesce(func.sum(Procurement.estimated_cost), 0)), Procurement, scope(user)))
    return {"budget": total, "recommended": round(proposed, 2), "remaining": round(max(0, total - proposed), 2)}


@router.post("/ai/chat")
def chat(payload: ChatPayload, db: DB, user: UserDep):
    return copilot.answer(db, user, payload.question, payload.context)


@router.get("/ai/suggested-questions")
def questions(user: UserDep):
    return {"items": copilot.QUESTIONS}


@router.get("/simulation/scenarios")
def scenarios(user: UserDep):
    return {"items": [{"id": k, "name": v[0], "defaults": {"demand_increase": 0, **v[1]}} for k, v in simulation.PRESETS.items()]}


@router.post("/simulation/run", status_code=202)
def simulation_start(payload: simulation.Scenario, db: DB, user: UserDep):
    allow(user, ADMIN, ANALYST)
    if user.facility_id:
        raise HTTPException(403, "Network simulations require network access")
    if payload.scenario not in simulation.PRESETS:
        raise HTTPException(422, "Choose a supported simulation scenario")
    if payload.facility_id:
        operations.require(db, Facility, payload.facility_id)
    params = simulation.Scenario.model_validate({"demand_increase": 0, **simulation.PRESETS[payload.scenario][1],
                                                  **payload.model_dump(exclude_unset=True)})
    return job(user, "simulation", run_simulation, user.id, params)


@router.get("/simulation/history")
def simulation_history(db: DB, user: UserDep, limit: Limit = 25, offset: Offset = 0):
    return queries.page(db, select(Simulation).where(Simulation.owner_id == user.id).order_by(Simulation.id.desc()), limit, offset,
                        lambda row: {"id": row.id, "scenario_name": row.scenario_name, "created_at": row.created_at})


@router.get("/simulation/results/{simulation_id}")
def simulation_result(simulation_id: int, db: DB, user: UserDep):
    row = operations.require(db, Simulation, simulation_id)
    if row.owner_id != user.id:
        raise HTTPException(404, "Simulation is unavailable")
    return serialize(row)


@router.get("/jobs/{identifier}")
def status(identifier: str, user: UserDep):
    with jobs_guard:
        saved = jobs.get(identifier)
        if not saved or saved["owner"] != user.id:
            raise HTTPException(404, "Job is unavailable")
        return {key: value for key, value in saved.items() if key != "owner"}


def report_query(kind, f):
    choices = {"stockouts": queries.stockout_query, "expiry": queries.expiry_query, "redistribution": queries.proposal_query,
               "procurement": queries.proc_query, "inventory": queries.batches_query,
               "accuracy": lambda f: queries.filtered(select(Accuracy), Accuracy, f).order_by(Accuracy.id)}
    return choices[kind](f)


Report = Literal["stockouts", "expiry", "redistribution", "procurement", "inventory", "accuracy", "simulation", "facility"]


@router.get("/reports/export")
def export(db: DB, user: UserDep, kind: Report = "stockouts", facility_id: int | None = None, simulation_id: int | None = None):
    f = scope(user, facility_id)
    if kind == "simulation":
        if simulation_id is None:
            raise HTTPException(422, "Choose a simulation run")
        result = simulation_result(simulation_id, db, user)
        baseline, optimized = result["baseline_results"], result["optimized_results"]
        rows = [{"metric": key, "baseline": baseline.get(key), "optimized": value}
                for key, value in optimized.items() if not isinstance(value, (dict, list))]
    elif kind == "facility":
        rows = [row for row in overview(db, user)["facilities"] if f in (None, row["id"])]
    else:
        rows = [serialize(row) for row in db.scalars(report_query(kind, f).limit(50000))]
        if kind == "inventory" and rows:
            rows = queries.inventory_payload(db, rows)
    return Response(queries.csv_text(rows), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="mediflow-{kind}.csv"'})


@router.get("/reports/{kind}")
def report(kind: Report, db: DB, user: UserDep, facility_id: int | None = None, limit: Limit = 25, offset: Offset = 0):
    f = scope(user, facility_id)
    if kind == "simulation":
        return simulation_history(db, user, limit, offset)
    if kind == "facility":
        items = [row for row in overview(db, user)["facilities"] if f in (None, row["id"])]
        return {"items": items[offset:offset + limit], "total": len(items)}
    result = queries.page(db, report_query(kind, f), limit, offset)
    if kind == "inventory":
        result["items"] = queries.inventory_payload(db, result["items"])
    return result


@router.get("/settings")
def settings(db: DB, user: UserDep):
    return {"policy": policy(db).model_dump(), "roles": ROLES, "can_edit": user.role == ADMIN}


@router.patch("/settings")
def update_policy(payload: Policy, db: DB, user: UserDep):
    allow(user, ADMIN)
    acquire_write_lock(db)
    setting = operations.require(db, Setting, 1)
    record(db, user, "configure", "policy", 1, setting.policy, payload.model_dump())
    setting.policy = payload.model_dump()
    refresh(db)
    db.commit()
    invalidate()
    return setting.policy


@router.get("/admin/{kind}")
def admin_records(kind: Literal["users", "facilities", "suppliers", "audit"], db: DB, user: UserDep,
                  limit: Limit = 25, offset: Offset = 0):
    allow(user, ADMIN)
    entity = {"users": User, "facilities": Facility, "suppliers": Supplier, "audit": Audit}[kind]
    return queries.page(db, select(entity).order_by(entity.id.desc() if kind == "audit" else entity.id),
                        limit, offset, profile if kind == "users" else serialize)


@router.patch("/admin/users/{key}")
def update_user(key: int, payload: UserUpdate, db: DB, user: UserDep):
    allow(user, ADMIN)
    acquire_write_lock(db)
    target = operations.require(db, User, key)
    if user.id == key and (payload.role != ADMIN or payload.facility_id):
        raise HTTPException(409, "Keep your current network administrator access")
    if payload.role in ("facility_manager", "inventory_manager") and not payload.facility_id:
        raise HTTPException(422, "Facility and inventory managers must have a facility assignment")
    if payload.facility_id:
        operations.require(db, Facility, payload.facility_id)
    previous = profile(target)
    target.role, target.facility_id = payload.role, payload.facility_id
    record(db, user, "configure", "user", key, previous, profile(target))
    db.commit()
    return profile(target)


@router.patch("/admin/facilities/{key}")
def update_facility(key: int, payload: FacilityUpdate, db: DB, user: UserDep):
    allow(user, ADMIN)
    acquire_write_lock(db)
    row = operations.require(db, Facility, key)
    if operations.stock_count(db, key) > payload.storage_capacity:
        raise HTTPException(409, "Storage capacity is below stock already on hand")
    previous = serialize(row)
    for name, value in payload.model_dump().items():
        setattr(row, name, value)
    record(db, user, "configure", "facility", key, previous, serialize(row))
    refresh(db)
    db.commit()
    invalidate()
    return serialize(row)


@router.patch("/admin/suppliers/{key}")
def update_supplier(key: int, payload: SupplierUpdate, db: DB, user: UserDep):
    allow(user, ADMIN)
    acquire_write_lock(db)
    row = operations.require(db, Supplier, key)
    previous = serialize(row)
    for name, value in payload.model_dump().items():
        setattr(row, name, value)
    record(db, user, "configure", "supplier", key, previous, serialize(row))
    refresh(db)
    db.commit()
    invalidate()
    return serialize(row)
