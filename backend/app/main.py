import logging
import os
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from threading import Lock, Thread
from time import monotonic, perf_counter

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import IntegrityError

from .api import router
from .db import Session, engine
from .request_limits import LimitApiBody


def initialize_deployment(app):
    from sqlalchemy import text
    from scripts.bootstrap import deployment_config, initialize
    try:
        with engine.begin() as connection:
            if engine.dialect.name == "postgresql":
                connection.execute(text("SELECT pg_advisory_xact_lock(2876310985)"))
            initialize(deployment_config(), int(os.getenv("DEMO_SEED", "42")))
        app.state.initialization = "ready"
        logging.getLogger(__name__).info("MediFlow initialization completed")
    except Exception:
        app.state.initialization = "failed"
        logging.getLogger(__name__).exception("MediFlow initialization failed")


@asynccontextmanager
async def lifespan(app):
    from .forecasting import generate
    scheduler = BackgroundScheduler(timezone="UTC")
    if os.getenv("BOOTSTRAP_IN_BACKGROUND") == "true":
        app.state.initialization = "initializing"
        Thread(target=initialize_deployment, args=(app,), daemon=True, name="mediflow-bootstrap").start()
    hours = float(os.getenv("SCHEDULE_HOURS", "24"))
    if hours > 0:
        def scheduled_forecast():
            if app.state.initialization == "ready":
                generate()
        scheduler.add_job(scheduled_forecast, "interval", hours=hours, max_instances=1, coalesce=True)
        scheduler.start()
    yield
    if scheduler.running:
        scheduler.shutdown(wait=False)


app = FastAPI(title="MediFlow AI", version="1.0.0", lifespan=lifespan)
app.state.initialization = "ready"
app.add_middleware(LimitApiBody)
cors_origins = [origin.strip() for origin in os.getenv("CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000").split(",") if origin.strip()]
if "*" in cors_origins:
    raise RuntimeError("CORS_ORIGINS must list explicit origins for browser sessions")
app.add_middleware(CORSMiddleware, allow_origins=cors_origins,
                   allow_credentials=True, allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
                   allow_headers=["Authorization", "Content-Type", "X-MediFlow-Request"])
app.include_router(router, prefix="/api/v1")
rates = defaultdict(deque)
guard = Lock()


@app.middleware("http")
async def rate_and_timing(request: Request, call_next):
    path = request.url.path
    if path.startswith("/api/") and request.method != "OPTIONS" and app.state.initialization != "ready":
        message = ("The synthetic dataset and forecasts are being initialized. Try again shortly."
                   if app.state.initialization == "initializing" else "Initialization failed. See the API service logs.")
        return JSONResponse({"error": {"code": "initialization_pending", "message": message}}, status_code=503,
                            headers={"Cache-Control": "no-store"})
    is_sensitive = request.method == "POST" and path.rstrip("/") in {
        "/api/v1/auth/login", "/api/v1/auth/session", "/api/v1/auth/register",
    }
    if request.method != "OPTIONS":
        timestamp = monotonic()
        bucket = (request.client.host if request.client else "unknown", "auth" if is_sensitive else "general")
        with guard:
            if len(rates) > 10000:
                for key in [key for key, items in rates.items() if not items or items[-1] <= timestamp - 60]:
                    del rates[key]
            if bucket not in rates and len(rates) >= 20000:
                return JSONResponse({"error": {"code": "rate_limited", "message": "Try again shortly"}}, status_code=429)
            events = rates[bucket]
            while events and events[0] <= timestamp - 60:
                events.popleft()
            if len(events) >= (15 if is_sensitive else 600):
                return JSONResponse({"error": {"code": "rate_limited", "message": "Too many requests"}},
                                    status_code=429, headers={"Retry-After": "60"})
            events.append(timestamp)
    start = perf_counter()
    response = await call_next(request)
    response.headers["Server-Timing"] = f"api;dur={(perf_counter() - start) * 1000:.2f}"
    if path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.exception_handler(HTTPException)
async def http_error(_, error):
    return JSONResponse({"error": {"code": f"http_{error.status_code}", "message": error.detail}},
                        status_code=error.status_code, headers=error.headers)


@app.exception_handler(RequestValidationError)
async def validation_error(_, error):
    return JSONResponse({"error": {"code": "validation_failed", "message": "Check the request inputs",
                                   "details": [{"field": ".".join(map(str, item["loc"])), "message": item["msg"]}
                                               for item in error.errors()]}}, status_code=422)


@app.exception_handler(IntegrityError)
async def integrity_error(_, error):
    logging.getLogger(__name__).warning("Database constraint prevented a write")
    return JSONResponse({"error": {"code": "integrity_conflict", "message": "The update conflicts with existing records"}},
                        status_code=409)


@app.get("/healthz")
def health():
    from sqlalchemy import text
    with Session() as db:
        db.execute(text("SELECT 1"))
    return {"status": "ok"}


@app.get("/readyz")
def readiness():
    current = app.state.initialization
    return JSONResponse({"status": current}, status_code=200 if current == "ready" else 503)
