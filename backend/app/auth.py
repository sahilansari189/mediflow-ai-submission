import os
from secrets import token_urlsafe
from datetime import timedelta
from typing import Annotated

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPBearer
from sqlalchemy.orm import Session as OrmSession

from .db import DEMO_MODE, Session, User, now

ADMIN = "network_admin"
FACILITY = "facility_manager"
INVENTORY = "inventory_manager"
PROCUREMENT = "procurement_officer"
ANALYST = "supply_chain_analyst"
VIEWER = "viewer"
ROLES = (ADMIN, FACILITY, INVENTORY, PROCUREMENT, ANALYST, VIEWER)
secret = os.getenv("JWT_SECRET", "")
is_dedicated_secret = len(secret) >= 32 and "change-me" not in secret and not secret.startswith("replace-with")
if not DEMO_MODE and not is_dedicated_secret:
    raise RuntimeError("Configure a dedicated JWT_SECRET before starting outside demo mode")
secret = secret if is_dedicated_secret else token_urlsafe(48)

passwords = PasswordHasher()
bearer = HTTPBearer(auto_error=False)
SESSION_COOKIE = "mediflow_session" if DEMO_MODE else "__Host-mediflow_session"
SESSION_SECONDS = 8 * 60 * 60
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def session():
    with Session() as db:
        yield db


def verify(password, password_hash):
    try:
        return passwords.verify(password_hash, password)
    except VerificationError:
        return False


def token(user):
    return jwt.encode({"sub": str(user.id), "iss": "mediflow", "exp": now() + timedelta(seconds=SESSION_SECONDS)},
                      secret, algorithm="HS256")


def require_browser_header(request: Request):
    if request.headers.get("X-MediFlow-Request") != "1":
        raise HTTPException(403, "Browser session requests require the MediFlow request header")


def current(request: Request, authorization=Depends(bearer), db=Depends(session)):
    access_token = authorization.credentials if authorization else request.cookies.get(SESSION_COOKIE)
    if access_token and not authorization and request.method not in SAFE_METHODS:
        require_browser_header(request)
    try:
        user = None
        if access_token:
            claims = jwt.decode(access_token, secret, algorithms=["HS256"], issuer="mediflow",
                                options={"require": ["exp", "sub", "iss"]})
            user = db.get(User, int(claims["sub"]))
    except (jwt.InvalidTokenError, ValueError):
        user = None
    if not user:
        raise HTTPException(401, "A valid sign-in is required", headers={"WWW-Authenticate": "Bearer"})
    return user


DatabaseSession = Annotated[OrmSession, Depends(session)]
AuthenticatedUser = Annotated[User, Depends(current)]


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
