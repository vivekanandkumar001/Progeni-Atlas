"""Maker-checker (four-eyes) approvals for privileged platform actions.

Flow
----
1. A super admin attempts a gated action without ``X-Approval-Id``.
2. The backend creates an ``admin_approval_requests`` document capturing the
   exact method + path + query + JSON payload (hashed) and returns HTTP 428.
3. A DIFFERENT super admin approves (or rejects) it in the Approvals page.
4. The approved request is replayed with ``X-Approval-Id``; the hash must match
   exactly, so an approval can never be reused for a modified payload, and it
   is consumed after one successful execution.
"""
from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps

from flask import g, jsonify, request

from core.admin_utils import audit_admin
from core.db import get_mongo_db
from core.permissions import has_permission, permission_for_request

logger = logging.getLogger("progeni_atlas.approvals")

APPROVAL_TTL_HOURS = 24
APPROVAL_HEADER = "X-Approval-Id"
_SAFE_METHODS = ("GET", "HEAD", "OPTIONS")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: datetime) -> str:
    return dt.isoformat()


def _actor() -> dict:
    user = getattr(g, "user", None) or {}
    return {
        "id": str(user.get("id") or user.get("_id") or ""),
        "email": str(user.get("email") or ""),
        "name": str(user.get("full_name") or user.get("name") or "Super Administrator"),
    }


def request_fingerprint(method: str, path: str, query: str, payload) -> str:
    canonical = json.dumps(
        {
            "method": str(method).upper(),
            "path": str(path),
            "query": str(query or ""),
            "payload": payload or {},
        },
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _summarize(action: str, payload) -> str:
    bits = [action]
    if isinstance(payload, dict):
        for key in ("amount", "amountUsd", "status", "role", "permissions", "notes", "reason"):
            value = payload.get(key)
            if value in (None, "", [], {}):
                continue
            if isinstance(value, (list, dict)):
                value = f"{len(value)} item(s)"
            bits.append(f"{key}={value}")
    return " · ".join(str(b) for b in bits)


def create_approval(db, action: str, method: str, path: str, query: str, payload, reason: str | None = None) -> dict:
    """Persist (or reuse) a pending approval request for this exact action."""
    actor = _actor()
    fingerprint = request_fingerprint(method, path, query, payload)
    now = _now()

    existing = db.admin_approval_requests.find_one({
        "requestHash": fingerprint,
        "requested_by": actor["id"],
        "status": "pending",
    })
    if existing:
        existing.pop("_id", None)
        return existing

    doc = {
        "id": f"apr-{uuid.uuid4().hex[:10]}",
        "action": action,
        "method": str(method).upper(),
        "path": path,
        "query": query or "",
        "payload": payload or {},
        "requestHash": fingerprint,
        "summary": _summarize(action, payload),
        "reason": reason,
        "status": "pending",
        "requested_by": actor["id"],
        "requested_by_email": actor["email"],
        "requested_by_name": actor["name"],
        "requested_at": _iso(now),
        "expires_at": _iso(now + timedelta(hours=APPROVAL_TTL_HOURS)),
        "decisions": [],
        "consumed_at": None,
        "consumed_by": None,
    }
    db.admin_approval_requests.insert_one(doc)
    audit_admin(db, "approval.requested", "admin_approval", doc["id"], {
        "action": action, "method": doc["method"], "path": path, "query": query or "",
    })
    doc.pop("_id", None)
    return doc


def _validate_approval(db, approval_id: str, fingerprint: str):
    doc = db.admin_approval_requests.find_one({"id": approval_id})
    if not doc:
        return None, ("Approval request not found", 404)
    if doc.get("requestHash") != fingerprint:
        return None, ("Approval does not match this action or payload", 409)
    if doc.get("status") != "approved":
        return None, (f"Approval is '{doc.get('status')}', not approved", 409)
    try:
        if datetime.fromisoformat(str(doc.get("expires_at"))) < _now():
            return None, ("Approval has expired", 410)
    except (TypeError, ValueError):
        pass
    return doc, None


def require_approval(action: str):
    """Four-eyes gate. Stack below ``require_super_admin``."""

    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if request.method.upper() in _SAFE_METHODS:
                return view(*args, **kwargs)

            db = get_mongo_db()
            if db is None:
                return jsonify({"success": False, "error": "Database unavailable"}), 503

            payload = request.get_json(silent=True) or {}
            query = request.query_string.decode("utf-8", "ignore")
            fingerprint = request_fingerprint(request.method, request.path, query, payload)
            approval_id = (request.headers.get(APPROVAL_HEADER) or "").strip()

            if not approval_id:
                doc = create_approval(db, action, request.method, request.path, query, payload)
                return jsonify({
                    "success": False,
                    "approvalRequired": True,
                    "approvalId": doc["id"],
                    "message": (
                        f"Approval required: request {doc['id']} created. "
                        "Another Super Admin must approve it on the Approvals page."
                    ),
                }), 428

            doc, err = _validate_approval(db, approval_id, fingerprint)
            if err:
                return jsonify({"success": False, "error": err[0]}), err[1]

            response = view(*args, **kwargs)
            status = response[1] if isinstance(response, tuple) else getattr(response, "status_code", 200)
            if status < 400:
                actor = _actor()
                db.admin_approval_requests.update_one(
                    {"id": approval_id, "status": "approved"},
                    {"$set": {"status": "consumed", "consumed_at": _iso(_now()), "consumed_by": actor["id"]}},
                )
                audit_admin(db, "approval.consumed", "admin_approval", approval_id, {
                    "action": action, "path": request.path,
                })
            return response

        return wrapper

    return decorator
