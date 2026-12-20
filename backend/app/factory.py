"""
Progeni Atlas — Flask Application Factory
=========================================
Creates and configures the Flask application instance cleanly without
import-time dual-package collisions or accidental worker side-effects.
"""
from __future__ import annotations

import logging
import os
import sys
import time
from datetime import datetime, timezone
from urllib.parse import urlparse

from dotenv import load_dotenv
from flask import Flask, jsonify, make_response, request, send_from_directory
from werkzeug.middleware.proxy_fix import ProxyFix

logger = logging.getLogger("progeni_atlas.factory")


def _configure_stdio() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
            sys.stderr.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _load_env() -> None:
    app_dir = os.path.dirname(os.path.abspath(__file__))
    backend_dir = os.path.dirname(app_dir)
    root_dir = os.path.dirname(backend_dir)
    root_env = os.path.join(root_dir, ".env")
    backend_env = os.path.join(backend_dir, ".env")
    if os.path.exists(root_env):
        load_dotenv(root_env)
    elif os.path.exists(backend_env):
        load_dotenv(backend_env)


def _validate_production_env() -> None:
    app_env = os.environ.get("APP_ENV", "development").strip().lower()
    if app_env != "production":
        return
    if not any(
        os.environ.get(k)
        for k in ("SWAMI_SECRET_KEY", "JWT_SECRET", "SECRET_KEY", "FLASK_SECRET_KEY")
    ):
        raise RuntimeError(
            "FATAL: APP_ENV=production but no JWT secret is set "
            "(SWAMI_SECRET_KEY / JWT_SECRET / SECRET_KEY / FLASK_SECRET_KEY). "
            'Refusing to boot. Generate one with: python -c "import secrets; print(secrets.token_urlsafe(48))"'
        )
    if not (os.environ.get("MONGO_URI") or os.environ.get("MONGODB_URI")):
        raise RuntimeError(
            "FATAL: APP_ENV=production but MONGO_URI/MONGODB_URI is not set. "
            "The API cannot serve data without the database. Refusing to boot."
        )


def _get_allowed_cors_origins() -> list[str]:
    raw = os.environ.get(
        "CORS_ORIGINS",
        "http://localhost:3000,http://127.0.0.1:3000,https://atlas.progeni.live,https://api.progeni.live",
    )
    origins = [o.strip() for o in raw.split(",") if o.strip() and o.strip() != "*"]
    for required in ("https://atlas.progeni.live", "https://api.progeni.live"):
        if required not in origins:
            origins.append(required)
    return origins


def _is_origin_allowed(origin: str | None, allowed_origins: list[str]) -> bool:
    if not origin:
        return False
    if origin in allowed_origins:
        return True
    try:
        parsed = urlparse(origin)
        host = (parsed.hostname or "").lower()
        if parsed.scheme == "https" and (host == "progeni.live" or host.endswith(".progeni.live")):
            return True
    except Exception:
        pass
    return False


