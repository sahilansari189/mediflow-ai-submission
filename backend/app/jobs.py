"""Bounded in-process queue for long-running API operations."""
import logging
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from uuid import uuid4

from fastapi import HTTPException

logger = logging.getLogger(__name__)
_pending_states = {"queued", "running"}
_jobs = {}
_guard = Lock()
_worker = ThreadPoolExecutor(max_workers=2, thread_name_prefix="mediflow")


def enqueue(owner_id, kind, function, *args):
    with _guard:
        pending = [job for job in _jobs.values() if job["status"] in _pending_states]
        if len(pending) >= 8 or (kind != "simulation" and any(job["kind"] == kind for job in pending)):
            raise HTTPException(409, f"A {kind} job is already running or the queue is full")
        if len(_jobs) >= 200:
            oldest_finished = next(key for key, job in _jobs.items() if job["status"] not in _pending_states)
            del _jobs[oldest_finished]
        identifier = uuid4().hex
        _jobs[identifier] = {"id": identifier, "owner": owner_id, "kind": kind, "status": "queued"}
    _worker.submit(_execute, identifier, kind, function, args)
    return {"id": identifier, "status": "queued"}


def _execute(identifier, kind, function, args):
    with _guard:
        _jobs[identifier]["status"] = "running"
    try:
        result = function(*args)
    except Exception:
        logger.exception("Background job failed: %s", kind)
        with _guard:
            _jobs[identifier].update(status="failed", message="The job failed. See server logs for details.")
    else:
        with _guard:
            _jobs[identifier].update(status="completed", result=result)


def get_status(identifier, owner_id):
    with _guard:
        job = _jobs.get(identifier)
        if not job or job["owner"] != owner_id:
            raise HTTPException(404, "Job is unavailable")
        return {key: value for key, value in job.items() if key != "owner"}
