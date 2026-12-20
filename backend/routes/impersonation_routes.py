"""Support impersonation endpoints.

* ``/api/auth/impersonate/accept`` (public, one-time code) opens the read-only
  session in the users app.
* ``/api/auth/impersonate/stop`` exits and revokes the session.
"""
from __future__ import annotations

import json
import os
import traceback
import uuid
from datetime import datetime, timedelta, timezone

from flask import Blueprint, g, jsonify, make_response, request

from core.audit_chain import chain_append
from core.db import get_mongo_db
from core.impersonation import IMPERSONATION_TTL_MINUTES, consume_impersonation_code, encode_marker
from core.security import issue_impersonation_token, require_auth, resolve_user, revoke_token
from core.simple_limiter import allow as _rate_allow, client_ip as _client_ip
from routes.auth_routes import _set_auth_cookies

impersonation_bp = Blueprint("impersonation_bp", __name__)

_ORG_STAFF_ROLES = ("recruiter", "admin", "org_admin", "hr", "employer", "hiring_manager")


def _audit(db, action: str, actor: dict, target: dict, detail: dict | None = None) -> None:
    try:
        chain_append(db.audit_logs, {
            "id": str(uuid.uuid4()),
            "actor_id": str(actor.get("id") or actor.get("_id") or ""),
            "actor_email": str(actor.get("email") or ""),
            "actor_name": str(actor.get("full_name") or actor.get("name") or "Super Administrator"),
            "action": action,
            "entity_type": "user",
            "entity_id": str(target.get("id") or target.get("_id") or ""),
            "detail": detail or {},
            "created_at": datetime.now(timezone.utc).isoformat(),
        })
    except Exception:
        pass


@impersonation_bp.route("/api/auth/impersonate/accept", methods=["POST"])
def accept_impersonation():
    try:
        if not _rate_allow(f"impersonate-accept:{_client_ip(request)}", 20, 60):
            return jsonify({"success": False, "error": "Too many requests"}), 429
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        code = str((request.get_json() or {}).get("code") or "").strip()
        if not code:
            return jsonify({"success": False, "error": "code is required"}), 400

        record = consume_impersonation_code(db, code)
        if not record:
            return jsonify({"success": False, "error": "Invalid or expired impersonation code"}), 401

        actor = resolve_user(record.get("actor_id"))
        target = resolve_user(record.get("target_id"))
        if not actor or not target:
            return jsonify({"success": False, "error": "Account no longer exists"}), 404
        if str(target.get("role", "")).lower() == "super_admin":
            return jsonify({"success": False, "error": "Super admin accounts cannot be impersonated"}), 403
        if str(target.get("status", "")).lower() not in ("active", "1", "true"):
            return jsonify({"success": False, "error": "Target account is not active"}), 403

        token = issue_impersonation_token(actor, target, minutes=IMPERSONATION_TTL_MINUTES)
        role = str(target.get("role") or "candidate").lower()
        redirect_url = "/recruiter/dashboard" if role in _ORG_STAFF_ROLES else "/candidate/dashboard"

        resp = make_response(jsonify({
            "success": True,
            "role": role,
            "redirectUrl": redirect_url,
            "expiresInSec": IMPERSONATION_TTL_MINUTES * 60,
        }))
        _set_auth_cookies(resp, token, role)
        # A refresh cookie would let the impersonation session silently turn
        # into the admin's full session - always drop it.
        resp.delete_cookie("tp_refresh", path="/")

        marker = encode_marker({
            "targetEmail": target.get("email"),
            "targetName": target.get("full_name") or target.get("name"),
            "actorEmail": actor.get("email"),
            "expiresAt": (datetime.now(timezone.utc) + timedelta(minutes=IMPERSONATION_TTL_MINUTES)).isoformat(),
        })
        is_prod = os.environ.get("APP_ENV", "development").strip().lower() in ("production", "prod")
        resp.set_cookie(
            "tp_impersonation", marker,
            max_age=IMPERSONATION_TTL_MINUTES * 60,
            path="/", samesite="Lax", httponly=False, secure=is_prod,
        )

        _audit(db, "impersonation.started", actor, target, {
            "ttlMinutes": IMPERSONATION_TTL_MINUTES,
            "readOnly": True,
        })
        return resp, 200
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500


@impersonation_bp.route("/api/auth/impersonate/stop", methods=["POST"])
@require_auth
def stop_impersonation():
    try:
        db = get_mongo_db()
        claims = getattr(g, "user_claims", None) or {}
        if claims.get("jti"):
            revoke_token(claims.get("jti"), claims.get("exp"))

        resp = make_response(jsonify({"success": True, "redirectUrl": "/login"}))
        for cookie in ("tp_session", "tp_role", "tp_refresh", "tp_impersonation"):
            resp.delete_cookie(cookie, path="/")

        if db is not None and str(claims.get("purpose") or "") == "impersonation":
            act = claims.get("act") or {}
            actor = {"id": act.get("sub"), "email": act.get("email")}
            target = {"id": claims.get("sub"), "email": claims.get("email")}
            _audit(db, "impersonation.stopped", actor, target, {})
        return resp, 200
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500
