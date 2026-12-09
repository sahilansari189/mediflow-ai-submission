from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import copilot, dashboard, jobs, operations, queries, simulation
from .auth import ADMIN, ANALYST, allow, scope
from .auth import AuthenticatedUser as UserDep
from .auth import DatabaseSession as DB
from .db import Accuracy, Facility, Session, Simulation, serialize
from .pagination import Limit, Offset
from .policy import policy

router = APIRouter()


def run_simulation(owner, params):
    with Session.begin() as db:
        baseline, optimized = simulation.run(db, params, policy(db))
        saved = Simulation(owner_id=owner, scenario_name=simulation.PRESETS[params.scenario][0],
                           scenario_parameters=params.model_dump(), baseline_results=baseline, optimized_results=optimized)
        db.add(saved)
        db.flush()
        return {"result_id": saved.id}


class ChatPayload(BaseModel):
    question: str = Field(min_length=2, max_length=1500)
    context: copilot.ChatContext | None = None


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
    return jobs.enqueue(user.id, "simulation", run_simulation, user.id, params)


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
    return jobs.get_status(identifier, user.id)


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
        rows = [row for row in dashboard.overview(db, scope(user))["facilities"] if f in (None, row["id"])]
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
        items = [row for row in dashboard.overview(db, scope(user))["facilities"] if f in (None, row["id"])]
        return {"items": items[offset:offset + limit], "total": len(items)}
    result = queries.page(db, report_query(kind, f), limit, offset)
    if kind == "inventory":
        result["items"] = queries.inventory_payload(db, result["items"])
    return result
