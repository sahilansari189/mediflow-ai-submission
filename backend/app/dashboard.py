from threading import Lock
from time import monotonic

from sqlalchemy import select

from . import queries
from .db import Setting

overview_cache = {}
cache_guard = Lock()


def invalidate():
    with cache_guard:
        overview_cache.clear()


def overview(db, facility_id):
    timestamp = monotonic()
    revision = db.scalar(select(Setting.revision).where(Setting.id == 1))
    with cache_guard:
        cached = overview_cache.get(facility_id)
        if cached and cached[0] >= timestamp and cached[1] == revision:
            return cached[2]
    data = queries.dashboard(db, facility_id)
    with cache_guard:
        overview_cache[facility_id] = (timestamp + 60, revision, data)
    return data
