"""Super-admin email template overrides with preview and test send."""
from __future__ import annotations

import traceback

from flask import g, jsonify, request

from core.admin_utils import audit_admin
from core.db import get_mongo_db
from core.email_templates import (
    OTP_PLACEHOLDERS,
    OTP_TEMPLATES,
    _dispatch_email,
    list_otp_templates,
    render_otp_template,
)
from core.security import require_super_admin
from core.template_registry import delete_override, save_override
from routes.super_admin.blueprint import super_admin_bp


def _actor() -> str:
    return str((getattr(g, "user", {}) or {}).get("email") or "")


def _preview_html(template_key: str) -> str:
    _subject, html = render_otp_template(template_key, otp_code="123456")
    return html


def _merged(template_key: str) -> dict:
    for tpl in list_otp_templates():
        if tpl["key"] == template_key:
            tpl["preview_html"] = _preview_html(template_key)
            return tpl
    return {}


@super_admin_bp.route("/api/super-admin/email-templates", methods=["GET"])
@require_super_admin
def super_admin_email_templates_list():
    try:
        templates = list_otp_templates()
        for tpl in templates:
            tpl["preview_html"] = _preview_html(tpl["key"])
        return jsonify({"success": True, "templates": templates}), 200
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return jsonify({"success": False, "error": "Could not load email templates"}), 500


@super_admin_bp.route("/api/super-admin/email-templates/<template_key>", methods=["PUT"])
@require_super_admin
def super_admin_email_template_save(template_key):
    db = get_mongo_db()
    try:
        if template_key not in OTP_TEMPLATES:
            return jsonify({"success": False, "error": "Unknown email template"}), 404
        data = request.get_json(silent=True) or {}
        subject = str(data.get("subject") or "").strip()
        html_body = str(data.get("html_body") or "").strip()
        if not subject or not html_body:
            return jsonify({"success": False, "error": "subject and html_body are required"}), 400
        before = _merged(template_key)
        save_override(
            template_key,
            subject=subject,
            html_body=html_body,
            allowed_placeholders=OTP_PLACEHOLDERS,
            actor=_actor(),
            db=db,
        )
        if db is not None:
            audit_admin(db, "email_template.update", "email_template", template_key, {
                "updated_by": _actor(),
                "previous_subject": before.get("subject"),
                "previous_html_body": before.get("html_body"),
                "previous_is_override": bool(before.get("is_override")),
            })
        return jsonify({"success": True, "template": _merged(template_key)}), 200
    except ValueError as exc:
        return jsonify({"success": False, "error": str(exc)}), 400
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return jsonify({"success": False, "error": "Could not save the email template"}), 500


@super_admin_bp.route("/api/super-admin/email-templates/<template_key>", methods=["DELETE"])
@require_super_admin
def super_admin_email_template_reset(template_key):
    db = get_mongo_db()
    try:
        if template_key not in OTP_TEMPLATES:
            return jsonify({"success": False, "error": "Unknown email template"}), 404
        before = _merged(template_key)
        delete_override(template_key, db=db)
        if db is not None:
            audit_admin(db, "email_template.reset", "email_template", template_key, {
                "updated_by": _actor(),
                "previous_subject": before.get("subject"),
                "previous_html_body": before.get("html_body"),
                "previous_is_override": bool(before.get("is_override")),
            })
        return jsonify({"success": True, "template": _merged(template_key)}), 200
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return jsonify({"success": False, "error": "Could not reset the email template"}), 500


@super_admin_bp.route("/api/super-admin/email-templates/<template_key>/test", methods=["POST"])
@require_super_admin
def super_admin_email_template_test(template_key):
    try:
        if template_key not in OTP_TEMPLATES:
            return jsonify({"success": False, "error": "Unknown email template"}), 404
        data = request.get_json(silent=True) or {}
        to_email = str(data.get("to_email") or "").strip()
        if not to_email:
            return jsonify({"success": False, "error": "to_email is required"}), 400
        subject, html = render_otp_template(template_key, otp_code="123456")
        ok, err = _dispatch_email(
            to_email=to_email,
            subject=f"[TEST] {subject}",
            html_body=html,
            label="Template test",
        )
        if not ok:
            return jsonify({"success": False, "error": err or "Test email failed"}), 502
        return jsonify({"success": True, "message": f"Test email sent to {to_email}."}), 200
    except Exception:  # noqa: BLE001
        traceback.print_exc()
        return jsonify({"success": False, "error": "Could not send the test email"}), 500
