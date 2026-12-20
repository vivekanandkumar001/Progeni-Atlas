"""Multi-factor authentication: TOTP enrollment, elevation (re-auth), disable.

Elevation tokens are short-lived JWTs sent back as ``X-MFA-Elevation``; the
super-admin API gate rejects privileged calls until one is present.
"""
from __future__ import annotations

import traceback
from datetime import datetime, timezone

from flask import Blueprint, g, jsonify, request

from core.db import get_mongo_db
from core.mfa import (
    MFA_ELEVATION_MINUTES,
    generate_recovery_codes,
    generate_totp_secret,
    hash_recovery_code,
    otpauth_url,
    verify_totp,
)
from core.secrets_crypto import decrypt_secret, encrypt_secret
from core.security import (
    issue_mfa_elevation,
    require_auth,
    verify_password,
)
from core.simple_limiter import allow as _rate_allow

mfa_bp = Blueprint("mfa_bp", __name__)


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _user() -> dict:
    return getattr(g, "user", None) or {}


def _consume_recovery_code(db, user: dict, code: str) -> bool:
    hashed = hash_recovery_code(code)
    if hashed not in (user.get("mfa_recovery_hashes") or []):
        return False
    db.users.update_one({"_id": user["_id"]}, {"$pull": {"mfa_recovery_hashes": hashed}})
    return True


@mfa_bp.route("/api/auth/mfa/status", methods=["GET"])
@require_auth
def mfa_status():
    user = _user()
    return jsonify({
        "success": True,
        "enabled": bool(user.get("mfa_enabled")),
        "recoveryCodesRemaining": len(user.get("mfa_recovery_hashes") or []),
        "enrolledAt": user.get("mfa_enrolled_at"),
        "elevationMinutes": MFA_ELEVATION_MINUTES,
    }), 200


@mfa_bp.route("/api/auth/mfa/setup", methods=["POST"])
@require_auth
def mfa_setup():
    """Create a pending TOTP secret and return the otpauth URL for the app."""
    try:
        db = get_mongo_db()
        user = _user()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        if user.get("mfa_enabled"):
            return jsonify({"success": False, "error": "MFA is already enabled. Disable it first."}), 409

        secret = generate_totp_secret()
        db.users.update_one(
            {"_id": user["_id"]},
            {"$set": {"mfa_pending_secret": encrypt_secret(secret), "mfa_pending_at": _now_iso()}},
        )
        return jsonify({
            "success": True,
            "secret": secret,
            "otpauthUrl": otpauth_url(secret, str(user.get("email") or "")),
            "message": "Add the secret to your authenticator app, then confirm with a 6-digit code.",
        }), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500


@mfa_bp.route("/api/auth/mfa/enable", methods=["POST"])
@require_auth
def mfa_enable():
    """Confirm the pending secret with a code and issue one-time recovery codes."""
    try:
        db = get_mongo_db()
        user = _user()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        code = str((request.get_json() or {}).get("code") or "")
        pending = decrypt_secret(user.get("mfa_pending_secret") or "")
        if not pending:
            return jsonify({"success": False, "error": "Start MFA setup first."}), 400
        if not verify_totp(pending, code):
            return jsonify({"success": False, "error": "Invalid authenticator code."}), 400

        recovery_codes = generate_recovery_codes()
        db.users.update_one(
            {"_id": user["_id"]},
            {
                "$set": {
                    "mfa_enabled": True,
                    "mfa_secret": encrypt_secret(pending),
                    "mfa_recovery_hashes": [hash_recovery_code(c) for c in recovery_codes],
                    "mfa_enrolled_at": _now_iso(),
                    "updated_at": _now_iso(),
                },
                "$unset": {"mfa_pending_secret": "", "mfa_pending_at": ""},
            },
        )
        return jsonify({
            "success": True,
            "message": "MFA enabled. Store these recovery codes somewhere safe - they are shown once.",
            "recoveryCodes": recovery_codes,
        }), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500


@mfa_bp.route("/api/auth/mfa/verify", methods=["POST"])
@require_auth
def mfa_verify():
    """Exchange a TOTP (or recovery) code for a 30-minute elevation token."""
    try:
        db = get_mongo_db()
        user = _user()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        if not user.get("mfa_enabled"):
            return jsonify({"success": False, "error": "MFA is not enabled for this account."}), 400

        uid = str(user.get("id") or user.get("_id") or "")
        if not _rate_allow(f"mfa-verify:{uid}", 10, 60):
            return jsonify({"success": False, "error": "Too many attempts. Try again in a minute."}), 429

        code = str((request.get_json() or {}).get("code") or "").strip()
        secret = decrypt_secret(user.get("mfa_secret") or "")
        verified = verify_totp(secret, code)
        used_recovery = False
        if not verified:
            used_recovery = _consume_recovery_code(db, user, code)
            verified = used_recovery
        if not verified:
            return jsonify({"success": False, "error": "Invalid code."}), 401

        token = issue_mfa_elevation(user)
        return jsonify({
            "success": True,
            "elevationToken": token,
            "expiresInSec": MFA_ELEVATION_MINUTES * 60,
            "usedRecoveryCode": used_recovery,
            "recoveryCodesRemaining": len(user.get("mfa_recovery_hashes") or []) - (1 if used_recovery else 0),
        }), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500


@mfa_bp.route("/api/auth/mfa/disable", methods=["POST"])
@require_auth
def mfa_disable():
    """Disable MFA after confirming the account password and a current code."""
    try:
        db = get_mongo_db()
        user = _user()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        if not user.get("mfa_enabled"):
            return jsonify({"success": False, "error": "MFA is not enabled."}), 400

        data = request.get_json() or {}
        password = str(data.get("password") or "")
        code = str(data.get("code") or "").strip()

        password_ok, _needs_rehash = verify_password(password, str(user.get("password_hash") or ""))
        if not password_ok:
            return jsonify({"success": False, "error": "Incorrect password."}), 401

        verified = verify_totp(decrypt_secret(user.get("mfa_secret") or ""), code) or _consume_recovery_code(db, user, code)
        if not verified:
            return jsonify({"success": False, "error": "Invalid authenticator or recovery code."}), 401

        db.users.update_one(
            {"_id": user["_id"]},
            {
                "$set": {"mfa_enabled": False, "updated_at": _now_iso()},
                "$unset": {"mfa_secret": "", "mfa_recovery_hashes": "", "mfa_enrolled_at": "", "mfa_pending_secret": "", "mfa_pending_at": ""},
            },
        )
        return jsonify({"success": True, "message": "MFA disabled."}), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500
