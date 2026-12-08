"""Browser sessions and bearer authentication endpoints."""
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from .auth import (ADMIN, SESSION_COOKIE, SESSION_SECONDS, VIEWER, AuthenticatedUser, DatabaseSession,
                   allow, passwords, profile, require_browser_header, token, verify)
from .db import DEMO_MODE, User, record

router = APIRouter(prefix="/auth")
_dummy_hash = passwords.hash("verification-placeholder-for-unknown-accounts")


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")
    email: str = Field(min_length=5, max_length=240, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
    password: str = Field(min_length=8, max_length=128)


class Registration(Credentials):
    name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=12, max_length=128)


def authenticate(db, payload):
    user = db.scalar(select(User).where(User.email == payload.email.strip().lower()))
    if not verify(payload.password, user.password_hash if user else _dummy_hash) or not user:
        raise HTTPException(401, "Incorrect email or password")
    return user


@router.post("/login")
def login(payload: Credentials, db: DatabaseSession):
    user = authenticate(db, payload)
    return {"access_token": token(user), "token_type": "bearer", "user": profile(user)}


@router.post("/session")
def browser_login(payload: Credentials, db: DatabaseSession, request: Request, response: Response):
    require_browser_header(request)
    user = authenticate(db, payload)
    response.set_cookie(SESSION_COOKIE, token(user), max_age=SESSION_SECONDS, httponly=True,
                        secure=not DEMO_MODE, samesite="strict", path="/")
    return profile(user)


@router.delete("/session", status_code=204)
def browser_logout(request: Request):
    require_browser_header(request)
    response = Response(status_code=204)
    response.delete_cookie(SESSION_COOKIE, httponly=True, secure=not DEMO_MODE, samesite="strict", path="/")
    return response


@router.post("/register", status_code=201)
def register(payload: Registration, db: DatabaseSession, actor: AuthenticatedUser):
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


@router.get("/me")
def me(user: AuthenticatedUser):
    return profile(user)
