"""Async scorecard worker.

The final-turn scorecard LLM call used to run inline inside the HTTP response.
This worker drains a Mongo-backed job queue instead, so the candidate gets the
next state immediately and a failed scorecard is retried (then dead-lettered)
instead of failing the turn.

Job doc::

    {_id, session_id, status: pending|running|done|dead, attempts,
     max_attempts, idempotency_key, created_at, claimed_at, finished_at, error}
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

COLLECTION = "scorecard_jobs"

logger = logging.getLogger("progeni_atlas.scorecard_worker")


def ensure_indexes(db) -> None:
    """Keep the claim query (oldest pending first) index-backed."""
    try:
        db[COLLECTION].create_index(
            [("status", 1), ("created_at", 1)], name="status_created"
        )
    except Exception as exc:
        logger.warning("ensure_indexes: create_index failed: %s", exc)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def enqueue_scorecard_job(db, session_id: str, *, reason: str = "turn_complete", max_attempts: int = 3) -> str:
    """Idempotent enqueue: one job per session."""
    key = f"scorecard:{session_id}"
    db[COLLECTION].update_one(
        {"idempotency_key": key},
        {"$setOnInsert": {
            "session_id": session_id,
            "status": "pending",
            "attempts": 0,
            "max_attempts": int(max_attempts),
            "idempotency_key": key,
            "reason": reason,
            "created_at": _now(),
        }},
        upsert=True,
    )
    return key


def claim_next_job(db) -> dict | None:
    """Atomically move the oldest pending job to running."""
    from pymongo import ReturnDocument

    return db[COLLECTION].find_one_and_update(
        {"status": "pending"},
        {"$set": {"status": "running", "claimed_at": _now()}, "$inc": {"attempts": 1}},
        sort=[("created_at", 1)],
        return_document=ReturnDocument.AFTER,
    )


def finish_job(db, job: dict, *, ok: bool, error: str | None = None) -> str:
    """Mark done, retry (pending) or dead. Returns the new status."""
    attempts = int(job.get("attempts") or 1)
    max_attempts = int(job.get("max_attempts") or 3)
    if ok:
        status = "done"
    elif attempts >= max_attempts:
        status = "dead"
    else:
        status = "pending"
    fields = {"status": status, "error": error}
    if status in ("done", "dead"):
        fields["finished_at"] = _now()
    db[COLLECTION].update_one({"_id": job["_id"]}, {"$set": fields})
    return status


def run_once(db, generate) -> dict | None:
    """Claim one job and run ``generate(session_id)``; None when the queue is empty."""
    job = claim_next_job(db)
    if not job:
        return None
    try:
        generate(job["session_id"])
        status = finish_job(db, job, ok=True)
    except Exception as exc:  # retry, then dead-letter
        status = finish_job(db, job, ok=False, error=str(exc)[:500])
    return {
        "session_id": job["session_id"],
        "status": status,
        "attempts": job.get("attempts"),
    }


def run_forever(db, generate, *, poll_seconds: float = 2.0, should_stop=None) -> None:
    while not (should_stop and should_stop()):
        result = run_once(db, generate)
        if result is None:
            time.sleep(max(0.2, poll_seconds))


def main() -> None:  # pragma: no cover - process entry point
    from core.db import get_mongo_db
    from app.interview.routes import generate_dynamic_scorecard

    db = get_mongo_db()
    if db is None:
        raise SystemExit("MongoDB is not available")
    ensure_indexes(db)
    run_forever(db, lambda session_id: generate_dynamic_scorecard(session_id))


if __name__ == "__main__":  # pragma: no cover
    main()
