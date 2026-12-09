from datetime import timedelta
from typing import Literal

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from . import forecasting, jobs, queries
from .auth import ADMIN, ANALYST, FACILITY, allow, scope
from .auth import AuthenticatedUser as UserDep
from .auth import DatabaseSession as DB
from .dashboard import invalidate
from .db import Accuracy, Consumption, DAY, Forecast, Stockout, serialize
from .pagination import Limit, Offset

router = APIRouter()
Risk = Literal["Critical", "High", "Medium", "Low", "Healthy"]


def run_forecast(facility_id, medicine_id):
    result = forecasting.generate(facility_id, medicine_id)
    invalidate()
    return result


@router.post("/forecasts/generate", status_code=202)
def generate_forecast(db: DB, user: UserDep, facility_id: int | None = None, medicine_id: int | None = None):
    allow(user, ADMIN, ANALYST, FACILITY)
    return jobs.enqueue(user.id, "forecast", run_forecast, scope(user, facility_id), medicine_id)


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
