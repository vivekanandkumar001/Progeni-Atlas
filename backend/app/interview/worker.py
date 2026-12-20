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
import os
import threading
import time
import uuid
from datetime import datetime, timezone, timedelta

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


def reclaim_stale_jobs(db, *, stale_seconds: int = 300) -> int:
    """Reset stale 'running' jobs whose claim expired back to 'pending' or 'dead'."""
    cutoff = (datetime.now(timezone.utc) - timedelta(seconds=max(1, int(stale_seconds)))).isoformat()
    reclaimed = 0
    try:
        stale_docs = list(db[COLLECTION].find({"status": "running", "claimed_at": {"$lt": cutoff}}))
    except Exception:
        return 0
    for job in stale_docs:
        attempts = int(job.get("attempts") or 1)
        max_attempts = int(job.get("max_attempts") or 3)
        next_status = "dead" if attempts >= max_attempts else "pending"
        fields = {
            "status": next_status,
            "error": "Reclaimed after worker claim timeout",
        }
        if next_status == "dead":
            fields["finished_at"] = _now()
        try:
            res = db[COLLECTION].update_one(
                {"_id": job["_id"], "status": "running", "claimed_at": {"$lt": cutoff}},
                {"$set": fields},
            )
            if getattr(res, "modified_count", 0):
                reclaimed += 1
        except Exception:
            pass
    return reclaimed


def claim_next_job(db, *, stale_seconds: int = 300) -> dict | None:
    """Reclaim stale running jobs, then atomically move the oldest pending job to running."""
    from pymongo import ReturnDocument

    reclaim_stale_jobs(db, stale_seconds=stale_seconds)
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


def acquire_aptitude_lease(db, owner_id: str, ttl_seconds: int = 840) -> bool:
    """Acquire an atomic MongoDB lease for the dedicated worker's daily scheduler."""
    now = datetime.now(timezone.utc)
    expires = now + timedelta(seconds=max(30, int(ttl_seconds)))
    try:
        from pymongo import ReturnDocument

        doc = db.platform_leases.find_one_and_update(
            {
                "_id": "aptitude_daily_gen",
                "$or": [
                    {"expires_at": {"$lte": now}},
                    {"owner": owner_id},
                ],
            },
            {"$set": {"owner": owner_id, "updated_at": now, "expires_at": expires}},
            upsert=True,
            return_document=ReturnDocument.AFTER,
        )
        return bool(doc and doc.get("owner") == owner_id)
    except Exception:
        return False


def run_aptitude_daily_tick(db, *, owner_id: str | None = None, lease_ttl_seconds: int = 840) -> dict | None:
    """Run aptitude daily generation inside the worker container when enabled and lease is held."""
    enabled = (os.environ.get("APTITUDE_DAILY_GEN_ENABLED") or "true").strip().lower()
    if enabled in ("false", "0", "off", "disable", "no"):
        return None
    if os.environ.get("TESTING") or db is None:
        return None
    lease_owner = owner_id or f"worker-{os.getpid()}-{uuid.uuid4().hex[:8]}"
    if not acquire_aptitude_lease(db, lease_owner, ttl_seconds=lease_ttl_seconds):
        return None
    from app.aptitude.generator import run_daily_if_needed

    result = run_daily_if_needed(db)
    status = result.get("status")
    if status in ("ok", "paused", "error", "skipped"):
        logger.info("[APTITUDE DAILY] %s", result)
    if status == "ok":
        try:
            from app.aptitude.analytics import compute_item_stats

            stats = compute_item_stats(db)
            logger.info(
                "[APTITUDE ANALYTICS] items=%s flagged=%s avgDiscrimination=%s",
                stats.get("items"),
                stats.get("flagged"),
                stats.get("avgDiscrimination"),
            )
        except Exception as stats_err:
            logger.warning("[APTITUDE ANALYTICS] error: %s: %s", type(stats_err).__name__, stats_err)
    return result


def _start_worker_aptitude_scheduler(db, should_stop=None, *, interval_seconds: float = 900.0) -> None:
    """Background daemon inside progeni-worker keeping aptitude daily bank generation off web workers."""
    owner_id = f"worker-{os.getpid()}-{uuid.uuid4().hex[:8]}"

    def _loop() -> None:
        time.sleep(min(15.0, interval_seconds))
        while not (should_stop and should_stop()):
            try:
                run_aptitude_daily_tick(db, owner_id=owner_id)
            except Exception as exc:
                logger.warning("[APTITUDE DAILY] worker error: %s", exc)
            time.sleep(max(30.0, interval_seconds))

    t = threading.Thread(target=_loop, name="worker-aptitude-daily-gen", daemon=True)
    t.start()


def run_forever(db, generate, *, poll_seconds: float = 2.0, should_stop=None) -> None:
    while not (should_stop and should_stop()):
        result = run_once(db, generate)
        if result is None:
            time.sleep(max(0.2, poll_seconds))


def main() -> None:  # pragma: no cover - process entry point
    if os.environ.get("JSON_LOGS", "true").strip().lower() not in ("0", "false", "no", "off"):
        from core.json_logging import configure_json_logging

        configure_json_logging("worker")
    from core.db import get_mongo_db
    from app.interview.services.scorecard import generate_dynamic_scorecard

    db = get_mongo_db()
    if db is None:
        raise SystemExit("MongoDB is not available")
    ensure_indexes(db)
    _start_worker_aptitude_scheduler(db)
    run_forever(db, lambda session_id: generate_dynamic_scorecard(session_id))


if __name__ == "__main__":  # pragma: no cover
    main()
