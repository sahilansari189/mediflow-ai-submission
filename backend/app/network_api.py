from typing import Annotated

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import dashboard, operations, queries
from .auth import AuthenticatedUser as UserDep
from .auth import DatabaseSession as DB
from .auth import scope
from .db import Alert, Facility, Medicine, Proposal, Transaction, serialize
from .demand_api import stockouts
from .pagination import Limit, Offset

router = APIRouter()


class CsvPayload(BaseModel):
    content: str = Field(min_length=1, max_length=1000000)


@router.get("/dashboard/overview")
def overview(db: DB, user: UserDep):
    return dashboard.overview(db, scope(user))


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
    dashboard.invalidate()
    return {"imported": count}


@router.post("/inventory/adjustments")
def adjust_inventory(payload: operations.Adjustment, db: DB, user: UserDep):
    batch = operations.adjust(db, user, payload)
    db.commit()
    dashboard.invalidate()
    return serialize(batch)


@router.get("/inventory/transactions")
def transactions(db: DB, user: UserDep, facility_id: int | None = None, batch_id: int | None = None,
                 limit: Limit = 25, offset: Offset = 0):
    query = queries.filtered(select(Transaction), Transaction, scope(user, facility_id))
    if batch_id:
        query = query.where(Transaction.batch_id == batch_id)
    return queries.page(db, query.order_by(Transaction.id.desc()), limit, offset)
