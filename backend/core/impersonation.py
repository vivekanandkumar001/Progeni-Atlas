"""One-time codes for support impersonation handoff.

The admin console mints a code, the users app exchanges it for a short-lived
read-only impersonation session. Codes are hashed at rest, single-use and
expire after two minutes.
"""
from __future__ import annotations

import base64
import hashlib
import json
import secrets
from datetime import datetime, timedelta, timezone

CODE_TTL_SECONDS = 120
IMPERSONATION_TTL_MINUTES = 15


def hash_impersonation_code(code: str) -> str:
    return hashlib.sha256(f"progeni:impersonation:{str(code or '').strip()}".encode("utf-8")).hexdigest()


def encode_marker(payload: dict) -> str:
    """Cookie-safe marker: base64url JSON (no quotes/commas for the cookie jar)."""
    raw = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def decode_marker(value: str) -> dict | None:
    try:
        padded = str(value or "") + "=" * (-len(str(value or "")) % 4)
        parsed = json.loads(base64.urlsafe_b64decode(padded.encode("ascii")))
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def create_impersonation_code(db, actor: dict, target: dict) -> str:
    """Store a hashed one-time code and return the raw value (shown once)."""
    raw = secrets.token_urlsafe(24)
    now = datetime.now(timezone.utc)
    db.impersonation_codes.insert_one({
        "code_hash": hash_impersonation_code(raw),
        "actor_id": str(actor.get("id") or actor.get("_id") or ""),
        "actor_email": str(actor.get("email") or ""),
        "target_id": str(target.get("id") or target.get("_id") or ""),
        "target_email": str(target.get("email") or ""),
        "created_at": now,
        "expires_at": now + timedelta(seconds=CODE_TTL_SECONDS),
        "used": False,
        "used_at": None,
    })
    return raw


def consume_impersonation_code(db, code: str) -> dict | None:
    """Atomically mark a valid code used and return its record."""
    now = datetime.now(timezone.utc)
    return db.impersonation_codes.find_one_and_update(
        {"code_hash": hash_impersonation_code(code), "used": False, "expires_at": {"$gt": now}},
        {"$set": {"used": True, "used_at": now}},
    )
