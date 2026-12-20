"""
Progeni Atlas — Security & Authentication Helpers
===================================================
Provides JWT decoding, request authentication, role-based authorization decorators,
password hashing, and OTP generation/verification.
Transactional email templates live in `core.email_templates`.
"""
from __future__ import annotations

import hashlib
import hmac
import logging
import os
import re
import secrets
import threading
import time
import traceback
from collections import OrderedDict
from datetime import datetime, timezone
from functools import wraps

import jwt
from flask import g, jsonify, request

from core.db import get_mongo_db
from core.email_templates import (  # noqa: F401 — backwards-compatible re-exports
    send_candidate_decision_email_smtp,
    send_interview_completion_email_smtp,
    send_interview_invite_email_smtp,
    send_otp_email_smtp,
    send_team_invite_email_smtp,
)
from core.http_utils import safe_log_tag

def _resolve_jwt_secret() -> str:
    env_secret = (
        os.environ.get("SWAMI_SECRET_KEY")
        or os.environ.get("JWT_SECRET")
        or os.environ.get("SECRET_KEY")
        or os.environ.get("FLASK_SECRET_KEY")
        or ""
    ).strip()
    if env_secret:
        return env_secret
    app_env = os.environ.get("APP_ENV", "development").strip().lower()
    if app_env in ("production", "prod", "staging"):
        raise RuntimeError(
            "FATAL: SWAMI_SECRET_KEY / JWT_SECRET must be set when APP_ENV is production/staging."
        )
    # Ephemeral per-process dev/test key — never a static hardcoded literal.
    return secrets.token_urlsafe(48)


SWAMI_SECRET_KEY = _resolve_jwt_secret()
JWT_ALGORITHM = os.environ.get("JWT_ALGORITHM", "HS256").strip() or "HS256"
_EPHEMERAL_OTP_PEPPER = secrets.token_urlsafe(48)

# OTP security policy
OTP_LENGTH = 6
OTP_TTL_SEC = int(os.environ.get("OTP_TTL_SEC", 120))
OTP_RESEND_COOLDOWN_SEC = int(os.environ.get("OTP_RESEND_COOLDOWN_SEC", 120))
OTP_MAX_ATTEMPTS = 5
OTP_RE = re.compile(r"^\d{6}$")

# Modern Cryptographic Password Hasher (Argon2id - OWASP Recommended)
try:
    from argon2 import PasswordHasher
    from argon2.exceptions import InvalidHashError, VerifyMismatchError

    _ARGON2_HASHER = PasswordHasher(
        time_cost=3,
        memory_cost=65536,
        parallelism=4,
        hash_len=32,
    )
except ImportError:
    _ARGON2_HASHER = None

logger = logging.getLogger(__name__)


def hash_password(password: str) -> str:
    """Hash password using Argon2id, falling back to PBKDF2-HMAC-SHA256."""
    if not password:
        raise ValueError("Password cannot be empty.")
    if _ARGON2_HASHER is not None:
        return _ARGON2_HASHER.hash(password)
    salt = secrets.token_hex(16)
    derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 100000)
    return f"$pbkdf2$100000${salt}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> tuple[bool, bool]:
    """Verify password against stored hash; returns (is_valid, needs_rehash)."""
    if not password or not stored_hash:
        return False, False

    stored = stored_hash.strip()

    if stored.startswith("$argon2"):
        if _ARGON2_HASHER is not None:
            try:
                _ARGON2_HASHER.verify(stored, password)
                return True, _ARGON2_HASHER.check_needs_rehash(stored)
            except (VerifyMismatchError, InvalidHashError):
                return False, False
        return False, False

    if stored.startswith(("$2a$", "$2b$", "$2y$")):
        try:
            import bcrypt

            if bcrypt.checkpw(password.encode("utf-8"), stored.encode("utf-8")):
                return True, True
        except Exception:
            pass
        return False, False

    if stored.startswith("$pbkdf2$"):
        parts = stored.split("$")
        if len(parts) == 5:
            try:
                rounds = int(parts[2])
                salt = parts[3].encode("utf-8")
                expected = parts[4]
                derived = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, rounds).hex()
                if hmac.compare_digest(derived, expected):
                    return True, True
            except Exception:
                return False, False

    if len(stored) == 64 and all(c in "0123456789abcdefABCDEF" for c in stored):
        candidate = hashlib.sha256(password.encode("utf-8")).hexdigest()
        if hmac.compare_digest(candidate.lower(), stored.lower()):
            return True, True

    return False, False


