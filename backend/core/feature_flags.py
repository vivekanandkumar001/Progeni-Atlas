"""Database-backed feature flags and kill switches.

Flags are safe defaults in code, overridable from the ``feature_flags``
collection. Reads are cached for a few seconds so a hot path (an email send)
does not query Mongo per call, and writes invalidate the cache immediately.
"""
from __future__ import annotations

import os
import time
from datetime import datetime, timezone

from core.db import get_mongo_db

COLLECTION = "feature_flags"

DEFAULTS: dict[str, bool] = {
    "email_notifications": True,
    "whatsapp_notifications": True,
    "new_registrations": True,
    "adaptive_questions": True,
    "voice_interview_room": True,
}

DESCRIPTIONS: dict[str, str] = {
    "email_notifications": "Send transactional email (OTP, invites, decisions).",
    "whatsapp_notifications": "Send WhatsApp notifications when a provider is configured.",
    "new_registrations": "Allow new candidate and recruiter sign-ups.",
    "adaptive_questions": "Extend the interview past the planned arc while time remains.",
    "voice_interview_room": "Route interviews to the realtime voice room.",
}

_TTL_SECONDS = 5.0
_cache: dict[str, tuple[float, bool]] = {}


def invalidate(name: str | None = None) -> None:
    if name is None:
        _cache.clear()
    else:
        _cache.pop(name, None)


def _row(key: str, doc: dict | None, default: bool) -> dict:
    doc = doc or {}
    return {
        "key": key,
        "enabled": bool(doc["enabled"]) if "enabled" in doc else default,
        "default": default,
        "description": str(doc.get("description") or DESCRIPTIONS.get(key) or ""),
        "updated_at": doc.get("updated_at"),
        "updated_by": doc.get("updated_by"),
        "is_default": "enabled" not in doc,
    }


def list_flags(db=None) -> list[dict]:
    db = db if db is not None else get_mongo_db()
    stored: dict[str, dict] = {}
    if db is not None:
        try:
            stored = {str(d.get("key")): d for d in db[COLLECTION].find({})}
        except Exception:  # noqa: BLE001
            stored = {}

    rows = [_row(key, stored.get(key), default) for key, default in DEFAULTS.items()]
    for key, doc in stored.items():
        if key not in DEFAULTS:
            rows.append(_row(key, doc, False))
    return sorted(rows, key=lambda row: (row["key"] not in DEFAULTS, row["key"]))


def get_flag(name: str, *, db=None) -> dict:
    key = str(name or "").strip()
    if not key:
        raise ValueError("Feature flag name is required")
    db = db if db is not None else get_mongo_db()
    doc = None
    if db is not None:
        try:
            doc = db[COLLECTION].find_one({"key": key})
        except Exception:  # noqa: BLE001
            doc = None
    default = DEFAULTS.get(key, False)
    return _row(key, doc, default)


def is_enabled(name: str, *, db=None, default: bool | None = None) -> bool:
    """Resolve a flag; a missing DB row falls back to the code default."""
    fallback = DEFAULTS.get(name, bool(default)) if default is None else bool(default)
    key = str(name or "").strip()
    if not key:
        return fallback

    now = time.monotonic()
    hit = _cache.get(key)
    if hit and hit[0] > now:
        return hit[1]

    value = fallback
    db = db if db is not None else get_mongo_db()
    if db is not None:
        try:
            doc = db[COLLECTION].find_one({"key": key}, {"enabled": 1})
            if doc is not None and "enabled" in doc:
                value = bool(doc["enabled"])
        except Exception:  # noqa: BLE001
            value = fallback

    _cache[key] = (now + _TTL_SECONDS, value)
    return value


def set_flag(name: str, enabled: bool, *, actor: str = "", db=None) -> dict:
    key = str(name or "").strip()
    if not key:
        raise ValueError("Feature flag name is required")
    db = db if db is not None else get_mongo_db()
    if db is None:
        raise RuntimeError("Database unavailable")

    now = datetime.now(timezone.utc).isoformat()
    db[COLLECTION].update_one(
        {"key": key},
        {
            "$set": {
                "key": key,
                "enabled": bool(enabled),
                "description": DESCRIPTIONS.get(key, ""),
                "updated_at": now,
                "updated_by": str(actor or ""),
            }
        },
        upsert=True,
    )
    invalidate(key)
    doc = db[COLLECTION].find_one({"key": key}) or {}
    doc.pop("_id", None)
    return _row(key, doc, DEFAULTS.get(key, False))
