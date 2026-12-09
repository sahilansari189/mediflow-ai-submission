from typing import Literal

from fastapi import APIRouter
from sqlalchemy import func, select

from . import jobs, operations, queries
from .auth import ADMIN, ANALYST, FACILITY, PROCUREMENT, allow, scope
from .auth import AuthenticatedUser as UserDep
from .auth import DatabaseSession as DB
from .dashboard import invalidate
from .db import Proposal, Procurement, Session, acquire_write_lock, serialize
from .pagination import Limit, Offset
from .planning import refresh
from .policy import policy

router = APIRouter()


def run_planning(submit=True):
    with Session.begin() as db:
        acquire_write_lock(db)
        data = refresh(db, submit=submit)
    invalidate()
    return data


@router.post("/redistribution/optimize", status_code=202)
def run_optimization(user: UserDep, submit: bool = True):
    allow(user, ADMIN, ANALYST)
    return jobs.enqueue(user.id, "optimization", run_planning, submit)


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
    row, changed = operations.apply_transfer_action(db, user, proposal_id, action)
    db.commit()
    if changed:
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
    return jobs.enqueue(user.id, "procurement", update)


@router.get("/procurement/recommendations")
def procurement(db: DB, user: UserDep, facility_id: int | None = None, medicine_id: int | None = None,
                limit: Limit = 25, offset: Offset = 0):
    return queries.page(db, queries.proc_query(scope(user, facility_id), medicine_id), limit, offset)


@router.get("/procurement/budget")
def budget(db: DB, user: UserDep):
    total = policy(db).budget
    proposed = db.scalar(queries.filtered(select(func.coalesce(func.sum(Procurement.estimated_cost), 0)), Procurement, scope(user)))
    return {"budget": total, "recommended": round(proposed, 2), "remaining": round(max(0, total - proposed), 2)}