def validate_password_strength(password: str) -> tuple[bool, str | None]:
    if not password or len(password) < 8:
        return False, "Password must be at least 8 characters long."
    if len(password) > 128:
        return False, "Password cannot exceed 128 characters."
    return True, None


def _as_aware_utc(dt) -> datetime:
    if dt is None:
        return datetime.now(timezone.utc)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _resolve_otp_pepper() -> str:
    pepper = (
        os.environ.get("OTP_PEPPER")
        or os.environ.get("SWAMI_SECRET_KEY")
        or os.environ.get("JWT_SECRET")
        or ""
    ).strip()
    if pepper:
        return pepper
    app_env = os.environ.get("APP_ENV", "development").strip().lower()
    if app_env in ("production", "prod", "staging"):
        raise RuntimeError("FATAL: OTP_PEPPER or JWT_SECRET must be set in production/staging.")
    return _EPHEMERAL_OTP_PEPPER


def hash_otp(otp_code: str) -> str:
    pepper = _resolve_otp_pepper()
    return hmac.new(pepper.encode("utf-8"), otp_code.encode("utf-8"), hashlib.sha256).hexdigest()


def check_otp_hash(otp_code: str, stored_hash: str) -> bool:
    return hmac.compare_digest(hash_otp(otp_code), stored_hash)


def generate_otp_code() -> str:
    return f"{secrets.randbelow(900000) + 100000}"


_LINKED_CACHE: OrderedDict[str, float] = OrderedDict()
_LINKED_CACHE_LOCK = threading.Lock()
_LINKED_CACHE_MAX = 4096


def link_candidate_records_by_email(user_id: str, email: str) -> None:
    """Link pre-existing orphan sessions, invitations, and notifications to candidate user_id."""
    if not user_id or not email:
        return
    clean_email = email.strip().lower()
    cache_key = f"{user_id}:{clean_email}"
    now_ts = time.time()
    with _LINKED_CACHE_LOCK:
        cached_ts = _LINKED_CACHE.get(cache_key)
        if cached_ts is not None and (now_ts - cached_ts) < 1800:
            _LINKED_CACHE.move_to_end(cache_key)
            return
        _LINKED_CACHE[cache_key] = now_ts
        _LINKED_CACHE.move_to_end(cache_key)
        while len(_LINKED_CACHE) > _LINKED_CACHE_MAX:
            _LINKED_CACHE.popitem(last=False)

    try:
        db = get_mongo_db()
        if db is None:
            return
        now_iso = datetime.now(timezone.utc).isoformat()

        if db.interview_sessions.find_one(
            {"candidate_email": clean_email, "candidate_id": {"$ne": user_id}}, {"_id": 1}
        ):
            db.interview_sessions.update_many(
                {"candidate_email": clean_email, "candidate_id": {"$ne": user_id}},
                {"$set": {"candidate_id": user_id, "userId": user_id, "updated_at": now_iso}},
            )

        if db.interview_invitations.find_one(
            {"candidate_email": clean_email, "candidate_id": {"$ne": user_id}}, {"_id": 1}
        ):
            db.interview_invitations.update_many(
                {"candidate_email": clean_email, "candidate_id": {"$ne": user_id}},
                {"$set": {"candidate_id": user_id, "updated_at": now_iso}},
            )

        if db.candidate_notifications.find_one(
            {"candidate_email": clean_email, "candidate_id": {"$ne": user_id}}, {"_id": 1}
        ):
            db.candidate_notifications.update_many(
                {"candidate_email": clean_email, "candidate_id": {"$ne": user_id}},
                {"$set": {"candidate_id": user_id}},
            )
        logger.debug("[AUTO-CLAIM] Linked records for %s -> %s", safe_log_tag(clean_email), user_id)
    except Exception as exc:
        logger.warning("[AUTO-CLAIM WARNING] Failed linking records for %s: %s", safe_log_tag(email), exc)


_REVOKED_TOKENS_MEM: OrderedDict[str, float] = OrderedDict()
_REVOKED_LOCK = threading.Lock()
_REVOKED_MEM_MAX = 4096


