"""Shared helpers for super-admin routes: id matching and audited actions.

Mongo documents in this codebase are addressed by a string ``id`` field in most
collections, but some legacy rows only carry an ``_id`` (string or ObjectId).
These helpers keep every super-admin handler matching all three shapes instead
of silently missing ObjectId-addressed documents.
"""
from __future__ import annotations

import logging
import re
import uuid
from datetime import datetime, timezone

from bson import ObjectId
from flask import g

from core.audit_chain import chain_append

logger = logging.getLogger("progeni_atlas.admin_utils")


def id_candidates(value) -> list:
    """Return the raw string id plus its ObjectId form when it is valid."""
    raw = str(value or "").strip()
    if not raw:
        return []
    candidates: list = [raw]
    if ObjectId.is_valid(raw):
        candidates.append(ObjectId(raw))
    return candidates


def match_id(value, *fields) -> dict:
    """Mongo clause matching ``value`` against id fields (string or ObjectId)."""
    candidates = id_candidates(value)
    fields = fields or ("id", "_id")
    return {"$or": [{field: cand} for field in fields for cand in candidates]} if candidates else {"_id": None}


def match_user(user_ref) -> dict:
    """Match a user by string id, ObjectId ``_id`` or email (case-insensitive)."""
    ref = str(user_ref or "").strip()
    clauses = []
    if ref:
        clauses.append(match_id(ref, "id", "_id"))
        clauses.append({"email": {"$regex": f"^{re.escape(ref)}$", "$options": "i"}})
    return {"$or": clauses} if clauses else {"_id": None}


def _actor() -> dict:
    user = getattr(g, "user", None) or {}
    return {
        "actor_id": str(user.get("id") or user.get("_id") or ""),
        "actor_email": str(user.get("email") or ""),
        "actor_name": str(user.get("full_name") or user.get("name") or "Super Administrator"),
    }


def audit_admin(db, action: str, entity_type: str, entity_id=None, detail=None, org_id=None) -> dict:
    """Append one hash-chained audit entry for a super-admin action."""
    entry = {
        "id": str(uuid.uuid4()),
        **_actor(),
        "action": action,
        "entity_type": entity_type,
        "entity_id": str(entity_id) if entity_id else None,
        "detail": detail or {},
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    if org_id:
        entry["org_id"] = str(org_id)
    support_reason = getattr(g, "support_reason", None)
    if support_reason:
        entry["support_reason"] = support_reason
    if db is None:
        return entry
    try:
        chain_append(db.audit_logs, entry)
    except Exception as exc:  # never fail the action after it already happened
        logger.error("audit_admin failed for %s: %s", action, exc)
    return entry


def is_active_status(status) -> bool:
    return str(status or "").strip().lower() in ("active", "1", "true")


def active_super_admin_count(db, exclude_user_ids=()) -> int:
    """Count active super admins, optionally excluding specific user ids."""
    if db is None:
        return 0
    excluded = {str(x) for x in exclude_user_ids if x}
    count = 0
    for user in db.users.find({"role": {"$regex": "^super_admin$", "$options": "i"}}):
        if not is_active_status(user.get("status")):
            continue
        uid = str(user.get("id") or user.get("_id") or "")
        if uid in excluded:
            continue
        count += 1
    return count
