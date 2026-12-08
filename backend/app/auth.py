import os
from datetime import timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer

from .db import DEMO_MODE, Session, User, now

ADMIN = "network_admin"
FACILITY = "facility_manager"
INVENTORY = "inventory_manager"
PROCUREMENT = "procurement_officer"
ANALYST = "supply_chain_analyst"
VIEWER = "viewer"
ROLES = (ADMIN, FACILITY, INVENTORY, PROCUREMENT, ANALYST, VIEWER)
secret = os.getenv("JWT_SECRET", "local-demo-jwt-signing-key-change-me-871b")
if not DEMO_MODE and (len(secret) < 32 or "change-me" in secret or secret.startswith("replace-with")):
    raise RuntimeError("Configure a dedicated JWT_SECRET before starting outside demo mode")

passwords = PasswordHasher()
oauth = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


def session():
    with Session() as db:
        yield db


def verify(password, password_hash):
    try:
        return passwords.verify(password_hash, password)
    except VerificationError:
        return False


def token(user):
    return jwt.encode({"sub": str(user.id), "iss": "mediflow", "exp": now() + timedelta(hours=8)},
                      secret, algorithm="HS256")


def current(access_token=Depends(oauth), db=Depends(session)):
    try:
        claims = jwt.decode(access_token, secret, algorithms=["HS256"], issuer="mediflow",
                            options={"require": ["exp", "sub", "iss"]})
        user = db.get(User, int(claims["sub"]))
    except (jwt.InvalidTokenError, ValueError):
        user = None
    if not user:
        raise HTTPException(401, "A valid sign-in is required", headers={"WWW-Authenticate": "Bearer"})
    return user


def allow(user, *roles):
    if user.role not in roles:
        raise HTTPException(403, "Your role cannot perform this operation")


def scope(user, facility_id=None):
    if user.facility_id is not None and facility_id is not None and user.facility_id != facility_id:
        raise HTTPException(403, "This facility is outside your assigned scope")
    return user.facility_id if user.facility_id is not None else facility_id


def profile(user):
    return {"id": user.id, "name": user.name, "email": user.email,
            "role": user.role, "facility_id": user.facility_id}
