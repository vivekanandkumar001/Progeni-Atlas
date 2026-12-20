from __future__ import annotations

import json
import os
import re
import time
import traceback
import uuid
from datetime import datetime, timezone, timedelta

from bson import ObjectId
from flask import request, jsonify, g, send_from_directory, Response

from core.http_utils import generic_500
from core.db import get_mongo_db
from core.security import _authenticate_request, resolve_user, require_auth, link_candidate_records_by_email
from core.context import get_current_candidate
from core.constants import BASE_DIR, UPLOAD_DIR, TECH_SKILLS_TAXONOMY
from core.wallet import get_demo_quota, get_user_wallet_balance
from app.interview.core.scoring import resolve_recommendation
from app.interview.session_helpers import derive_job_context, session_has_scored_answers
from core.catalog import (
    DRILL_CATALOG_COLLECTION, SKILL_CATALOG_COLLECTION,
    get_active_drill_by_id, get_active_drills,
    get_active_skill_names, _catalog_rows, _catalog_id,
)
from app.services.llm_service import LLMError, evaluate_answer
from routes.candidate.blueprint import candidate_bp




# =====================================================================
# PHASE 6 — CANDIDATE DATA-DELETION REQUEST (DPDP / GDPR Art. 17 / AIVIIA)
# Honoured within 30 days via the super-admin fulfill flow.
# =====================================================================

