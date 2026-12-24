"""Super-admin feature flags and kill switches."""
from __future__ import annotations

import traceback

from flask import g, jsonify, request

from core.admin_utils import audit_admin
from core.db import get_mongo_db
from core.feature_flags import get_flag, list_flags, set_flag
from core.security import require_super_admin
from routes.super_admin.blueprint import super_admin_bp


@super_admin_bp.route("/api/super-admin/feature-flags", methods=["GET"])
@require_super_admin
def super_admin_feature_flags_list():
    try:
        return jsonify({"success": True, "flags": list_flags(get_mongo_db())}), 200
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return jsonify({"success": False, "error": "Could not load feature flags"}), 500


@super_admin_bp.route("/api/super-admin/feature-flags/<flag_name>", methods=["PUT"])
@require_super_admin
def super_admin_feature_flag_update(flag_name):
    db = get_mongo_db()
    try:
        data = request.get_json(silent=True) or {}
        if "enabled" not in data:
            return jsonify({"success": False, "error": "enabled (boolean) is required"}), 400
        actor = str((getattr(g, "user", {}) or {}).get("email") or "")
        previous = None
        try:
            previous = get_flag(flag_name, db=db)
        except Exception:  # noqa: BLE001
            previous = None
        flag = set_flag(flag_name, bool(data["enabled"]), actor=actor, db=db)
        if db is not None:
            audit_admin(db, "feature_flag.update", "feature_flag", flag["key"], {
                "enabled": flag["enabled"],
                "previous_enabled": bool(previous["enabled"]) if isinstance(previous, dict) else None,
                "updated_by": actor,
            })
        return jsonify({"success": True, "flag": flag}), 200
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return jsonify({"success": False, "error": "Could not update the feature flag"}), 500