def revoke_token(jti: str | None, exp_ts: float | int | None = None) -> None:
    """Persist token JTI revocation in MongoDB (with in-memory fallback)."""
    clean_jti = str(jti or "").strip()
    if not clean_jti:
        return
    now_ts = time.time()
    exp_val = float(exp_ts) if exp_ts is not None else (now_ts + 7 * 86400)
    if exp_val <= now_ts:
        return
    with _REVOKED_LOCK:
        _REVOKED_TOKENS_MEM[clean_jti] = exp_val
        _REVOKED_TOKENS_MEM.move_to_end(clean_jti)
        while len(_REVOKED_TOKENS_MEM) > _REVOKED_MEM_MAX:
            _REVOKED_TOKENS_MEM.popitem(last=False)
    try:
        db = get_mongo_db()
        if db is not None:
            expires_at = datetime.fromtimestamp(exp_val, tz=timezone.utc)
            db.revoked_tokens.update_one(
                {"jti": clean_jti},
                {"$set": {"jti": clean_jti, "expires_at": expires_at, "revoked_at": datetime.now(timezone.utc)}},
                upsert=True,
            )
    except Exception as exc:
        logger.warning("[revoke_token] DB write failed: %s", exc)


def is_token_revoked(jti: str | None) -> bool:
    """Check whether a token JTI has been revoked."""
    clean_jti = str(jti or "").strip()
    if not clean_jti:
        return False
    now_ts = time.time()
    with _REVOKED_LOCK:
        exp_val = _REVOKED_TOKENS_MEM.get(clean_jti)
        if exp_val is not None:
            if exp_val > now_ts:
                return True
            _REVOKED_TOKENS_MEM.pop(clean_jti, None)
    try:
        db = get_mongo_db()
        if db is not None:
            doc = db.revoked_tokens.find_one({"jti": clean_jti}, {"_id": 1, "expires_at": 1})
            if doc:
                return True
    except Exception as exc:
        logger.warning("[is_token_revoked] DB lookup failed: %s", exc)
    return False


def _decode_access_token(raw_token: str) -> dict | None:
    """Return JWT claims or None if invalid/expired/revoked."""
    secret = (os.environ.get("JWT_SECRET") or SWAMI_SECRET_KEY or "").strip()
    if not raw_token or not secret:
        return None

    token = raw_token.strip().strip('"').strip("'")
    if token.lower().startswith("bearer "):
        token = token[7:].strip()

    try:
        claims = jwt.decode(token, secret, algorithms=[JWT_ALGORITHM, "HS256"])
    except Exception:
        return None

    if not isinstance(claims, dict) or claims.get("type") == "refresh":
        return None

    exp = claims.get("exp")
    if exp is not None:
        try:
            if float(exp) < datetime.now(timezone.utc).timestamp():
                return None
        except (ValueError, TypeError):
            return None

    if claims.get("jti") and is_token_revoked(claims.get("jti")):
        return None

    return claims


def _authenticate_request() -> tuple[dict | None, tuple | None]:
    """Resolve caller from Authorization header or tp_session cookie."""
    header = request.headers.get("Authorization", "")
    scheme, _, param = header.partition(" ")
    raw_token = ""
    clean_param = param.strip()
    if scheme.lower() == "bearer" and clean_param and clean_param not in ("null", "undefined"):
        raw_token = clean_param
    elif request.cookies.get("tp_session"):
        cookie_val = request.cookies.get("tp_session", "").strip()
        if cookie_val and cookie_val not in ("null", "undefined"):
            raw_token = cookie_val

    if not raw_token:
        return None, (jsonify({"success": False, "error": "Authentication required"}), 401)

    claims = _decode_access_token(raw_token)
    if not claims:
        return None, (jsonify({"success": False, "error": "Invalid or expired credentials"}), 401)

    # Support impersonation sessions are strictly read-only and can never touch
    # admin, billing or MFA surfaces. The only allowed mutation is exiting.
    if str(claims.get("purpose") or "") == "impersonation":
        path = request.path or ""
        is_stop = path == "/api/auth/impersonate/stop"
        # Only the admin surface is fully off-limits: every mutation is already
        # blocked by the method check above, and candidates need read access to
        # their own billing/wallet to render their dashboard.
        blocked_prefixes = ("/api/super-admin",)
        if (request.method.upper() not in ("GET", "HEAD", "OPTIONS") and not is_stop) or path.startswith(blocked_prefixes):
            return None, (jsonify({
                "success": False,
                "error": "Impersonation sessions are read-only. Exit impersonation to make changes.",
                "error_code": "impersonation_read_only",
            }), 403)

    return claims, None