def create_app(*, init_db: bool = True, start_scheduler: bool = False) -> Flask:
    """Build and configure the Progeni Atlas Flask WSGI application.

    Web workers stay stateless; background schedulers run exclusively inside
    the dedicated worker process (``app.interview.worker``).
    """
    _configure_stdio()
    _load_env()
    if os.environ.get("JSON_LOGS", "true").strip().lower() not in ("0", "false", "no", "off") and not os.environ.get("TESTING"):
        from core.json_logging import configure_json_logging

        configure_json_logging("web")
    _validate_production_env()

    from core.constants import UPLOAD_DIR
    from core.db import get_mongo_db, init_mongo_db
    from core.security import SWAMI_SECRET_KEY, _authenticate_request, resolve_user
    from routes import register_blueprints

    flask_app = Flask(__name__)
    flask_app.secret_key = SWAMI_SECRET_KEY
    flask_app.config["MAX_CONTENT_LENGTH"] = int(
        os.environ.get("MAX_CONTENT_LENGTH", 25 * 1024 * 1024)
    )

    if os.environ.get("TRUST_PROXY_HEADERS", "false").lower() in ("true", "1", "t"):
        flask_app.wsgi_app = ProxyFix(flask_app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    allowed_cors_origins = _get_allowed_cors_origins()
    allow_headers = "Content-Type,Authorization,X-Requested-With,X-Support-Reason,X-Client-Platform"
    allow_methods = "GET,PUT,POST,PATCH,DELETE,OPTIONS"

    @flask_app.before_request
    def handle_preflight():
        if request.method == "OPTIONS":
            origin = request.headers.get("Origin")
            res = make_response("", 204)
            if _is_origin_allowed(origin, allowed_cors_origins):
                res.headers["Access-Control-Allow-Origin"] = origin
                res.headers["Access-Control-Allow-Credentials"] = "true"
                res.headers.add("Vary", "Origin")
            res.headers["Access-Control-Allow-Headers"] = allow_headers
            res.headers["Access-Control-Allow-Methods"] = allow_methods
            res.headers["Access-Control-Max-Age"] = "86400"
            return res

    @flask_app.after_request
    def after_request(response):
        origin = request.headers.get("Origin")
        if _is_origin_allowed(origin, allowed_cors_origins):
            response.headers["Access-Control-Allow-Origin"] = origin
            response.headers["Access-Control-Allow-Credentials"] = "true"
            response.headers.add("Vary", "Origin")
        response.headers["Access-Control-Allow-Headers"] = allow_headers
        response.headers["Access-Control-Allow-Methods"] = allow_methods

        if request.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
            response.headers["Pragma"] = "no-cache"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["X-XSS-Protection"] = "0"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(self), microphone=(self), geolocation=()"
        if request.is_secure or request.headers.get("X-Forwarded-Proto", "").lower() == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response

    # ------------------------------------------------------------------
    # Maintenance mode enforcement (platform_settings.maintenance_mode).
    # Cached for 15s so normal traffic never pays a Mongo round-trip.
    # ------------------------------------------------------------------
    _maintenance_cache = {"checked_at": 0.0, "config": None}

    def _maintenance_config():
        now = time.time()
        if _maintenance_cache["config"] is not None and now - _maintenance_cache["checked_at"] < 15:
            return _maintenance_cache["config"]
        cfg = None
        try:
            db = get_mongo_db()
            doc = db.platform_settings.find_one({"key": "maintenance_mode"}) if db is not None else None
            if doc and isinstance(doc.get("config"), dict):
                cfg = doc["config"]
        except Exception:
            cfg = None
        _maintenance_cache.update({"checked_at": now, "config": cfg})
        return cfg

    def _parse_maintenance_window(value):
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except Exception:
            return None

    @flask_app.before_request
    def enforce_maintenance_mode():
        if os.environ.get("TESTING") or os.environ.get("APP_ENV", "").strip().lower() in ("test", "testing"):
            return None
        path = request.path or ""
        if not path.startswith("/api/"):
            return None
        # Auth stays open so admins can sign in; the admin API stays open so
        # they can turn maintenance mode back off; health checks keep probing.
        if path.startswith(("/api/auth/", "/api/super-admin/", "/api/health")):
            return None
        cfg = _maintenance_config()
        if not isinstance(cfg, dict) or not cfg.get("enabled"):
            return None
        start = _parse_maintenance_window(cfg.get("scheduled_start"))
        end = _parse_maintenance_window(cfg.get("scheduled_end"))
        now = datetime.now(timezone.utc)
        if start and end and not (start <= now <= end):
            return None
        if cfg.get("allow_super_admin", True):
            try:
                claims, _err = _authenticate_request()
                user = None
                if claims:
                    user = resolve_user(claims.get("sub"))
                    if not user and claims.get("email"):
                        user = resolve_user(claims.get("email"))
                if user and str(user.get("role", "")).lower().strip() == "super_admin":
                    return None
            except Exception:
                pass
        res = jsonify({
            "success": False,
            "error": cfg.get("message") or "Progeni Atlas is under scheduled maintenance. Please retry shortly.",
            "maintenance": True,
        })
        res.status_code = 503
        res.headers["Retry-After"] = "300"
        return res

    if init_db and not os.environ.get("SKIP_DB_INIT"):
        init_mongo_db()

    from app.services.code_execution_service import ensure_sandbox_configured
    ensure_sandbox_configured()

    register_blueprints(flask_app)

    uploads_allow_public = os.environ.get("UPLOADS_ALLOW_PUBLIC", "false").lower() in (
        "1",
        "true",
        "yes",
    )

    @flask_app.route("/uploads/<path:filename>", methods=["GET"])
    def serve_uploads(filename: str):
        if not uploads_allow_public:
            claims, _ = _authenticate_request()
            user_id = claims.get("sub") if claims else None
            if filename.startswith("recordings/"):
                if not user_id:
                    return jsonify({"error": "Authentication required"}), 401
                session_id = os.path.splitext(os.path.basename(filename))[0]
                db = get_mongo_db()
                if db is not None:
                    sess = db.interview_sessions.find_one(
                        {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]},
                        {
                            "candidate_id": 1,
                            "recruiter_id": 1,
                            "candidate_email": 1,
                            "recruiter_email": 1,
                            "org_id": 1,
                        },
                    )
                    if sess:
                        sess_user = resolve_user(user_id)
                        if sess_user:
                            u_id = str(sess_user.get("id") or sess_user.get("_id") or "")
                            u_email = str(sess_user.get("email") or "").strip().lower()
                            u_role = str(sess_user.get("role", "")).lower()
                            u_org = str(sess_user.get("org_id") or "").strip()
                            allowed = (
                                u_role == "super_admin"
                                or str(sess.get("candidate_id") or "") == u_id
                                or str(sess.get("recruiter_id") or "") == u_id
                                or (u_email and str(sess.get("candidate_email") or "").strip().lower() == u_email)
                                or (u_email and str(sess.get("recruiter_email") or "").strip().lower() == u_email)
                                or (
                                    u_org
                                    and str(sess.get("org_id") or "").strip() == u_org
                                    and u_role in ("recruiter", "admin", "hr", "employer")
                                )
                            )
                            if allowed:
                                return send_from_directory(UPLOAD_DIR, filename)
                return jsonify({"error": "Recording not found or not accessible"}), 404

            if filename.startswith("resumes/"):
                if not user_id:
                    return jsonify({"error": "Authentication required"}), 401
                sess_user = resolve_user(user_id)
                u_id = str(sess_user.get("id") or sess_user.get("_id") or "") if sess_user else ""
                u_email = str(sess_user.get("email") or "").strip().lower() if sess_user else ""
                u_role = str(sess_user.get("role", "")).lower() if sess_user else ""
                basename = os.path.basename(filename)
                db = get_mongo_db()
                owned = False
                if sess_user and db is not None:
                    if u_role == "super_admin":
                        owned = True
                    else:
                        import re as _re

                        res_doc = db.candidate_resumes.find_one(
                            {"file_basename": basename},
                            {"candidate_id": 1, "candidate_email": 1},
                        )
                        if not res_doc:
                            # Legacy fallback for documents written before
                            # file_basename existed (unindexed suffix regex).
                            res_doc = db.candidate_resumes.find_one(
                                {"file_url": {"$regex": _re.escape(basename) + "$"}},
                                {"candidate_id": 1, "candidate_email": 1},
                            )
                        if res_doc:
                            owned = (
                                str(res_doc.get("candidate_id") or "") == u_id
                                or (u_email and str(res_doc.get("candidate_email") or "").strip().lower() == u_email)
                            )
                if not owned:
                    return jsonify({"error": "Not found or not accessible"}), 404
                return send_from_directory(UPLOAD_DIR, filename)

            if not user_id:
                return jsonify({"error": "Authentication required"}), 401
        return send_from_directory(UPLOAD_DIR, filename)

    @flask_app.errorhandler(404)
    def handle_not_found(_err):
        return jsonify({"error": "Resource not found", "status": 404}), 404

    @flask_app.errorhandler(500)
    def handle_internal_error(_err):
        return jsonify({"error": "Internal server error", "status": 500}), 500

    return flask_app
