"""Audit log rollback (compensating actions).

Audit rows themselves are immutable/hash-chained. "Rollback" creates a NEW
audited action that reverses a supported previous action; it never edits or
deletes the original audit row.
"""
from __future__ import annotations

import traceback
from datetime import datetime, timezone

from flask import g, jsonify

from core.admin_utils import active_super_admin_count, audit_admin, match_id, match_user
from core.db import get_mongo_db
from core.email_templates import OTP_PLACEHOLDERS, OTP_TEMPLATES
from core.feature_flags import get_flag, set_flag
from core.security import require_super_admin
from core.template_registry import delete_override, save_override
from routes.super_admin.blueprint import super_admin_bp

SUPPORTED = {
    "user.status_changed",
    "user.role_changed",
    "feature_flag.update",
    "email_template.update",
    "email_template.reset",
}


def _actor_email() -> str:
    return str((getattr(g, "user", {}) or {}).get("email") or "")


def _find_log(db, log_id: str) -> dict | None:
    return db.audit_logs.find_one(match_id(log_id, "id", "_id"))


def _rollback_user_status(db, log: dict) -> dict:
    detail = log.get("detail") or {}
    target_status = str(detail.get("from") or "").strip().lower()
    if not target_status:
        raise ValueError("This status change has no previous value to restore.")
    target = db.users.find_one(match_user(log.get("entity_id")))
    if not target:
        raise ValueError("Target user no longer exists.")
    actor = getattr(g, "user", None) or {}
    target_id = str(target.get("id") or target.get("_id"))
    actor_id = str(actor.get("id") or actor.get("_id") or "")
    if target_id and target_id == actor_id:
        raise ValueError("You cannot change your own account status.")
    old_status = str(target.get("status", "")).lower()
    if old_status in ("active", "1", "true") and target_status != "active":
        if str(target.get("role", "")).lower() == "super_admin" and active_super_admin_count(db, exclude_user_ids={target_id}) == 0:
            raise ValueError("Cannot suspend the last active super admin (platform lockout).")
    db.users.update_one(
        {"_id": target["_id"]},
        {"$set": {"status": target_status, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    audit_admin(db, "user.status_changed", "user", target_id, {
        "from": old_status,
        "to": target_status,
        "rolled_back_from_log": str(log.get("id") or log.get("_id")),
    })
    return {"status": target_status, "user_id": target_id}


def _rollback_user_role(db, log: dict) -> dict:
    detail = log.get("detail") or {}
    target_role = str(detail.get("from") or "").strip().lower()
    if not target_role:
        raise ValueError("This role change has no previous value to restore.")
    target = db.users.find_one(match_user(log.get("entity_id")))
    if not target:
        raise ValueError("Target user no longer exists.")
    actor = getattr(g, "user", None) or {}
    target_id = str(target.get("id") or target.get("_id"))
    actor_id = str(actor.get("id") or actor.get("_id") or "")
    if target_id and target_id == actor_id:
        raise ValueError("You cannot change your own role.")
    old_role = str(target.get("role", "")).lower()
    if old_role == "super_admin" and target_role != "super_admin":
        if active_super_admin_count(db, exclude_user_ids={target_id}) == 0:
            raise ValueError("Cannot demote the last active super admin (platform lockout).")
    db.users.update_one(
        {"_id": target["_id"]},
        {"$set": {"role": target_role, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    audit_admin(db, "user.role_changed", "user", target_id, {
        "from": old_role,
        "to": target_role,
        "rolled_back_from_log": str(log.get("id") or log.get("_id")),
    })
    return {"role": target_role, "user_id": target_id}


def _rollback_feature_flag(db, log: dict) -> dict:
    detail = log.get("detail") or {}
    flag_key = str(log.get("entity_id") or "").strip()
    if not flag_key:
        raise ValueError("Missing feature flag key on the audit entry.")
    previous = detail.get("previous_enabled")
    if previous is None:
        # Best-effort fallback for older entries that only recorded the new value.
        current = get_flag(flag_key, db=db)
        previous = not bool((current or {}).get("enabled"))
    flag = set_flag(flag_key, bool(previous), actor=_actor_email(), db=db)
    audit_admin(db, "feature_flag.update", "feature_flag", flag_key, {
        "enabled": flag["enabled"],
        "previous_enabled": detail.get("enabled"),
        "rolled_back_from_log": str(log.get("id") or log.get("_id")),
        "updated_by": _actor_email(),
    })
    return {"key": flag_key, "enabled": flag["enabled"]}


def _rollback_email_template(db, log: dict) -> dict:
    detail = log.get("detail") or {}
    template_key = str(log.get("entity_id") or "").strip()
    if template_key not in OTP_TEMPLATES:
        raise ValueError("Unknown email template.")
    prev_subject = detail.get("previous_subject")
    prev_body = detail.get("previous_html_body")
    prev_was_override = bool(detail.get("previous_is_override"))
    action = str(log.get("action") or "")

    if prev_subject and prev_body and (prev_was_override or action == "email_template.update"):
        save_override(
            template_key,
            subject=str(prev_subject),
            html_body=str(prev_body),
            allowed_placeholders=OTP_PLACEHOLDERS,
            actor=_actor_email(),
            db=db,
        )
        restored = "override"
    elif action == "email_template.reset" and not prev_was_override:
        # Resetting an already-default template is a no-op; keep default.
        delete_override(template_key, db=db)
        restored = "default"
    else:
        raise ValueError("This email template change does not have enough previous content to roll back safely.")

    audit_admin(db, "email_template.update" if restored == "override" else "email_template.reset", "email_template", template_key, {
        "rolled_back_from_log": str(log.get("id") or log.get("_id")),
        "updated_by": _actor_email(),
        "restored": restored,
    })
    return {"key": template_key, "restored": restored}


@super_admin_bp.route("/api/super-admin/audit-logs/<log_id>/rollback", methods=["POST"])
@require_super_admin
def super_admin_audit_log_rollback(log_id):
    db = get_mongo_db()
    if db is None:
        return jsonify({"success": False, "error": "Database unavailable"}), 503
    try:
        log = _find_log(db, log_id)
        if not log:
            return jsonify({"success": False, "error": "Audit log entry not found"}), 404

        action = str(log.get("action") or "")
        if action not in SUPPORTED:
            return jsonify({
                "success": False,
                "error": f"Rollback is not supported for '{action}'. Supported: {', '.join(sorted(SUPPORTED))}",
            }), 400

        if action == "user.status_changed":
            result = _rollback_user_status(db, log)
        elif action == "user.role_changed":
            result = _rollback_user_role(db, log)
        elif action == "feature_flag.update":
            result = _rollback_feature_flag(db, log)
        elif action in ("email_template.update", "email_template.reset"):
            result = _rollback_email_template(db, log)
        else:
            return jsonify({"success": False, "error": "Unsupported action"}), 400

        audit_admin(db, "audit.rollback", "audit_log", str(log.get("id") or log.get("_id")), {
            "target_action": action,
            "target_entity_type": log.get("entity_type"),
            "target_entity_id": log.get("entity_id"),
            "result": result,
        })
        return jsonify({"success": True, "rolled_back_action": action, "result": result}), 200
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return jsonify({"success": False, "error": "Could not roll back this audit action"}), 500