def resolve_user(user_id_or_conn, user_id=None) -> dict | None:
    """Load the caller account document from MongoDB."""
    target_id = user_id if user_id is not None else user_id_or_conn
    if hasattr(target_id, "headers") or hasattr(target_id, "environ"):
        try:
            claims, _ = _authenticate_request()
            target_id = claims.get("sub") or claims.get("email") if claims else None
        except Exception:
            target_id = None
    if not target_id:
        return None
    try:
        db = get_mongo_db()
        if db is None:
            return None
        s_id = str(target_id).strip()
        or_conditions = [{"id": s_id}, {"_id": s_id}, {"email": s_id.lower()}]
        try:
            from bson import ObjectId

            if ObjectId.is_valid(s_id):
                or_conditions.append({"_id": ObjectId(s_id)})
        except Exception:
            pass
        user = db.users.find_one({"$or": or_conditions})
        if user:
            user["id"] = str(user.get("id") or user.get("_id"))
        return user
    except Exception as exc:
        logger.warning("[resolve_user] MongoDB lookup warning: %s", exc)
        return None


def _resolve_active_user(claims: dict) -> tuple[dict | None, tuple | None]:
    try:
        user = resolve_user(claims.get("sub"))
        if not user and claims.get("email"):
            user = resolve_user(claims.get("email"))
    except Exception:
        traceback.print_exc()
        return None, (jsonify({"success": False, "error": "Database unavailable"}), 503)

    if user is None:
        return None, (jsonify({"success": False, "error": "Account not found"}), 401)
    if str(user.get("status", "")).lower() not in ("active", "1", "true"):
        return None, (jsonify({"success": False, "error": "Account is suspended"}), 403)
    # Session revocation: tokens minted before the user's token version was
    # bumped (password reset, admin revoke, account deletion) must not auth.
    claims_ver = claims.get("ver") if isinstance(claims, dict) else None
    user_ver = user.get("token_version")
    if claims_ver is not None and user_ver is not None:
        try:
            if int(claims_ver) < int(user_ver):
                return None, (jsonify({"success": False, "error": "Session revoked. Please sign in again."}), 401)
        except (TypeError, ValueError):
            pass
    return user, None


def issue_impersonation_token(actor: dict, target: dict, minutes: int = 15) -> str:
    """Mint a short-lived read-only token that acts as ``target`` for ``actor``."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(target.get("id") or target.get("_id") or ""),
        "email": str(target.get("email") or ""),
        "role": str(target.get("role") or "candidate").lower(),
        "type": "access",
        "purpose": "impersonation",
        "act": {
            "sub": str(actor.get("id") or actor.get("_id") or ""),
            "email": str(actor.get("email") or ""),
        },
        "jti": secrets.token_hex(16),
        "iat": int(now.timestamp()),
        "exp": int(now.timestamp()) + max(1, int(minutes)) * 60,
        "ver": int(target.get("token_version") or 1),
    }
    token = jwt.encode(payload, _resolve_jwt_secret(), algorithm=JWT_ALGORITHM)
    return token.decode("utf-8") if isinstance(token, bytes) else token


MFA_ELEVATION_HEADER = "X-MFA-Elevation"
MFA_ELEVATION_MINUTES = 30


def issue_mfa_elevation(user: dict, minutes: int = MFA_ELEVATION_MINUTES) -> str:
    """Short-lived proof that the user re-authenticated with a second factor."""
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user.get("id") or user.get("_id") or ""),
        "purpose": "mfa_elevation",
        "iat": int(now.timestamp()),
        "exp": int(now.timestamp()) + minutes * 60,
    }
    token = jwt.encode(payload, _resolve_jwt_secret(), algorithm=JWT_ALGORITHM)
    return token.decode("utf-8") if isinstance(token, bytes) else token


def is_mfa_elevated(raw_token: str, user: dict) -> bool:
    """Validate an X-MFA-Elevation token for this exact user."""
    token = (raw_token or "").strip()
    if not token:
        return False
    try:
        claims = jwt.decode(token, _resolve_jwt_secret(), algorithms=[JWT_ALGORITHM, "HS256"])
    except Exception:
        return False
    if claims.get("purpose") != "mfa_elevation":
        return False
    if str(claims.get("sub") or "") != str(user.get("id") or user.get("_id") or ""):
        return False
    try:
        return float(claims.get("exp") or 0) > datetime.now(timezone.utc).timestamp()
    except (TypeError, ValueError):
        return False


def require_auth(view):
    """Enforce authenticated active user on route."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        claims, error = _authenticate_request()
        if error:
            return error
        user, user_err = _resolve_active_user(claims)  # type: ignore[arg-type]
        if user_err:
            return user_err
        g.user_claims = claims
        g.user = dict(user)  # type: ignore[arg-type]
        return view(*args, **kwargs)

    return wrapper


