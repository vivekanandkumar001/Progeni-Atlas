"""Maker-checker approval queue: review and decide privileged action requests."""
from __future__ import annotations

import traceback
from datetime import datetime, timezone

from flask import g, jsonify, request

from core.admin_utils import audit_admin
from core.db import get_mongo_db
from core.permissions import has_permission, permission_for_request
from core.security import require_super_admin
from routes.super_admin.blueprint import super_admin_bp


def _public(doc: dict) -> dict:
    clean = dict(doc)
    clean.pop("_id", None)
    try:
        expires = datetime.fromisoformat(str(clean.get("expires_at")))
        clean["isExpired"] = expires < datetime.now(timezone.utc)
    except (TypeError, ValueError):
        clean["isExpired"] = False
    return clean


@super_admin_bp.route("/api/super-admin/approvals", methods=["GET"])
@require_super_admin
def super_admin_approvals_list():
    """List maker-checker requests (newest first) with a pending counter."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        status = (request.args.get("status") or "all").strip().lower()
        query = {} if status in ("", "all") else {"status": status}
        docs = list(db.admin_approval_requests.find(query).sort("requested_at", -1).limit(200))
        pending = db.admin_approval_requests.count_documents({"status": "pending"})
        return jsonify({
            "success": True,
            "approvals": [_public(d) for d in docs],
            "pendingCount": pending,
            "currentUser": {
                "id": str((getattr(g, "user", None) or {}).get("id") or (getattr(g, "user", None) or {}).get("_id") or ""),
            },
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500


@super_admin_bp.route("/api/super-admin/approvals/<approval_id>/decision", methods=["POST"])
@require_super_admin
def super_admin_approvals_decide(approval_id):
    """Approve or reject a pending request. The requester cannot self-approve."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        doc = db.admin_approval_requests.find_one({"id": approval_id})
        if not doc:
            return jsonify({"success": False, "error": "Approval request not found"}), 404
        if doc.get("status") != "pending":
            return jsonify({"success": False, "error": f"Approval is already '{doc.get('status')}'"}), 409

        actor_user = getattr(g, "user", None) or {}
        actor_id = str(actor_user.get("id") or actor_user.get("_id") or "")
        if actor_id and actor_id == str(doc.get("requested_by") or ""):
            return jsonify({"success": False, "error": "You cannot approve your own request (four-eyes policy)"}), 403

        try:
            if datetime.fromisoformat(str(doc.get("expires_at"))) < datetime.now(timezone.utc):
                return jsonify({"success": False, "error": "Approval request has expired"}), 410
        except (TypeError, ValueError):
            pass

        data = request.get_json() or {}
        decision = str(data.get("decision") or "").strip().lower()
        if decision not in ("approve", "reject"):
            return jsonify({"success": False, "error": "decision must be 'approve' or 'reject'"}), 400
        note = str(data.get("note") or "").strip()[:500]

        # The approver must themselves hold the permission required by the action.
        required = permission_for_request(str(doc.get("path") or ""), str(doc.get("method") or "POST"))
        if required and not has_permission(db, actor_user, required):
            return jsonify({"success": False, "error": f"You do not hold '{required}' required by this action"}), 403

        new_status = "approved" if decision == "approve" else "rejected"
        now_iso = datetime.now(timezone.utc).isoformat()
        result = db.admin_approval_requests.update_one(
            {"id": approval_id, "status": "pending"},
            {
                "$set": {"status": new_status, "decided_at": now_iso},
                "$push": {"decisions": {
                    "by": actor_id,
                    "by_email": str(actor_user.get("email") or ""),
                    "decision": decision,
                    "note": note,
                    "at": now_iso,
                }},
            },
        )
        if result.matched_count == 0:
            return jsonify({"success": False, "error": "Approval was already decided"}), 409

        audit_admin(db, f"approval.{new_status}", "admin_approval", approval_id, {
            "action": doc.get("action"),
            "path": doc.get("path"),
            "note": note,
            "requested_by": doc.get("requested_by_email"),
        })
        return jsonify({
            "success": True,
            "status": new_status,
            "message": f"Request {new_status}." + (" The requester can now execute it." if new_status == "approved" else ""),
        }), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500