@candidate_bp.route("/api/candidate/data-deletion-request", methods=["POST"])
@require_auth
def candidate_data_deletion_request():
    """File a right-to-erasure request. No interview verdict exists here until fulfilment."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503

        user = getattr(g, "user", {}) or {}
        uid = str(user.get("id") or user.get("user_id") or "").strip()
        email = str(user.get("email") or "").strip().lower()
        if not uid or not email:
            return jsonify({"success": False, "error": "Account identity unavailable"}), 400

        data = request.get_json(silent=True) or {}
        reason = str(data.get("reason") or "").strip()[:500]
        req_id = f"ddr-{ObjectId()}"
        import datetime as _dt
        now = _dt.datetime.now(_dt.timezone.utc)
        db.candidate_data_deletion_requests.insert_one({
            "id": req_id,
            "user_id": uid,
            "email": email,
            "reason": reason,
            "status": "pending",
            "created_at": now.isoformat(),
            "updated_at": now.isoformat(),
        })
        try:
            from core.audit_chain import chain_append
            chain_append(db.audit_logs, {
                "action": "data_deletion.request",
                "user_id": uid,
                "user_email": email,
                "entity_type": "data_deletion_request",
                "entity_id": req_id,
                "detail": {"reason_provided": bool(reason)},
                "created_at": now,
            })
        except Exception:
            pass
        return jsonify({
            "success": True,
            "request_id": req_id,
            "message": "Deletion request received. Processing completes within 30 days; you will be notified.",
        }), 201
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@candidate_bp.route("/api/candidate/privacy/purge-data", methods=["POST"])
@require_auth
def candidate_privacy_purge_data():
    """
    Direct self-serve erasure of candidate biometric and interview recording data.
    Enforces compliance with DPDP Act 2023 Sec 12 and GDPR Art 17 Right to Erasure.
    """
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503

        user = getattr(g, "user", {}) or {}
        uid = str(user.get("id") or user.get("user_id") or user.get("_id") or "").strip()
        email = str(user.get("email") or "").strip().lower()
        if not uid:
            return jsonify({"success": False, "error": "Account identity unavailable"}), 400

        from app.services import recording_service
        or_clauses = [
            {"candidate_id": uid},
            {"candidateId": uid},
            {"user_id": uid},
            {"userId": uid},
        ]
        if email:
            or_clauses.extend([
                {"candidate_email": email},
                {"candidateEmail": email},
            ])
        query = {"$or": or_clauses}
        sessions = list(db.interview_sessions.find(query, {"_id": 1, "id": 1, "session_id": 1}))

        purged_videos = 0
        session_ids = []
        for s in sessions:
            sid = s.get("session_id") or s.get("id") or s.get("_id")
            if sid:
                sid_str = str(sid)
                session_ids.append(sid_str)
                res = recording_service.purge_session_recording(sid_str)
                if res.get("purged"):
                    purged_videos += 1

        proctoring_query = (
            {"$or": [{"candidate_id": uid}, {"session_id": {"$in": session_ids}}]}
            if session_ids else {"candidate_id": uid}
        )
        deleted_proctoring = db.proctoring_events.delete_many(proctoring_query).deleted_count
        deleted_resume = db.resume_vectors.delete_many({"candidate_id": uid}).deleted_count
        try:
            from core import vector_index
            vector_index.delete_resume_vectors(uid)
        except Exception:
            pass
        redacted_sessions = db.interview_sessions.update_many(
            query,
            {"$set": {
                "candidate_email": "[deleted-on-request]",
                "candidateEmail": "[deleted-on-request]",
                "candidate_name": "[deleted-on-request]",
                "candidateName": "[deleted-on-request]",
                "full_name": "[deleted-on-request]",
                "fullName": "[deleted-on-request]",
                "phone": "[deleted-on-request]",
                "candidate_phone": "[deleted-on-request]",
                "candidatePhone": "[deleted-on-request]",
                "resume_summary": "[deleted-on-request]",
                "whiteboard_snapshot": None,
                "recording_status": "purged_by_candidate",
                "playback_url": None,
                "recording_url": None,
                "history": [],
            }}
        ).modified_count

        import datetime as _dt
        now_iso = _dt.datetime.now(_dt.timezone.utc).isoformat()

        # Aptitude assessment data: redact identity + clear answers/telemetry,
        # delete exposure-ledger rows and funnel events (DPDP / GDPR erasure).
        aptitude_query = {"candidateId": uid}
        if email:
            aptitude_query = {"$or": [{"candidateId": uid}, {"candidateEmail": email}]}
        try:
            redacted_aptitude = db.aptitude_sessions.update_many(
                aptitude_query,
                {"$set": {
                    "candidateName": "[deleted-on-request]",
                    "candidateEmail": "[deleted-on-request]",
                    "answers": {},
                    "terminatedReason": None,
                    "telemetry": {
                        "tabSwitchCount": 0,
                        "fullscreenExitCount": 0,
                        "devtoolsOpenedCount": 0,
                        "copyPasteAttempts": 0,
                        "unfocusedSeconds": 0,
                        "violations": [],
                    },
                    "erasedAt": now_iso,
                }},
            ).modified_count
            db.aptitude_sessions.update_many(
                {**aptitude_query, "scorecard": {"$ne": None}},
                {"$set": {"scorecard.review": []}},
            )
            deleted_aptitude_usage = db.aptitude_question_usage.delete_many({"userId": uid}).deleted_count
            deleted_aptitude_events = db.aptitude_events.delete_many({"candidateId": uid}).deleted_count
        except Exception:
            redacted_aptitude = deleted_aptitude_usage = deleted_aptitude_events = 0

        db.candidate_data_deletion_requests.insert_one({
            "id": f"ddr-instant-{ObjectId()}",
            "user_id": uid,
            "email": email,
            "reason": "Direct candidate self-serve biometric & recording purge (DPDP Act 2023 / GDPR)",
            "status": "fulfilled",
            "fulfilled_at": now_iso,
            "deletion_report": {
                "proctoring_events": deleted_proctoring,
                "resume_vectors": deleted_resume,
                "recordings_purged": purged_videos,
                "sessions_redacted": redacted_sessions,
                "aptitude_sessions_redacted": redacted_aptitude,
                "aptitude_usage_rows_deleted": deleted_aptitude_usage,
                "aptitude_events_deleted": deleted_aptitude_events,
            },
            "created_at": now_iso,
            "updated_at": now_iso,
        })

        return jsonify({
            "success": True,
            "message": "All interview recordings, facial biometrics, aptitude attempt data and session logs have been permanently erased or anonymized.",
            "report": {
                "proctoring_events_deleted": deleted_proctoring,
                "resume_embeddings_deleted": deleted_resume,
                "video_recordings_deleted": purged_videos,
                "sessions_redacted": redacted_sessions,
                "aptitude_sessions_redacted": redacted_aptitude,
                "aptitude_usage_rows_deleted": deleted_aptitude_usage,
                "aptitude_events_deleted": deleted_aptitude_events,
            }
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


# =====================================================================
# PHASE 7 — CANDIDATE NET PROMOTER SCORE (NPS)
# One question. No gating, optional comment, no incentives.
# =====================================================================

@candidate_bp.route("/api/candidate/nps", methods=["POST"])
@require_auth
def candidate_nps():
    """Record the single post-interview NPS question (0-10 + optional comment)."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503

        user = getattr(g, "user", {}) or {}
        uid = str(user.get("id") or user.get("user_id") or "").strip()
        email = str(user.get("email") or "").strip().lower()
        if not uid:
            return jsonify({"success": False, "error": "Account identity unavailable"}), 400

        data = request.get_json(silent=True) or {}
        try:
            score = int(data.get("score"))
        except (TypeError, ValueError):
            return jsonify({"success": False, "error": "score must be an integer 0-10."}), 400
        if score < 0 or score > 10:
            return jsonify({"success": False, "error": "score must be an integer 0-10."}), 400

        comment = str(data.get("comment") or "").strip()[:600]
        session_id = str(data.get("session_id") or "").strip()[:64]
        now = datetime.now(timezone.utc)

        db.candidate_nps.insert_one({
            "user_id": uid,
            "email": email,
            "score": score,
            "comment": comment or None,
            "session_id": session_id or None,
            "created_at": now.isoformat(),
        })
        try:
            from core.audit_chain import chain_append
            chain_append(db.audit_logs, {
                "action": "candidate.nps",
                "user_id": uid,
                "user_email": email,
                "entity_type": "candidate_nps",
                "entity_id": session_id or uid,
                "detail": {"score": score},
                "created_at": now,
            })
        except Exception:
            pass
        return jsonify({"success": True, "message": "Thank you — your feedback shapes the product."}), 201
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500