def require_super_admin(view):
    """Strictly require active platform `super_admin` verified from MongoDB."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        claims, error = _authenticate_request()
        if error:
            return error
        user, user_err = _resolve_active_user(claims)  # type: ignore[arg-type]
        if user_err:
            return user_err

        # Second factor: once MFA is enabled, every privileged call needs a
        # short-lived elevation token obtained from /api/auth/mfa/verify.
        if bool((user or {}).get("mfa_enabled")):
            if not is_mfa_elevated(request.headers.get(MFA_ELEVATION_HEADER, ""), user):  # type: ignore[arg-type]
                return jsonify({
                    "success": False,
                    "error": "MFA verification required. Re-authenticate with your authenticator app.",
                    "error_code": "mfa_required",
                }), 403

        # Authoritative DB role check — never trust stale JWT claims, and never
        # allow org_admin / admin onto platform-wide super-admin endpoints.
        # A granular permission layer then decides the exact capability: the
        # super_admin role holds the full registry by default, while other
        # roles (or specific accounts) may be granted or denied individual
        # permissions.
        from core.permissions import has_permission_for_request

        if not has_permission_for_request(get_mongo_db(), user):  # type: ignore[arg-type]
            db_role = str((user or {}).get("role", "")).lower().strip()
            message = (
                "Platform super_admin access required"
                if db_role != "super_admin"
                else "Your account is not permitted to perform this action"
            )
            return jsonify({"success": False, "error": message}), 403
        g.user_claims = claims
        g.user = dict(user)  # type: ignore[arg-type]
        return view(*args, **kwargs)

    return wrapper


def require_support_reason(view):
    """Require a justification header for privileged platform mutations.

    Stack below ``require_super_admin``. The reason travels in the
    ``X-Support-Reason`` header and is recorded on audit entries through
    ``g.support_reason`` so every privileged change is attributable.
    """

    MIN_LENGTH = 10

    @wraps(view)
    def wrapper(*args, **kwargs):
        reason = (request.headers.get("X-Support-Reason") or "").strip()
        if len(reason) < MIN_LENGTH:
            return jsonify({
                "success": False,
                "error": f"A support reason of at least {MIN_LENGTH} characters is required (X-Support-Reason header).",
            }), 400
        g.support_reason = reason
        return view(*args, **kwargs)

    return wrapper


def require_session_access(view):
    """Session-scoped authorization for /api/interview/.../<session_id> routes."""

    @wraps(view)
    def wrapper(*args, **kwargs):
        claims, error = _authenticate_request()
        if error:
            return error
        user, user_err = _resolve_active_user(claims)  # type: ignore[arg-type]
        if user_err:
            return user_err

        session_id = kwargs.get("session_id") or (args[0] if args else None)
        session_id = str(session_id or "").strip()
        if not session_id:
            return jsonify({"success": False, "error": "Session id required"}), 400

        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503

        session_doc = db.interview_sessions.find_one(
            {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]},
        )
        if not session_doc:
            return jsonify({"error": "Interview session not found", "status": 404}), 404

        g.user_claims = claims
        g.user = dict(user)  # type: ignore[arg-type]
        g.session_document = session_doc

        role = str(user.get("role", "")).lower()  # type: ignore[union-attr]
        if role == "super_admin":
            return view(*args, **kwargs)

        uid = str(user.get("id") or user.get("_id") or "").strip().lower()  # type: ignore[union-attr]
        email = str(user.get("email") or "").strip().lower()  # type: ignore[union-attr]

        def _owns(*fields: str) -> bool:
            for field in fields:
                value = session_doc.get(field)
                cleaned = str(value).strip().lower() if value else ""
                if cleaned and (cleaned == uid or cleaned == email):
                    return True
            return False

        if _owns("candidate_id", "candidate_email", "candidateId", "candidateEmail", "user_id", "userId"):
            return view(*args, **kwargs)
        if _owns("recruiter_id", "recruiter_email", "recruiterId", "recruiterEmail"):
            return view(*args, **kwargs)

        caller_org = str(user.get("org_id") or user.get("orgId") or "").strip()  # type: ignore[union-attr]
        session_org = str(session_doc.get("org_id") or session_doc.get("orgId") or "").strip()
        if caller_org and session_org and caller_org == session_org:
            if role in ("recruiter", "hr", "admin", "org_admin", "employer"):
                return view(*args, **kwargs)

        return jsonify({"success": False, "error": "You do not have access to this interview session"}), 403

    return wrapper
