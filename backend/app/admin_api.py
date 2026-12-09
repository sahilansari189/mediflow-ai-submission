from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select

from . import operations, queries
from .auth import ADMIN, ROLES, allow, profile
from .auth import AuthenticatedUser as UserDep
from .auth import DatabaseSession as DB
from .dashboard import invalidate
from .db import Audit, Facility, Setting, Supplier, User, acquire_write_lock, record, serialize
from .pagination import Limit, Offset
from .planning import refresh
from .policy import Policy, policy

router = APIRouter()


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
