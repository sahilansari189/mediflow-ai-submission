from collections import defaultdict
from datetime import timedelta
from pathlib import Path
from tempfile import NamedTemporaryFile
from time import perf_counter

import joblib
import numpy as np
import pandas as pd
from sklearn.metrics import mean_absolute_error, root_mean_squared_error
from sqlalchemy import delete, insert, select
from statsmodels.tsa.holtwinters import SimpleExpSmoothing
from xgboost import XGBRegressor

from .db import Accuracy, Batch, Consumption, DAY, Forecast, MODEL_DIR, Order, acquire_write_lock, transaction

MODELS = ("moving_average", "exponential_smoothing", "xgboost")
HORIZONS = (7, 14, 30, 60)
VERSION = "1.0"


def features(history, day):
    return [
        history[-1], history[-7], history[-14], history[-28],
        np.mean(history[-7:]), np.mean(history[-28:]),
        np.sin(2 * np.pi * day.weekday() / 7), np.cos(2 * np.pi * day.weekday() / 7),
        np.sin(2 * np.pi * day.timetuple().tm_yday / 365.25),
        np.cos(2 * np.pi * day.timetuple().tm_yday / 365.25),
    ]


def predict(name, values, dates, future):
    if not values:
        return [0.] * len(future), 0.
    if name in {"moving_average", "fallback"}:
        window = values[-28:]
        mean = float(np.mean(window))
        weekdays = defaultdict(list)
        for day, value in zip(dates[-84:], values[-84:]):
            weekdays[day.weekday()].append(value)
        predictions = [(.55 * mean + .45 * np.mean(weekdays[day.weekday()]))
                       if len(weekdays[day.weekday()]) >= 4 else mean for day in future]
        return list(map(float, predictions)), {"mean": mean, "weekday_history": dict(weekdays)}
    if name == "exponential_smoothing":
        fitted = SimpleExpSmoothing(values, initialization_method="estimated").fit()
        return np.maximum(0, fitted.forecast(len(future))).tolist(), fitted
    matrix = np.asarray([features(values[:i], dates[i]) for i in range(28, len(values))])
    fitted = XGBRegressor(n_estimators=35, max_depth=3, learning_rate=.14, n_jobs=1, random_state=42,
                          tree_method="hist", objective="reg:squarederror")
    fitted.fit(matrix, values[28:])
    history = values.copy()
    for day in future:
        history.append(max(0., float(fitted.predict(np.asarray([features(history, day)]))[0])))
    return history[len(values):], fitted


def metrics(actual, prediction):
    actual, prediction = np.asarray(actual), np.asarray(prediction)
    total = actual.sum()
    return {"mae": round(float(mean_absolute_error(actual, prediction)), 4),
            "rmse": round(float(root_mean_squared_error(actual, prediction)), 4),
            "wape": round(float(np.abs(prediction - actual).sum() / total), 4) if total else None,
            "bias": round(float(np.mean(prediction - actual)), 4), "validation_days": len(actual)}


def compare(values, dates, future):
    if len(values) < 75:
        p, model = predict("fallback", values, dates, future)
        return "fallback", {"fallback": (p, None, {"reason": "Fewer than 75 historical days", "validation_days": 0})}, model
    validation = {}
    for name in MODELS:
        actual, tested = [], []
        # Non-overlapping rolling-origin validation. A fold never reads its own observed demand.
        for split in (len(values) - 28, len(values) - 14):
            fold = values[split:split + 14]
            predicted, _ = predict(name, values[:split], dates[:split], dates[split:split + 14])
            actual.extend(fold)
            tested.extend(predicted)
        error = np.abs(np.asarray(tested) - np.asarray(actual))
        validation[name] = (float(np.quantile(error, .8, method="higher")), metrics(actual, tested))
    best = min(MODELS, key=lambda m: (validation[m][1]["mae"], validation[m][1]["rmse"]))
    combined = {}
    chosen_model = None
    for name, (error, score) in validation.items():
        prediction, fitted = predict(name, values, dates, future)
        combined[name] = (prediction, error, score)
        if name == best:
            chosen_model = fitted
    return best, combined, chosen_model


def generate(facility_id=None, medicine_id=None, write_artifacts=True):
    start = perf_counter()
    today = DAY()
    with transaction() as db:
        ids = set(db.execute(select(Batch.facility_id, Batch.medicine_id).distinct()).all())
        ids.update(db.execute(select(Order.facility_id, Order.medicine_id).distinct()).all())
        query = select(Consumption.facility_id, Consumption.medicine_id, Consumption.consumption_date,
                       Consumption.demand_quantity).where(Consumption.consumption_date < today)
        if facility_id is not None:
            query = query.where(Consumption.facility_id == facility_id)
        if medicine_id is not None:
            query = query.where(Consumption.medicine_id == medicine_id)
        history = defaultdict(dict)
        for facility, medicine, day, demand in db.execute(query):
            history[facility, medicine][day] = demand
    ids.update(history)
    ids = sorted((f, m) for f, m in ids if facility_id in (None, f) and medicine_id in (None, m))
    future = [today + timedelta(days=i) for i in range(1, 61)]
    scores, forecasts, artifacts = [], [], {}
    for facility, medicine in ids:
        observed = history[facility, medicine]
        dates = pd.date_range(min(observed), today - timedelta(days=1)).date.tolist() if observed else []
        # Interpolate only internal gaps from previous observations, avoiding access to future folds.
        values = pd.Series([observed.get(day, np.nan) for day in dates], dtype="float64").ffill().fillna(0).tolist()
        best, candidates, artifact = compare(values, dates, future)
        if write_artifacts:
            artifacts[(facility, medicine)] = (best, artifact, dates[-1:] if dates else [])
        for name, (prediction, error, score) in candidates.items():
            pair = dict(facility_id=facility, medicine_id=medicine, model_name=name)
            scores.append(dict(**pair, metrics=score, selected=best == name))
            forecasts.extend(dict(**pair, forecast_date=day, predicted_demand=round(v, 3), model_version=VERSION,
                                  lower_bound=round(max(0, v - error), 3) if error is not None else None,
                                  upper_bound=round(v + error, 3) if error is not None else None)
                             for day, v in zip(future, prediction))
    from .planning import refresh
    with transaction() as db:
        acquire_write_lock(db)
        for entity in (Forecast, Accuracy):
            query = delete(entity)
            if facility_id is not None:
                query = query.where(entity.facility_id == facility_id)
            if medicine_id is not None:
                query = query.where(entity.medicine_id == medicine_id)
            db.execute(query)
        if scores:
            db.execute(insert(Accuracy), scores)
        if forecasts:
            db.execute(insert(Forecast), forecasts)
        refresh(db)
    if artifacts:
        directory = Path(MODEL_DIR)
        directory.mkdir(parents=True, exist_ok=True)
        name = f"forecast-v{VERSION}-{facility_id or 'all'}-{medicine_id or 'all'}.joblib"
        with NamedTemporaryFile(dir=directory, suffix=".joblib", delete=False) as handle:
            temporary = Path(handle.name)
        try:
            joblib.dump(artifacts, temporary, compress=3)
            temporary.replace(directory / name)
        finally:
            temporary.unlink(missing_ok=True)
    return {"pairs": len(ids), "forecast_rows": len(forecasts), "elapsed_ms": round((perf_counter() - start) * 1000, 1)}
