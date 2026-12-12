"""
Shared-store fixed-window rate limiter for the auth surface.

Used for check-email, register, login, resend-otp, forgot-password where the
threat is credential stuffing / account enumeration / OTP-email flooding.

Storage strategy (industry standard, with honest fallback):
  1. Redis/Valkey when ``RATE_LIMIT_STORAGE_URI`` points at one (the same
     shared store Flask-Limiter already uses in production): atomic INCR +
     TTL, no MongoDB writes on the hot auth path.
  2. MongoDB otherwise (local dev / single node): atomic upsert counter with
     an opportunistic TTL index.

Behaviour:
  - Fixed window per key: floor(now / window_sec) bucket id.
  - Fails OPEN with a warning if the store is unavailable: locking out real
    users because of a transient DB hiccup is worse than a briefly-loose
    limit. The app hard-fails on DB outages anyway on its own auth paths.
  - Never logs user input beyond the key prefix.
"""

from __future__ import annotations

import os
import time
from typing import Optional

_REDIS_FAIL_COOLDOWN_SEC = 60.0
_redis_state: dict = {"client": None, "fail_until": 0.0}


def _redis_client():
    client = _redis_state.get("client")
    if client is not None:
        return client
    uri = (os.environ.get("RATE_LIMIT_STORAGE_URI") or "").strip()
    if not uri.startswith(("redis://", "rediss://", "valkey://", "valkeys://")):
        return None
    try:
        import redis  # lazy: only pay the import when configured

        client = redis.Redis.from_url(
            uri, socket_connect_timeout=1, socket_timeout=1, protocol=2
        )
        _redis_state["client"] = client
        return client
    except Exception:
        return None


def _redis_allow(key_id: str, limit: int, window_sec: int) -> Optional[bool]:
    """Redis fixed-window check; None means 'not available, use fallback'."""
    if time.monotonic() < float(_redis_state.get("fail_until") or 0.0):
        return None
    client = _redis_client()
    if client is None:
        return None
    try:
        count = int(client.incr(key_id))
        if count == 1:
            client.expire(key_id, max(1, window_sec * 2))
        return count <= limit
    except Exception:
        _redis_state["fail_until"] = time.monotonic() + _REDIS_FAIL_COOLDOWN_SEC
        return None


def allow(key: str, limit: int, window_sec: int, *, bucket: Optional[int] = None) -> bool:
    """Return True if this request is within the limit, False if throttled.

    Args:
        key: Stable identity for the bucket, e.g. "login:203.0.113.7".
        limit: Maximum requests allowed per window.
        window_sec: Window length in seconds.
        bucket: Override window bucket id (used by tests).
    """
    try:
        bucket_id = int(bucket) if bucket is not None else int(time.time()) // window_sec
        key_id = f"{key}:{bucket_id}"

        redis_verdict = _redis_allow(f"ratelimit:{key_id}", limit, window_sec)
        if redis_verdict is not None:
            return redis_verdict

        from core.db import get_mongo_db

        db = get_mongo_db()
        if db is None:
            return True  # fail open — DB outage is handled by the app itself

        try:
            db.rate_limits.update_one(
                {"_id": key_id},
                {"$inc": {"count": 1}, "$setOnInsert": {"created_at": time.time()}},
                upsert=True,
            )
        except Exception:
            return True  # write failed — fail open, log via caller
        doc = db.rate_limits.find_one({"_id": key_id}, {"count": 1})
        count = int((doc or {}).get("count", 1))
        # Opportunistic GC: buckets expire after 2 windows (ignore failures).
        if count == 1:
            try:
                db.rate_limits.create_index("created_at", expireAfterSeconds=window_sec * 2)
            except Exception:
                pass
        return count <= limit
    except Exception:
        return True  # fail open — never take auth down because of the limiter


def client_ip(request) -> str:
    """Best-effort client IP behind a proxy chain (first X-Forwarded-For hop)."""
    fwd = (request.headers.get("X-Forwarded-For") or "").split(",")[0].strip()
    if fwd:
        return fwd[:64]
    return (request.remote_addr or "unknown")[:64]
