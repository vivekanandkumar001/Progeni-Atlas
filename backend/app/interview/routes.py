"""
Progeni Atlas â€” Interview Engine Blueprint
===========================================
Interactive interview sessions, question tree sequencing, scorecard synthesis,
speech/TTS audio generation, proctoring events, room data, report dossier, and code execution.
"""

import os

try:
    import resource as _resource
except ImportError:  # non-POSIX platform (Windows dev machines)
    _resource = None
import uuid
import re
import time
import json
import io
import subprocess
import sys
import tempfile
import shutil
import traceback
import logging
from datetime import datetime, timezone, timedelta
from typing import Any
from core.http_utils import generic_500
from flask import Blueprint, request, jsonify, g, send_file, Response

from core.db import get_mongo_db
from core.security import (
    _authenticate_request, resolve_user, require_auth, require_session_access, send_interview_completion_email_smtp
)
from core.context import get_current_candidate, get_current_recruiter
from core.constants import BASE_DIR
from app.interview.core.params import generate_dynamic_interview_parameters
from app.interview.core.persona import INTERVIEWER_NAME, INTERVIEWER_TITLE
from app.interview.core.scoring import (
    compute_recommendation,
    extract_human_recommendation_override,
    resolve_recommendation,
)
from core.wallet import get_demo_quota, get_user_wallet_balance, get_wallet_rate, settle_interview_billing_completion
from app.services.code_execution_service import (
    execute_sandbox_code,
    validate_code_security,
    _build_marked_exec_code,
)

from app.interview.blueprint import interview_bp
logger = logging.getLogger("progeni_atlas.interview_routes")

# Stage 1 of the routes split; re-exported so callers keep importing routes.
from app.interview.session_helpers import (  # noqa: E402,F401
    _find_replayed_answer,
    _resolve_answer_idempotency_key,
    _is_no_answer_text,
    _compute_zero_turns,
    _map_history_turn_reviews,
    is_terminal_session,
    terminal_session_error,
    _turn_deadline_exceeded,
    _requested_question_mismatch,
    record_terminal_lobby_closure,
    _clean_context_value,
    _role_from_text,
    _interview_date_iso,
    derive_job_context,
    _candidate_session_summary,
    _candidate_scorecard_payload,
    _caller_is_internal,
    _turn_has_scored_answer,
    session_has_scored_answers,
    _scored_history_turns,
    _candidate_evidence_snippet,
    _drop_no_answer_evidence,
    _rollout_bucket,
    _voice_agent_enabled,
    legacy_room_enabled,
)

# Stage 2 of the routes split; re-exported so callers keep importing routes.
from app.interview.services.contract import (  # noqa: E402,F401
    build_interview_contract,
    get_session_questions_data,
)
from app.interview.services.questions import (  # noqa: E402,F401
    generate_dynamic_session_questions,
    synthesize_conversational_next_question,
)
from app.interview.services.scorecard import generate_dynamic_scorecard  # noqa: E402,F401

@interview_bp.route("/api/evaluator/dynamic-parameters", methods=["POST"])
@require_auth
def api_generate_dynamic_parameters():
    """
    Dynamic Interview Parameter Generator Endpoint.
    Accepts job_description, resume_text (optional), interview_type (optional).
    Returns JSON strictly following prompt schema.
    """
    try:
        data = request.get_json() or {}
        jd = data.get("job_description") or data.get("jobDescription", "")
        resume = data.get("resume_text") or data.get("resumeText", "")
        itype = data.get("interview_type") or data.get("interviewType", "technical")

        if not jd:
            return jsonify({"error": "job_description text is required."}), 400

        result = generate_dynamic_interview_parameters(jd, resume, itype)
        return jsonify(result), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500




@interview_bp.route("/api/v1/interview-sessions/<session_id>", methods=["GET"])
@require_auth
def get_interview_session(session_id):
    """Fetch interview session details by ID - authenticated access only."""
    try:
        db = get_mongo_db()
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401

        user_id = str(user.get("id") or user.get("_id"))

        session_meta = db.interview_sessions.find_one({"$or": [{"id": session_id}, {"_id": session_id}]})
        if not session_meta:
            return jsonify({"error": "Interview session not found", "status": 404}), 404

        # Verify access: candidate owns session, recruiter owns/belongs to org, super_admin has platform access
        role = str(user.get("role", "")).lower()
        caller_org = str(user.get("org_id") or user.get("orgId") or "").strip()
        sess_org = str(session_meta.get("org_id") or session_meta.get("orgId") or "").strip()
        if role != "super_admin":
            cand_id = str(session_meta.get("candidate_id") or session_meta.get("userId") or "")
            rec_id = str(session_meta.get("recruiter_id") or "")
            cand_email = str(session_meta.get("candidate_email") or "").lower()
            caller_email = str(user.get("email") or "").lower()
            is_org_staff = role in ("recruiter", "admin", "org_admin", "hr") and caller_org and sess_org and caller_org == sess_org
            if not is_org_staff and user_id != cand_id and user_id != rec_id and (not caller_email or caller_email != cand_email):
                return jsonify({"error": "Unauthorized: Access to this interview session is restricted", "status": 403}), 403

        if "_id" in session_meta and not isinstance(session_meta["_id"], str):
            session_meta["_id"] = str(session_meta["_id"])

        # Candidates only need display metadata for their own report. Returning
        # the raw document leaked internal ids, proctoring events and stale
        # AI-generated recommendations (e.g. 90/100 with REJECT).
        if role not in ("admin", "org_admin", "super_admin", "recruiter", "hr"):
            return jsonify(_candidate_session_summary(session_meta)), 200

        return jsonify(session_meta), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500












@interview_bp.route("/api/v1/interview-sessions/<session_id>/questions", methods=["GET"])
@require_session_access
def get_interview_session_questions(session_id):
    """Fetch session questions with candidate's actual answers, scores, and feedback."""
    try:
        db = get_mongo_db()
        session_doc = getattr(g, "session_document", None)
        if session_doc is None and db is not None:
            session_doc = db.interview_sessions.find_one({"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]})

        questions = get_session_questions_data(session_id, request)
        history = (session_doc and session_doc.get("history")) or []

        # Merge actual candidate response and turn scores into each question
        for q in questions:
            t_idx = q.get("turn_index")
            matching_h = next((h for h in history if h.get("turn_index") == t_idx), None)
            if matching_h:
                candidate_ans = matching_h.get("answer")
                scores = matching_h.get("scores") or {}
                r = scores.get("relevance")
                d = scores.get("depth")
                c = scores.get("correctness")

                avg_turn_score = None
                if r is not None and d is not None and c is not None:
                    avg_turn_score = round((float(r) + float(d) + float(c)) / 3.0, 1)

                q["candidate_answer"] = candidate_ans
                q["score"] = avg_turn_score
                q["max_score"] = 10
                q["score_percentage"] = round(avg_turn_score * 10, 1) if avg_turn_score is not None else None
                q["scores"] = scores
                q["parameter_scores"] = [
                    {
                        "name": "Relevance",
                        "score": r,
                        "max_score": 10,
                        "percentage": round(float(r) * 10, 1) if r is not None else None,
                        "description": "Prompt alignment and directness"
                    },
                    {
                        "name": "Technical Depth",
                        "score": d,
                        "max_score": 10,
                        "percentage": round(float(d) * 10, 1) if d is not None else None,
                        "description": "Architectural and implementation depth"
                    },
                    {
                        "name": "Correctness & Accuracy",
                        "score": c,
                        "max_score": 10,
                        "percentage": round(float(c) * 10, 1) if c is not None else None,
                        "description": "Technical rigor and syntax correctness"
                    }
                ]
                q["evaluator_feedback"] = matching_h.get("evaluator_feedback") or matching_h.get("interviewer_response")
                q["missing_concepts"] = matching_h.get("missing_concepts") or []

        return jsonify(questions), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify([]), 200


@interview_bp.route("/api/v1/interview-sessions/<session_id>/scorecard", methods=["GET"])
@require_session_access
def get_interview_session_scorecard(session_id):
    """Fetch dynamic evaluation scorecard and competency pillars for a completed session."""
    try:
        # @require_session_access already loaded and ownership-checked this doc.
        session_doc = getattr(g, "session_document", None)
        if session_doc is None:
            db = get_mongo_db()
            if db is not None:
                session_doc = db.interview_sessions.find_one({"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]})

        sc = generate_dynamic_scorecard(session_id, session_doc, request)
        if not _caller_is_internal():
            sc = _candidate_scorecard_payload(sc)
        return jsonify(sc), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


# ------------------------------------------------------------------------------
# CANDIDATE PRE-FLIGHT LOBBY ENDPOINTS
# ------------------------------------------------------------------------------

@interview_bp.route("/api/v1/interview-sessions/<session_id>/lobby-info", methods=["GET"])
@require_session_access
def get_interview_lobby_info(session_id):
    """Fetch session metadata, job role, company name, resume highlights & evaluation rubrics."""
    try:
        session_meta = None
        db = get_mongo_db()
        if db is not None:
            try:
                session_meta = db.interview_sessions.find_one({"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]})
                if not session_meta:
                    return jsonify({"error": "Interview session not found", "status": 404}), 404
                if is_terminal_session(session_meta):
                    record_terminal_lobby_closure(db, session_id, session_meta)
                    return jsonify(terminal_session_error(session_meta)), 409
            except Exception as mongo_err:
                print(f"[Lobby Info] MongoDB query warning: {mongo_err}")

        user, resume_doc, skills = get_current_candidate(request)
        user = user if isinstance(user, dict) else {}

        # Lobby metadata comes from the same session/config derivation used by
        # the report — never from hardcoded employer/duration/date values.
        job_context = derive_job_context(session_meta)
        job_role = job_context["roleTitle"]
        company_name = job_context["companyName"]
        duration_minutes = job_context["durationMinutes"]
        session = session_meta if isinstance(session_meta, dict) else {}
        scheduled_at = (
            session.get("scheduled_at")
            or session.get("scheduled_time")
            or job_context["interviewDate"]
        )
        quota = get_demo_quota(user, db)
        candidate_user_id = str(user.get("id") or user.get("_id") or "")
        wallet_balance = get_user_wallet_balance(candidate_user_id) if candidate_user_id else 0.0
        candidate_name = (session_meta and (session_meta.get("candidate_name") or session_meta.get("full_name"))) or (user and (user.get("full_name") or user.get("name"))) or "Candidate"
        has_real_resume = bool(resume_doc)
        resume_file_name = (resume_doc and resume_doc.get("file_name")) or None

        # Build dynamic discussion anchors from parsed resume text. Fallback
        # copy is explicitly derived from listed skills — never fabricated
        # experience claims presented as resume evidence.
        highlights = []
        highlights_source = "resume"
        if resume_doc and resume_doc.get("parsed_text"):
            raw_lines = [l.strip() for l in resume_doc.get("parsed_text").split("\n") if len(l.strip()) > 30 and len(l.strip()) < 140]
            for l in raw_lines:
                if any(term in l.lower() for term in ["experience", "developed", "built", "designed", "engineered", "implemented"]):
                    highlights.append(l)
                    if len(highlights) >= 4:
                        break

        if not highlights:
            highlights_source = "profile-skills" if skills else "unavailable"
            if skills:
                highlights.append(
                    "Listed skills available for discussion: " + ", ".join(skills[:6]) + "."
                )
            highlights.append(
                "The interviewer will tailor questions to the role requirements and your listed profile."
            )

        # Dynamic rubric based on candidate's core skills
        rubric = [
            f"{skills[0]} Architecture & Systems Design" if len(skills) > 0 else "System & Software Architecture",
            f"{skills[1]} Implementation & Problem Solving" if len(skills) > 1 else "Algorithmic Problem Solving",
            "Code Quality, Testing & Modularity",
            "Behavioral Dynamics & Technical Articulation"
        ]

        return jsonify({
            "sessionId": session_id,
            "candidateName": candidate_name,
            "avatarUrl": (user or {}).get("avatar_url") or None,
            "jobRole": job_role,
            "companyName": company_name,
            "durationMinutes": duration_minutes,
            "scheduledAt": scheduled_at,
            "hasResume": has_real_resume,
            "resumeFileName": resume_file_name,
            "resumeStatus": "PARSED" if has_real_resume else "NONE",
            "resumeKeyHighlights": highlights,
            "resumeHighlightsSource": highlights_source,
            "evaluationRubricOverview": rubric,
            "billing": {
                # A free demo never charges the wallet; once the lifetime
                # allowance is exhausted the session is charged at the
                # canonical rate, so the lobby can gate a zero balance.
                "chargingEnabled": quota["remaining"] <= 0,
                "ratePerMinuteCredits": get_wallet_rate()["creditsPerMinute"],
                "isDemoEligible": quota["remaining"] > 0,
                "freeDemosTotal": quota["totalAllowed"],
                "freeDemosUsed": quota["completed"],
                "freeDemosRemaining": quota["remaining"],
                "candidateWalletBalance": wallet_balance,
                "billingNotice": (
                    "Free demo quota available."
                    if quota["remaining"] > 0
                    else "No free demos remaining; wallet credits apply."
                ),
            }
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@interview_bp.route("/api/v1/interview-sessions/<session_id>/lobby-check", methods=["POST"])
@require_session_access
def log_lobby_preflight_check(session_id):
    """Log hardware readiness check before candidate enters live interview room."""
    try:
        data = request.get_json() or {}
        user = getattr(g, "user", None) or {}
        cand_email = (user.get("email") or "").strip().lower()

        db = get_mongo_db()
        if db is not None:
            session_meta = db.interview_sessions.find_one({"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]})
            if session_meta and is_terminal_session(session_meta):
                record_terminal_lobby_closure(db, session_id, session_meta)
                return jsonify(terminal_session_error(session_meta)), 409

        doc = {
            "sessionId": session_id,
            "candidateEmail": cand_email,
            "cameraVerified": bool(data.get("cameraVerified", False)),
            "micVerified": bool(data.get("micVerified", False)),
            "speakerVerified": bool(data.get("speakerVerified", False)),
            "latencyMs": data.get("latencyMs"),
            "jitterMs": data.get("jitterMs"),
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

        if db is not None:
            try:
                db.lobby_checks.insert_one(doc)
            except Exception as mongo_err:
                logger.warning(f"[Lobby Check] MongoDB log warning: {mongo_err}")

        return jsonify({
            "success": True,
            "sessionId": session_id,
            "readyToEnter": True,
            "roomUrl": f"/candidate/interview/{session_id}/room-agent"
        }), 200
    except Exception:
        return jsonify({"error": "An unexpected error occurred"}), 500


@interview_bp.route("/api/v1/interview-sessions/<session_id>/lobby-checkin", methods=["POST"])
@require_session_access
def log_lobby_checkin(session_id):
    """
    Candidate Pre-Flight Checkin Endpoint:
    1. Logs diagnostic metrics in MongoDB HardwareDiagnostic collection.
    2. Updates session status in PostgreSQL / MongoDB.
    3. Returns { success: true, roomToken: "jwt_webrtc_room_token", targetUrl: "/candidate/interview/:id/room" }.
    """
    try:
        data = request.get_json() or {}
        diag = data.get("hardwareDiagnostic", {})

        # Hard consent gate — the lobby checkbox is mandatory; the API enforces it too.
        consent_given = bool(data.get("consentGiven") or data.get("consent_given"))
        if not consent_given:
            return jsonify({
                "success": False,
                "error": "Explicit AI-interviewer disclosure and recording consent are required before entering the room.",
                "error_code": "CONSENT_REQUIRED",
            }), 400
        consent_version = str(data.get("consentVersion") or data.get("consent_version") or "1.0-lobby-checklist")[:64]
        consent_doc = {
            "consent_given_at": datetime.now(timezone.utc).isoformat(),
            "consent_version": consent_version,
            "ai_interview_acknowledged": True,
            "record_acknowledged": True,
            "consent_user_agent": request.headers.get("User-Agent", "")[:250],
        }

        camera_ok = bool(diag.get("cameraPassed", False))
        microphone_ok = bool(diag.get("microphonePassed", False))
        media_ready = camera_ok and microphone_ok
        media_reason = "" if media_ready else (
            "camera_missing" if not camera_ok else "microphone_missing"
        )

        # One interviewer: media preflight feeds the same experience gate. The
        # default is advisory; EXPERIENCE_GATE_ENFORCE=block makes it fatal.
        enforce_mode = (os.environ.get("EXPERIENCE_GATE_ENFORCE") or "warn").strip().lower()
        if enforce_mode == "block" and not media_ready:
            return jsonify({
                "success": False,
                "error": "Camera and microphone are required for this video interview. Fix your media setup and retry.",
                "error_code": "EXPERIENCE_GATE_BLOCKED",
                "blockedBy": ["media"],
            }), 409

        user = getattr(g, "user", None) or {}
        cand_email = (user.get("email") or "").strip().lower()

        doc = {
            "sessionId": session_id,
            "candidateEmail": cand_email,
            "cameraPassed": bool(diag.get("cameraPassed", False)),
            "microphonePassed": bool(diag.get("microphonePassed", False)),
            "speakerPassed": bool(diag.get("speakerPassed", False)),
            "consent_given_at": consent_doc["consent_given_at"],
            "consent_version": consent_version,
            "latencyMs": diag.get("latencyMs"),
            "jitterMs": diag.get("jitterMs"),
            "selectedAudioDevice": diag.get("selectedAudioDevice"),
            "selectedVideoDevice": diag.get("selectedVideoDevice"),
            "mediaSource": "local",
            "checkedInAt": datetime.now(timezone.utc).isoformat()
        }

        db = get_mongo_db()
        if db is not None:
            session_meta = db.interview_sessions.find_one({"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]})
            if session_meta and is_terminal_session(session_meta):
                record_terminal_lobby_closure(db, session_id, session_meta)
                return jsonify(terminal_session_error(session_meta)), 409
            # Check balance for practice / mock sessions: candidate cannot enter practice room if balance <= 0
            # and no free demo is left. A demo does not need wallet credits.
            sess_meta = session_meta
            if sess_meta and (sess_meta.get("session_type") in ("mock", "practice") or (sess_meta.get("config") or {}).get("is_practice")):
                c_id = sess_meta.get("candidate_id") or (user and str(user.get("id") or user.get("_id")))
                if c_id and get_user_wallet_balance(c_id) <= 0 and get_demo_quota(user, db)["remaining"] <= 0:
                    return jsonify({
                        "success": False,
                        "error": "Insufficient wallet balance. Your balance is 0 credits. You cannot go for practice interview with zero balance. Please recharge your wallet.",
                        "error_code": "INSUFFICIENT_CREDITS",
                        "availableCredits": 0.0
                    }), 402

            try:
                db.HardwareDiagnostic.insert_one(doc)
            except Exception as mongo_err:
                print(f"[HardwareDiagnostic] MongoDB log warning: {mongo_err}")

            try:
                from core.experience import Capability, CapabilityStatus, record_capability_event

                record_capability_event(
                    db, session_id, Capability.MEDIA,
                    CapabilityStatus.HEALTHY if media_ready else CapabilityStatus.DEGRADED,
                    media_reason or "lobby_preflight_passed",
                    source="lobby_checkin",
                )
            except Exception:
                pass

            try:
                db.interview_sessions.update_one(
                    {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]},
                    # The interview clock starts when the room actually connects
                    # (audio-token), not while the candidate is still reading the
                    # lobby. Check-in only records consent.
                    {"$set": {"status": "in_progress", "checked_in_at": datetime.now(timezone.utc).isoformat(), **consent_doc}},
                    upsert=False
                )
            except Exception as mongo_err:
                logger.warning(f"[Lobby Checkin] MongoDB update warning: {mongo_err}")

        return jsonify({
            "success": True,
            "roomToken": None,
            "targetUrl": f"/candidate/interview/{session_id}/room-agent"
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


# ------------------------------------------------------------------------------
# LIVE AI INTERVIEW ROOM & SESSION LIFECYCLE ENDPOINTS
# ------------------------------------------------------------------------------

@interview_bp.route("/api/v1/interview-sessions/<session_id>/candidate-media-token", methods=["POST"])
@require_session_access
def get_candidate_media_token(session_id):
    """Provide LiveKit WebRTC credentials or signal local mock mode cleanly."""
    try:
        db = get_mongo_db()
        if db is not None:
            session_meta = db.interview_sessions.find_one({"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]})
            terminal_error = terminal_session_error(session_meta)
            if terminal_error:
                return jsonify(terminal_error), 409

        livekit_enabled = os.environ.get("LIVEKIT_ENABLED", "true").strip().lower() not in ("false", "0", "off", "disable", "no")
        livekit_url = (os.environ.get("LIVEKIT_URL") or "").strip()
        livekit_api_key = (os.environ.get("LIVEKIT_API_KEY") or "").strip()
        livekit_secret = (os.environ.get("LIVEKIT_API_SECRET") or "").strip()

        is_placeholder = any(
            ph in livekit_api_key.lower() or ph in livekit_secret.lower()
            for ph in ("placeholder", "your-api-key", "your-secret", "sk-proj-your", "none")
        )

        if livekit_enabled and livekit_url and livekit_api_key and livekit_secret and not is_placeholder:
            try:
                from livekit import api as lk_api
                room_name = f"interview-{session_id}"
                token = lk_api.AccessToken(livekit_api_key, livekit_secret) \
                    .with_identity(f"cand-{session_id[:8]}") \
                    .with_name("Candidate") \
                    .with_grants(lk_api.VideoGrants(
                        room_join=True,
                        room=room_name,
                        can_publish=True,
                        can_subscribe=True,
                    )).to_jwt()
                return jsonify({
                    "success": True,
                    "livekitUrl": livekit_url,
                    "jwt": token,
                    "room": room_name,
                    "status": "connected"
                }), 200
            except Exception as lk_err:
                print(f"[LiveKit] Token generation fallback: {lk_err}")

        # In local/practice mode, LiveKit is optional. null values signal
        # MediaSourceProvider to cleanly bind local camera and microphone.
        return jsonify({
            "success": True,
            "livekitUrl": None,
            "jwt": None,
            "status": "local_mock_mode"
        }), 200
    except Exception as e:
        return jsonify({"error": "An unexpected error occurred"}), 500


@interview_bp.route("/api/interview/<session_id>/audio-token", methods=["POST"])
@require_session_access
def interview_audio_token_route(session_id):
    """Mint a short-lived, single-use token for the realtime agent audio socket.

    The long-lived JWT never goes into a WebSocket URL. This token is bound to
    the session, expires quickly and its jti is consumed once by the agent.
    """
    try:
        secret = (os.environ.get("AGENT_AUDIO_TOKEN_SECRET") or "").strip()
        if not secret:
            return jsonify({
                "error": "Realtime agent is not configured.",
                "error_code": "agent_not_configured",
            }), 503
        claims, _ = _authenticate_request()
        subject = str((claims or {}).get("sub") or "")
        try:
            ttl = int(os.environ.get("AGENT_AUDIO_TOKEN_TTL_SECONDS", "60") or 60)
        except ValueError:
            ttl = 60
        from agent_runtime.auth import mint_audio_token

        # First real connection to the interview agent starts the clock. The
        # lobby check-in no longer does, so reading the briefing costs nothing.
        db = get_mongo_db()
        if db is not None:
            session_query = {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]}
            session_doc = db.interview_sessions.find_one(session_query, {"started_at": 1}) or {}
            if not session_doc.get("started_at"):
                now_iso = datetime.now(timezone.utc).isoformat()
                db.interview_sessions.update_one(
                    {"_id": session_doc["_id"]} if session_doc.get("_id") else session_query,
                    {"$set": {"started_at": now_iso, "turn_started_at": now_iso}},
                )

        token, expires_at = mint_audio_token(
            secret, session_id=session_id, subject=subject, ttl_seconds=ttl
        )
        return jsonify({
            "success": True,
            "token": token,
            "expires_at": expires_at,
            "ws_url": (os.environ.get("AGENT_WS_URL") or "").strip(),
        }), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@interview_bp.route("/api/interview/<session_id>/state", methods=["GET"])
@require_session_access
def get_interview_state_route(session_id):
    """Server-authoritative interview contract state."""
    try:
        db = get_mongo_db()
        session_doc = getattr(g, "session_document", None)
        if session_doc is None and db is not None:
            session_doc = db.interview_sessions.find_one({"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]})

        current_turn = (session_doc and session_doc.get("turn_index")) or 1
        current_state = (session_doc and session_doc.get("state")) or "QUESTION_READY"

        contract = build_interview_contract(session_id, session_doc, current_turn, current_state)
        return jsonify(contract), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@interview_bp.route("/api/interview/<session_id>/autonomy", methods=["GET"])
@require_session_access
def interview_autonomy_route(session_id):
    """Autonomy Quotient (AQ) — recruiter/super-admin only. Deterministic, no LLM.

    Signals for the recruiter/dashboard; never rendered as a candidate-facing verdict.
    """
    try:
        claims, _ = _authenticate_request()
        role = str((claims or {}).get("role", "")).lower() if claims else ""
        if role not in ("recruiter", "admin", "org_admin", "super_admin", "hr"):
            return jsonify({"error": "Recruiter access required"}), 403

        db = get_mongo_db()
        session_doc = getattr(g, "session_document", None)
        if session_doc is None and db is not None:
            session_doc = db.interview_sessions.find_one({"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]})
        if not session_doc:
            return jsonify({"error": "Interview session not found"}), 404

        from core.autonomy import compute_autonomy_signals

        probe_counts = (session_doc.get("probe_counts") or {})
        probes_applied = sum(int(v or 0) for v in probe_counts.values()) if isinstance(probe_counts, dict) else 0
        history = list(session_doc.get("history") or [])
        report = compute_autonomy_signals(history, probe_count=probes_applied)
        return jsonify({"success": True, "session_id": session_id, "report": report}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@interview_bp.route("/api/interview/<session_id>/preflight", methods=["POST"])
@require_session_access
def interview_preflight_route(session_id):
    """Candidate hardware & proctoring preflight verification."""
    try:
        data = request.get_json(silent=True) or {}
        report = data.get("report", {})

        db = get_mongo_db()
        session_doc = None
        if db is not None:
            session_query = {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]}
            session_doc = db.interview_sessions.find_one(session_query)
            if not session_doc:
                return jsonify({"error": "Interview session not found. Please launch session from your dashboard."}), 404

            # Caller already passed @require_session_access; verify fresh DB role or ownership
            caller = getattr(g, "user", None) or {}
            if caller:
                caller_id = str(caller.get("id") or caller.get("_id") or "")
                caller_role = str(caller.get("role") or "").lower()
                caller_org = str(caller.get("org_id") or caller.get("orgId") or "").strip()
                sess_org = str(session_doc.get("org_id") or session_doc.get("orgId") or "").strip()
                cand_id = str(session_doc.get("candidate_id") or session_doc.get("userId") or "")
                rec_id = str(session_doc.get("recruiter_id") or "")
                cand_em = str(session_doc.get("candidate_email") or "").lower()
                caller_em = str(caller.get("email") or "").lower()
                is_org_staff = caller_role in ("admin", "org_admin", "recruiter", "hr") and caller_org and sess_org and caller_org == sess_org
                if caller_role != "super_admin" and not is_org_staff and caller_id != rec_id:
                    if cand_id and cand_id != caller_id and cand_em != caller_em:
                        return jsonify({"error": "Unauthorized: Session does not belong to your account"}), 403

            db.interview_sessions.update_one(
                session_query,
                {"$set": {
                    "id": session_id,
                    "session_id": session_id,
                    "state": "MEDIA_READY",
                    "preflight_report": report,
                    "preflight_completed_at": datetime.now(timezone.utc).isoformat()
                }}
            )

        contract = build_interview_contract(session_id, session_doc, 1, "MEDIA_READY")
        return jsonify(contract), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@interview_bp.route("/api/interview/<session_id>/start", methods=["POST"])
@require_session_access
def interview_start_route(session_id):
    """Initialize interview questions and begin first turn."""
    try:
        now_iso = datetime.now(timezone.utc).isoformat()
        db = get_mongo_db()
        session_doc = None
        if db is not None:
            session_query = {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]}
            session_doc = db.interview_sessions.find_one(session_query)
            if not session_doc:
                return jsonify({"error": "Interview session not found. Please launch session from your dashboard."}), 404

            # Caller already passed @require_session_access; verify fresh DB role or ownership
            caller = getattr(g, "user", None) or {}
            if caller:
                caller_id = str(caller.get("id") or caller.get("_id") or "")
                caller_role = str(caller.get("role") or "").lower()
                caller_org = str(caller.get("org_id") or caller.get("orgId") or "").strip()
                sess_org = str(session_doc.get("org_id") or session_doc.get("orgId") or "").strip()
                cand_id = str(session_doc.get("candidate_id") or session_doc.get("userId") or "")
                rec_id = str(session_doc.get("recruiter_id") or "")
                cand_em = str(session_doc.get("candidate_email") or "").lower()
                caller_em = str(caller.get("email") or "").lower()
                is_org_staff = caller_role in ("admin", "org_admin", "recruiter", "hr") and caller_org and sess_org and caller_org == sess_org
                if caller_role != "super_admin" and not is_org_staff and caller_id != rec_id:
                    if cand_id and cand_id != caller_id and cand_em != caller_em:
                        return jsonify({"error": "Unauthorized: Session does not belong to your account"}), 403

            # A finished interview must never be re-entered/reset to in_progress.
            terminal_error = terminal_session_error(session_doc)
            if terminal_error:
                return jsonify(terminal_error), 409

            try:
                import app.interview.core.arc as _arc
                _start_level = _arc.starting_level((session_doc.get("config") or {}).get("experience_level"))
            except Exception:
                _start_level = 2
            db.interview_sessions.update_one(
                session_query,
                {"$set": {
                    "id": session_id,
                    "session_id": session_id,
                    "status": "in_progress",
                    "state": "QUESTION_READY",
                    "started_at": now_iso,
                    "turn_index": 1,
                    "turn_started_at": now_iso,
                    "question_duration_seconds": 120,
                    "answered_turns": 0,
                    "pending_probe": None,
                    "probe_counts": {},
                    "clarification_counts": {},
                    "difficulty_level": _start_level,
                }}
            )
            session_doc = db.interview_sessions.find_one(session_query)

        contract = build_interview_contract(session_id, session_doc, 1, "QUESTION_READY")
        return jsonify(contract), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500




@interview_bp.route("/api/interview/<session_id>/answer", methods=["POST"])
@require_session_access
def interview_answer_route(session_id):
    """Legacy turn-based submission endpoint (retired when /room-agent is canonical)."""
    if not legacy_room_enabled():
        return jsonify({
            "error": "Legacy turn-based interview room has been retired. Use /room-agent.",
            "error_code": "LEGACY_ROOM_RETIRED",
            "targetUrl": f"/candidate/interview/{session_id}/room-agent",
        }), 410
    try:
        from app.interview import policy as interviewer_policy

        _turn_started_perf = time.perf_counter()
        data = request.get_json(silent=True) or {}
        candidate_answer = (data.get("answer") or data.get("partial_answer") or "").strip()
        candidate_code = (data.get("code") or "").strip()
        code_language = (data.get("code_language") or "python").strip()
        telemetry = data.get("telemetry") or {}
        client_events = data.get("client_events")
        if not isinstance(client_events, list):
            client_events = []
        # Bounded, typed-only snapshot: the client timeline is diagnostic, not
        # product state, and must never bloat the session document.
        client_events = [e for e in client_events[:100] if isinstance(e, dict)]
        if not candidate_answer:
            candidate_answer = "No response provided within the allotted question time limit."

        db = get_mongo_db()
        session_doc = getattr(g, "session_document", None)
        if session_doc is None and db is not None:
            session_doc = db.interview_sessions.find_one({"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]})
        try:
            from app.services import llm_service as _llm_ctx
            _llm_ctx.set_session_context(
                session_id=session_id,
                organization_id=(session_doc or {}).get("org_id") or (session_doc or {}).get("organization_id"),
                user_id=(session_doc or {}).get("candidate_id"),
            )
        except Exception as exc:
            logger.debug("interview_answer_route: set_session_context failed: %s", exc)

        questions = get_session_questions_data(session_id, request)
        if not questions:
            return jsonify({"error": "No interview questions are available for this session."}), 409
        total_turns = len(questions)

        current_turn = int((session_doc and session_doc.get("turn_index")) or 1)
        current_turn = max(1, min(current_turn, total_turns))
        core_q = questions[current_turn - 1]

        probe_counts = dict((session_doc and session_doc.get("probe_counts")) or {})
        clarification_counts = dict((session_doc and session_doc.get("clarification_counts")) or {})
        turn_key = str(current_turn)
        answered_before = int((session_doc and session_doc.get("answered_turns")) or 0)
        history = list((session_doc and session_doc.get("history")) or [])

        # --- Idempotency replay: a retried submit must never double-bill the LLM,
        # append the same turn twice, or advance the session a second time. ---
        # The room sends `request_id`; older clients and internal callers send
        # `idempotencyKey`. Accept both so a retry hits the replay cache instead
        # of paying for a second LLM assessment (and appending a duplicate turn).
        idem_key = _resolve_answer_idempotency_key(data)
        replay = _find_replayed_answer(history, idem_key) if idem_key else None
        if replay is not None:
            replay_finished = str((session_doc or {}).get("state") or "").upper() == "COMPLETED" or str((session_doc or {}).get("status") or "").lower() == "completed"
            replay_turn = int((session_doc or {}).get("turn_index") or current_turn)
            replay_turn = max(1, min(replay_turn, total_turns))
            replay_next = questions[replay_turn - 1] if not replay_finished else None
            contract = build_interview_contract(
                session_id,
                session_doc,
                replay_turn,
                "COMPLETED" if replay_finished else "QUESTION_READY",
            )
            replay_scores = replay.get("scores") if isinstance(replay.get("scores"), dict) else None
            next_question_payload = (
                {
                    "text": replay_next.get("prompt_text"),
                    "question_id": replay_next.get("id"),
                    "turn_index": replay_turn,
                    "stage": replay_next.get("stage"),
                }
                if replay_next
                else None
            )
            return jsonify({
                **contract,
                "finished": bool(replay_finished),
                "outcome": "PASSED" if replay_finished else ("FOLLOW_UP" if replay.get("is_follow_up") else "CONTINUE"),
                "scores": replay_scores,
                "feedback": replay.get("interviewer_response"),
                "interviewer_response": replay.get("interviewer_response"),
                "next_question": next_question_payload,
                "idempotent_replay": True,
            }), 200

        # Terminal sessions may only replay a stored turn (above); never start
        # a new one.
        terminal_error = terminal_session_error(session_doc)
        if terminal_error:
            return jsonify(terminal_error), 409

        # A stored probe is the active question until it is answered.
        pending_probe = (session_doc and session_doc.get("pending_probe")) or None
        if isinstance(pending_probe, dict) and pending_probe.get("text"):
            active_q = {
                "id": pending_probe.get("id") or f"{core_q.get('id') or f'q{current_turn}'}-f1",
                "prompt_text": pending_probe.get("text"),
                "stage": pending_probe.get("stage") or core_q.get("stage", "intro"),
                "expected_concepts": pending_probe.get("expected_concepts") or core_q.get("expected_concepts") or [],
            }
            is_follow_up = True
        else:
            pending_probe = None
            active_q = core_q
            is_follow_up = False

        # The client may only answer the question it was actually shown.
        if _requested_question_mismatch(active_q, data.get("question_id")):
            return jsonify({
                "error": "This answer belongs to a different question. Reload the active question and retry.",
                "error_code": "QUESTION_STALE",
                "question_id": active_q.get("id"),
                "question": active_q.get("prompt_text"),
                "turn_index": current_turn,
            }), 409

        # Server-authoritative per-question deadline. The timeout route is the
        # only caller allowed past this point after expiry.
        if not getattr(g, "timeout_submission", False) and _turn_deadline_exceeded(session_doc):
            return jsonify({
                "error": "The time limit for this question has passed.",
                "error_code": "question_expired",
            }), 409

        clean_ans = candidate_answer.strip()
        is_timeout_placeholder = (
            not clean_ans
            or "no response" in clean_ans.lower()
            or "time limit" in clean_ans.lower()
            or "timed out" in clean_ans.lower()
            or clean_ans.lower() in ["no", "idk", "pass", "skip", "i don't know", "nothing"]
        )

        recent_lines = [str(item.get("interviewer_response") or "") for item in history[-4:]]
        asked_questions = [str(q.get("prompt_text") or "") for q in questions]
        asked_questions += [str(item.get("question") or "") for item in history if item.get("question")]
        if pending_probe:
            asked_questions.append(str(pending_probe.get("text") or ""))

        follow_up_allowed = (
            not is_follow_up
            and int(probe_counts.get(turn_key, 0)) < interviewer_policy.MAX_FOLLOW_UPS_PER_QUESTION
        )

        # Arc phases: warm_open & candidate_questions are conversational — never
        # scored, never probed. The candidate deserves answers, not a rubric.
        active_phase = str(core_q.get("phase") or "").strip().lower()
        session_config = (session_doc and session_doc.get("config")) or {}
        phase_unscored = (not is_follow_up) and active_phase in ("warm_open", "candidate_questions", "close")

        # Combined eval+bridge: when we likely advance to a next core question,
        # ask the assessment LLM to also speak the bridging sentence. Saves one
        # sequential LLM round-trip per turn (that call used to happen after
        # assessment). Falls back to the dedicated bridge call when absent.
        bridge_context = None
        if not is_follow_up and current_turn < len(questions):
            _next_q = questions[current_turn]
            bridge_context = {
                "next_stage": _next_q.get("stage", ""),
                "planned_focus": _next_q.get("prompt_text", ""),
            }

        _assess_started = time.perf_counter()
        if not is_follow_up and active_phase == "candidate_questions" and not is_timeout_placeholder:
            assessment = interviewer_policy.answer_candidate_question(
                question=clean_ans,
                job_title=(
                    (session_doc and (session_doc.get("job_title") or session_doc.get("role_title")))
                    or session_config.get("job_role")
                ),
                company_name=(session_doc and session_doc.get("company_name")) or None,
                job_description=session_config.get("job_description") or (session_doc and session_doc.get("job_description")) or "",
                recent_lines=recent_lines,
                candidate_name=(
                    (session_doc and (session_doc.get("candidate_name") or session_doc.get("full_name")))
                    or "the candidate"
                ),
            )
        elif phase_unscored and not is_timeout_placeholder:
            assessment = interviewer_policy.TurnAssessment(
                intent="answer",
                decision="PASS",
                interviewer_line=interviewer_policy.default_acknowledgement(clean_ans, recent_lines),
                notes=f"{active_phase} — conversational turn, intentionally not scored.",
                unscored=True,
            )
        elif not is_timeout_placeholder and interviewer_policy.is_clarification_request(clean_ans):
            assessment = interviewer_policy.TurnAssessment(
                intent="clarification",
                decision="CLARIFY",
                interviewer_line=interviewer_policy.default_clarification_line(
                    active_q.get("prompt_text") or ""
                ),
            )
        elif is_timeout_placeholder or len(clean_ans.split()) < 3:
            assessment = interviewer_policy.insufficient_assessment(clean_ans, recent_lines=recent_lines)
        else:
            session_config = (session_doc and session_doc.get("config")) or {}
            try:
                import app.interview.core.arc as _arc
                _level_label = _arc.difficulty_label(int((session_doc and session_doc.get("difficulty_level")) or 2))
            except Exception:
                _level_label = None
            assessment = interviewer_policy.assess_turn(
                question=active_q.get("prompt_text") or "",
                answer=clean_ans,
                code=candidate_code,
                code_language=code_language,
                expected_concepts=active_q.get("expected_concepts") or [],
                job_title=(
                    (session_doc and (session_doc.get("job_title") or session_doc.get("role_title")))
                    or session_config.get("job_role")
                ),
                job_description=session_config.get("job_description") or (session_doc and session_doc.get("job_description")) or "",
                candidate_name=(
                    (session_doc and (session_doc.get("candidate_name") or session_doc.get("full_name")))
                    or "the candidate"
                ),
                stage=active_q.get("stage"),
                turn_index=current_turn,
                is_follow_up=is_follow_up,
                follow_up_allowed=follow_up_allowed,
                asked_questions=asked_questions,
                recent_turns=history[-3:],
                recent_lines=recent_lines,
                clarifications_used=int(clarification_counts.get(turn_key, 0)),
                interview_level=_level_label,
                bridge_context=bridge_context,
            )
        assess_ms = int((time.perf_counter() - _assess_started) * 1000)

        now_ans_iso = datetime.now(timezone.utc).isoformat()
        session_query = {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]}

        # ---- Rule 9: a genuine clarification is never scored --------------- #
        if assessment.intent == "clarification" and not is_timeout_placeholder:
            clarifications_used = int(clarification_counts.get(turn_key, 0))
            if clarifications_used < interviewer_policy.MAX_CLARIFICATIONS_PER_QUESTION:
                clarification_counts[turn_key] = clarifications_used + 1
                clarification_line = assessment.interviewer_line or interviewer_policy.default_clarification_line(
                    active_q.get("prompt_text") or ""
                )
                clarification_turn_item = {
                    "turn_index": current_turn,
                    "question": active_q.get("prompt_text"),
                    "answer": candidate_answer,
                    "interviewer_response": clarification_line,
                    "intent": "clarification",
                    "action_decision": "CLARIFY",
                    "is_clarification": True,
                    "scores": None,
                    "timestamp": now_ans_iso,
                }
                if db is not None:
                    db.interview_sessions.update_one(
                        session_query,
                        {
                            "$set": {
                                "id": session_id,
                                "session_id": session_id,
                                "clarification_counts": clarification_counts,
                                "last_interviewer_response": clarification_line,
                                "turn_started_at": now_ans_iso,
                                "updated_at": now_ans_iso,
                            },
                            "$push": {"history": clarification_turn_item}
                        },
                        upsert=False,
                    )
                    session_doc = db.interview_sessions.find_one(session_query)

                contract = build_interview_contract(session_id, session_doc, current_turn, "QUESTION_READY")
                print(
                    f"[Interviewer] clarification {clarifications_used + 1}/"
                    f"{interviewer_policy.MAX_CLARIFICATIONS_PER_QUESTION} on turn {current_turn}"
                )
                return jsonify({
                    **contract,
                    "finished": False,
                    "outcome": "CLARIFY",
                    "scores": None,
                    "feedback": clarification_line,
                    "interviewer_response": clarification_line,
                    "clarification": True,
                    "next_question": None,
                }), 200

            # Budget exhausted: it can no longer be treated as a free clarification.
            assessment = interviewer_policy.insufficient_assessment(clean_ans, recent_lines=recent_lines)
            assessment.notes = (
                "Clarification budget for this question was exhausted; "
                "treated as no substantive answer."
            )

        scores = None
        if not getattr(assessment, "unscored", False):
            scores = {
                "relevance": round(float(assessment.relevance), 1),
                "depth": round(float(assessment.depth), 1),
                "correctness": round(float(assessment.correctness), 1),
            }

        # Adaptive difficulty: nudge the stored interview level one step toward
        # the evidence (scored technical-core turns only). Used to calibrate
        # later assessment prompts and the difficulty shown to the team.
        if active_phase == "technical_core" and not getattr(assessment, "unscored", False) and scores:
            try:
                import app.interview.core.arc as _arc
                _cur = int((session_doc and session_doc.get("difficulty_level")) or 2)
                _new = _arc.adjust_difficulty(_cur, scores)
                if _new != _cur and db is not None:
                    db.interview_sessions.update_one(
                        session_query,
                        {"$set": {"difficulty_level": _new, "updated_at": now_ans_iso}},
                    )
            except Exception as diff_err:
                print(f"[Difficulty Calibration Warning] {diff_err}")

        interviewer_line = assessment.interviewer_line or interviewer_policy.default_acknowledgement(
            clean_ans, recent_lines
        )

        probe = assessment.follow_up if assessment.decision == "PROBE_FURTHER" else None
        if probe is not None and not follow_up_allowed:
            probe = None

        turn_history_item = {
            "turn_index": current_turn,
            "question": active_q.get("prompt_text"),
            "answer": candidate_answer or "No answer recorded.",
            "candidate_code": candidate_code if candidate_code else None,
            "code_language": code_language if candidate_code else None,
            "stage": active_q.get("stage", "intro"),
            "interviewer_response": interviewer_line,
            "evaluator_feedback": assessment.notes,
            "missing_concepts": assessment.missing_concepts,
            "red_flags": assessment.red_flags,
            "action_decision": assessment.decision,
            "intent": assessment.intent,
            "scores": scores,
            "model_used": str(getattr(assessment, "model_used", "") or ""),
            "degraded": bool(getattr(assessment, "degraded", False)),
            "unscored": bool(getattr(assessment, "unscored", False)),
            "is_timeout": bool(is_timeout_placeholder),
            "telemetry": telemetry if telemetry else None,
            "client_events": client_events or None,
            "idempotency_key": idem_key or None,
        }
        if is_follow_up:
            turn_history_item["is_follow_up"] = True
            turn_history_item["probe_of"] = current_turn
            turn_history_item["probe_dimension"] = (pending_probe or {}).get("dimension")

        # ---- Rule 6/7: at most ONE anchored probe per core question -------- #
        bridge_ms = 0
        if probe is not None:
            probe_counts[turn_key] = int(probe_counts.get(turn_key, 0)) + 1
            probe_doc = {
                "id": f"{core_q.get('id') or f'q{current_turn}'}-f{probe_counts[turn_key]}",
                "text": probe.question,
                "of_turn": current_turn,
                "stage": core_q.get("stage", "intro"),
                "dimension": probe.dimension,
                "anchored_on": probe.anchored_on,
                "rationale": probe.rationale,
                "expected_concepts": list(core_q.get("expected_concepts") or []),
                "asked_at": now_ans_iso,
            }
            is_finished = False
            next_turn_idx = current_turn
            update_fields = {
                "id": session_id,
                "session_id": session_id,
                "turn_index": current_turn,
                "pending_probe": probe_doc,
                "probe_counts": probe_counts,
                "clarification_counts": clarification_counts,
                "turn_started_at": now_ans_iso,
                "question_duration_seconds": 120,
                "last_interviewer_response": interviewer_line,
                "state": "QUESTION_READY",
                "status": "in_progress",
                "updated_at": now_ans_iso,
            }
            next_question_payload = {
                "text": probe_doc["text"],
                "question_id": probe_doc["id"],
                "turn_index": current_turn,
                "stage": probe_doc["stage"],
            }
            print(
                f"[Interviewer] follow-up probe ({probe.dimension}) on turn {current_turn}: "
                f"{probe_doc['text'][:120]}"
            )
        else:
            # Progression follows the question index; the stored answered_turns
            # counter follows only assessable evidence. A timeout advances the
            # conversation but never becomes a scored answer.
            scored_turn = not bool(getattr(assessment, "unscored", False)) and scores is not None
            answered_turns = answered_before + (1 if scored_turn else 0)
            is_finished = current_turn >= total_turns
            next_turn_idx = current_turn if is_finished else current_turn + 1
            next_q = (
                questions[next_turn_idx - 1]
                if not is_finished and (next_turn_idx - 1) < len(questions)
                else None
            )
            if next_q and not is_finished:
                cand_name = (
                    (session_doc and (session_doc.get("candidate_name") or session_doc.get("full_name")))
                    or "Candidate"
                )
                # Prefer the bridge sentence the assessment LLM already spoke
                # (one round-trip instead of two). Use it only when it looks
                # like a real spoken question; otherwise fall back to the
                # dedicated bridge call.
                pre_bridge = str(getattr(assessment, "bridged_next_question", "") or "").strip()
                looks_like_question = (
                    len(pre_bridge) > 20
                    and ("?" in pre_bridge or len(pre_bridge.split()) >= 6)
                )
                if looks_like_question:
                    bridged_prompt = pre_bridge
                else:
                    _bridge_started = time.perf_counter()
                    bridged_prompt = synthesize_conversational_next_question(
                        cand_name=cand_name,
                        previous_answer=clean_ans,
                        acknowledgement=interviewer_line,
                        next_stage=next_q.get("stage", f"Turn {next_turn_idx}"),
                        planned_focus=next_q.get("prompt_text", ""),
                        job_title=(
                            (session_doc and (session_doc.get("job_title") or session_doc.get("role_title")))
                            or "Software Engineer"
                        )
                    )
                    bridge_ms = int((time.perf_counter() - _bridge_started) * 1000)
                if bridged_prompt:
                    next_q["prompt_text"] = bridged_prompt
                    questions[next_turn_idx - 1]["prompt_text"] = bridged_prompt

            update_fields = {
                "id": session_id,
                "session_id": session_id,
                "answered_turns": answered_turns,
                "turn_index": next_turn_idx,
                "pending_probe": None,
                "probe_counts": probe_counts,
                "clarification_counts": clarification_counts,
                "turn_started_at": now_ans_iso,
                "question_duration_seconds": 120,
                "last_interviewer_response": interviewer_line,
                "state": "COMPLETED" if is_finished else "QUESTION_READY",
                "status": "completed" if is_finished else "in_progress",
                "updated_at": now_ans_iso,
                "questions": questions,
            }
            next_question_payload = {
                "text": next_q["prompt_text"],
                "question_id": next_q["id"],
                "turn_index": next_turn_idx,
                "stage": next_q["stage"],
            } if next_q else None

        turn_history_item["server_timings"] = {
            "assess_ms": assess_ms,
            "bridge_ms": bridge_ms,
        }
        if db is not None:
            db.interview_sessions.update_one(
                session_query,
                {
                    "$set": update_fields,
                    "$push": {"history": turn_history_item}
                },
                upsert=False
            )
            session_doc = db.interview_sessions.find_one(session_query)

        if not is_finished and db is not None:
            # Default-off, bounded re-plan of FUTURE questions only. On success
            # the immediate next-question payload is recomputed from the
            # refreshed arc so the spoken question and the contract agree.
            try:
                from app.interview.core.replan import replan_config, replan_session

                if replan_config().get("enabled"):
                    replan_result = replan_session(db, session_id)
                    if replan_result.get("applied"):
                        session_doc = db.interview_sessions.find_one(session_query)
                        refreshed = get_session_questions_data(session_id, request)
                        if refreshed:
                            idx = min(max(1, next_turn_idx), len(refreshed))
                            next_q = refreshed[idx - 1]
                            next_question_payload = {
                                "text": next_q["prompt_text"],
                                "question_id": next_q["id"],
                                "turn_index": idx,
                                "stage": next_q["stage"],
                            }
            except Exception as exc:
                logger.debug("interview_answer_route: replan refresh failed: %s", exc)

        # When finished, dynamically synthesize and cache the scorecard
        scorecard_ms = 0
        if is_finished:
            _scorecard_started = time.perf_counter()
            generate_dynamic_scorecard(session_id, session_doc, request)
            scorecard_ms = int((time.perf_counter() - _scorecard_started) * 1000)

        contract = build_interview_contract(
            session_id,
            session_doc,
            next_turn_idx,
            "COMPLETED" if is_finished else "QUESTION_READY"
        )

        server_timings = {
            "assess_ms": assess_ms,
            "bridge_ms": bridge_ms,
            "scorecard_ms": scorecard_ms,
            "total_ms": int((time.perf_counter() - _turn_started_perf) * 1000),
        }
        logger.info(
            "[TurnTiming] session=%s turn=%s assess_ms=%s bridge_ms=%s scorecard_ms=%s total_ms=%s",
            session_id, current_turn,
            server_timings["assess_ms"], server_timings["bridge_ms"],
            server_timings["scorecard_ms"], server_timings["total_ms"],
        )

        response_payload = {
            **contract,
            "finished": is_finished,
            "outcome": "PASSED" if is_finished else ("FOLLOW_UP" if probe is not None else "CONTINUE"),
            "scores": scores,
            "feedback": interviewer_line,
            "interviewer_response": interviewer_line,
            "next_question": next_question_payload,
            "server_timings": server_timings,
        }
        return jsonify(response_payload), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@interview_bp.route("/api/recruiter/analytics/interviews", methods=["GET"])
@require_auth
def recruiter_interview_analytics():
    """Aggregate-only interview analytics for the caller's organization."""
    try:
        user = get_current_recruiter() or {}
        role = str(user.get("role") or "").lower()
        if role not in ("recruiter", "admin", "org_admin", "super_admin", "hiring_manager", "hr"):
            return jsonify({"error": "Recruiter access required"}), 403
        org_id = (
            user.get("org_id")
            or user.get("organization_id")
            or request.args.get("org_id")
        )
        if not org_id:
            return jsonify({"error": "Organization not found"}), 403
        db = get_mongo_db()
        if db is None:
            return jsonify({"error": "Database unavailable"}), 503
        try:
            days = int(request.args.get("days") or 30)
        except (TypeError, ValueError):
            days = 30
        from app.interview.analytics import build_interview_analytics

        return jsonify(
            build_interview_analytics(db, org_id=str(org_id), days=min(max(days, 1), 365))
        ), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


def ensure_candidate_completion_notification(
    db,
    session_id: str,
    session_doc: dict | None,
    *,
    job_title: str,
    now_iso: str,
) -> bool:
    """Create the candidate's completion notification at most once per session.

    The old insert_one path could be skipped (missing ids) or duplicated on a
    finish retry. A stable dedupe key plus $setOnInsert makes retries safe.
    """
    if db is None:
        return False
    try:
        session_doc = session_doc if isinstance(session_doc, dict) else {}
        dedupe_key = f"interview_completed:{session_id}"
        candidate_query = {
            "$or": [
                {"dedupe_key": dedupe_key},
                {"payload.sessionId": session_id},
                {"sessionId": session_id},
                {"session_id": session_id},
            ],
            "notification_type": "interview_completed",
        }
        if db.candidate_notifications.find_one(candidate_query):
            return False
        doc = {
            "_id": dedupe_key,
            "id": str(uuid.uuid4()),
            "dedupe_key": dedupe_key,
            "candidate_id": str(session_doc.get("candidate_id") or session_doc.get("userId") or ""),
            "candidate_email": str(session_doc.get("candidate_email") or session_doc.get("email") or "").strip().lower(),
            "notification_type": "interview_completed",
            "title": f"Interview Completed: {job_title}",
            "body": (
                f"Your interview for {job_title} is complete. Personal feedback is on its way "
                f"to your inbox — the hiring team will review the conversation and reach out with next steps."
            ),
            "payload": {"sessionId": session_id, "type": "interview_completed"},
            "is_read": False,
            "created_at": now_iso,
        }
        db.candidate_notifications.update_one(
            {"_id": dedupe_key}, {"$setOnInsert": doc}, upsert=True
        )
        return True
    except Exception as notif_err:
        logger.warning("[Finish] candidate notification write failed: %s", notif_err)
        return False


@interview_bp.route("/api/interview/<session_id>/finish", methods=["POST"])
@require_session_access
def interview_finish_route(session_id):
    """Mark session as completed and dynamically calculate final assessment scorecard."""
    try:
        db = get_mongo_db()
        now_iso = datetime.now(timezone.utc).isoformat()
        cand_id = ""
        cand_email = ""
        cand_name = "Candidate"
        job_title = "Technical Assessment"
        rec_id = ""
        rec_email = ""
        org_id = None
        scored_answers = False

        # Fetch the session BEFORE the service-delivery gate so zero-turn
        # detection uses real data (previously session_doc was always None here,
        # which voided every interview and suppressed all notifications).
        session_doc = None
        if db is not None:
            try:
                session_doc = db.interview_sessions.find_one(
                    {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]}
                )
            except Exception as fetch_err:
                print(f"[Finish] session fetch warning: {fetch_err}")

        if db is not None:
            # Service-delivery gate: zero answered turns means no service was
            # delivered ? the session is voided, never marked COMPLETED, never
            # notified as completed, never scored as a hiring signal.
            zero_turns = _compute_zero_turns(session_doc)

            if zero_turns:
                db.interview_sessions.update_one(
                    {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]},
                    {"$set": {
                        "id": session_id,
                        "session_id": session_id,
                        "status": "expired",
                        "state": "EXPIRED",
                        "completed_reason": "finished_with_zero_turns",
                        "finished_at": now_iso
                    }},
                    upsert=False
                )
            else:
                db.interview_sessions.update_one(
                    {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]},
                    {"$set": {
                        "id": session_id,
                        "session_id": session_id,
                        "status": "completed",
                        "state": "COMPLETED",
                        "finished_at": now_iso
                    }},
                    upsert=False
                )
            if not zero_turns:
                try:
                    db.interview_invitations.update_many(
                        {"$or": [{"session_id": session_id}, {"sessionId": session_id}]},
                        {"$set": {"status": "COMPLETED", "updated_at": now_iso}}
                    )
                except Exception as exc:
                    logger.warning("interview_finish_route: update_many failed: %s", exc)

            session_doc = db.interview_sessions.find_one({"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]})
            scored_answers = session_has_scored_answers(session_doc)
            if session_doc:
                cand_id = str(session_doc.get("candidate_id") or "")
                cand_email = str(session_doc.get("candidate_email") or "").strip().lower()
                cand_name = str(session_doc.get("candidate_name") or session_doc.get("name") or "Candidate")
                job_title = session_doc.get("job_title") or session_doc.get("target_position") or session_doc.get("role_title") or "Technical Assessment"
                rec_id = str(session_doc.get("recruiter_id") or session_doc.get("recruiterId") or "")
                rec_email = str(session_doc.get("recruiter_email") or session_doc.get("recruiterEmail") or "").strip().lower()
                org_id = session_doc.get("org_id")

            # Fallback to interview_invitations if recruiter/candidate info is not on session_doc
            if not rec_id or not rec_email or not org_id:
                try:
                    inv_doc = db.interview_invitations.find_one({"$or": [{"session_id": session_id}, {"sessionId": session_id}]})
                    if inv_doc:
                        rec_id = rec_id or str(inv_doc.get("recruiter_id") or inv_doc.get("recruiterId") or "")
                        rec_email = rec_email or str(inv_doc.get("recruiter_email") or inv_doc.get("recruiterEmail") or "").strip().lower()
                        org_id = org_id or inv_doc.get("org_id")
                        if cand_name == "Candidate":
                            cand_name = str(inv_doc.get("candidate_name") or cand_name)
                        if job_title == "Technical Assessment":
                            job_title = inv_doc.get("job_title") or job_title
                except Exception as exc:
                    logger.warning("interview_finish_route: invitation lookup failed: %s", exc)

            if scored_answers and not zero_turns:
                notif_doc = dict(session_doc or {})
                notif_doc.setdefault("candidate_id", cand_id)
                notif_doc.setdefault("candidate_email", cand_email)
                ensure_candidate_completion_notification(
                    db, session_id, notif_doc, job_title=job_title, now_iso=now_iso
                )

        sc = generate_dynamic_scorecard(session_id, session_doc, request)
        score_val = sc.get("overall_score")
        rec_val = sc.get("recommendation", "COMPLETED")
        experience_multiplier = float(
            (sc.get("experience_gate") or {}).get("scoreMultiplier", 1.0) or 0.0
        )
        if scored_answers and score_val is not None and experience_multiplier <= 0:
            # The platform failed, not the candidate: never auto-reject on a
            # closed experience gate; a human reviews the dossier.
            rec_val = "NOT_EVALUATED"
        elif scored_answers and score_val is not None:
            # Same threshold helper as scorecard generation; explicit human
            # decisions on the session are preserved.
            rec_val = resolve_recommendation(score_val, source=session_doc)
        elif not scored_answers:
            score_val = None
            rec_val = "NOT_EVALUATED"
        sc["overall_score"] = score_val
        sc["recommendation"] = rec_val

        # Compute differentiated competency scores from evidence-based scorecard parameters
        param_dict = {}
        for p in sc.get("overall_parameter_scores", []):
            if isinstance(p, dict) and p.get("name") and p.get("percentage") is not None:
                param_dict[p["name"].lower()] = float(p["percentage"])

        base_score = float(score_val) if score_val is not None else 0.0
        rel_pct = param_dict.get("relevance", base_score)
        dep_pct = param_dict.get("technical depth", base_score)
        cor_pct = param_dict.get("correctness & accuracy", base_score)

        tech_depth_score = round(dep_pct, 1)
        sys_arch_score = round(min(100.0, max(0.0, dep_pct * 0.6 + cor_pct * 0.4)), 1)
        comm_score = round(min(100.0, max(0.0, rel_pct * 0.7 + base_score * 0.3)), 1)
        prob_solving_score = round(min(100.0, max(0.0, cor_pct * 0.6 + dep_pct * 0.4)), 1)

        # Atomically settle interview billing and wallet transaction ledger
        try:
            if session_doc:
                settle_interview_billing_completion(session_id, session_doc)
        except Exception as settle_err:
            print(f"[Interview Billing Settlement Warning]: {settle_err}")

        # Persist dynamic scorecard and evaluation metrics directly to MongoDB interview_sessions.
        # Zero-turn sessions are voided — never persist hiring signals over the EXPIRED state.
        if db is not None and not zero_turns and scored_answers:
            try:
                db.interview_sessions.update_one(
                    {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]},
                    {"$set": {
                        "total_score": score_val,
                        "score": score_val,
                        "final_recommendation": rec_val,
                        "recommendation": rec_val,
                        "summary": sc.get("executive_summary") or "Technical assessment completed.",
                        "score_breakdown": {
                            "technicalDepth": tech_depth_score,
                            "systemArchitecture": sys_arch_score,
                            "communication": comm_score,
                            "problemSolving": prob_solving_score
                        },
                        "key_highlights": sc.get("strengths", []),
                        "status": "completed",
                        "completed_at": now_iso,
                        "student_status": "selected" if rec_val in ("HIRE", "STRONG_HIRE") else "inprocess",
                        "updated_at": now_iso
                    }}
                )
            except Exception as update_err:
                print(f"âš ï¸ [SCORECARD PERSIST WARNING] {update_err}")
            if (rec_id or rec_email) and not zero_turns:
                try:
                    rec_notif = {
                        "id": str(uuid.uuid4()),
                        "recruiter_id": rec_id,
                        "recruiter_email": rec_email,
                        "org_id": org_id,
                        "notification_type": "interview_completed",
                        "title": f"Interview Completed: {cand_name}",
                        "body": f"{cand_name} has completed the {job_title} interview with an overall score of {score_val} ({rec_val}). Evaluation dossier is ready.",
                        "payload": {
                            "sessionId": session_id,
                            "candidateId": cand_id,
                            "candidateName": cand_name,
                            "score": score_val,
                            "recommendation": rec_val,
                            "jobTitle": job_title,
                            "type": "interview_completed"
                        },
                        "is_read": False,
                        "created_at": now_iso
                    }
                    db.recruiter_notifications.insert_one(rec_notif)
                    db.notifications.insert_one(rec_notif)
                except Exception as exc:
                    logger.warning("interview_finish_route: insert_one failed: %s", exc)

            # Outbound dossier auto-sync: honours the org's webhook flags
            # (autoSyncOnComplete). No-ops when the tenant has not opted in.
            # Runs in a daemon thread so webhook latency never delays the
            # candidate-facing finish response.
            try:
                import threading as _sync_threading

                from core.dossier_sync import maybe_dispatch_dossier

                _sync_threading.Thread(
                    target=maybe_dispatch_dossier,
                    args=(db, org_id, "dossier.evaluation_completed"),
                    kwargs={
                        "candidate": {"id": cand_id, "name": cand_name, "role": job_title},
                        "evaluation": {
                            "overallScore": score_val,
                            "recommendation": rec_val,
                            "scoreBreakdown": {
                                "technicalDepth": tech_depth_score,
                                "systemArchitecture": sys_arch_score,
                                "communication": comm_score,
                                "problemSolving": prob_solving_score,
                            },
                        },
                        "session_id": session_id,
                    },
                    daemon=True,
                ).start()
            except Exception as sync_err:
                logger.warning("interview_finish_route: dossier auto-sync failed: %s", sync_err)

        contract = build_interview_contract(session_id, session_doc, 4, "COMPLETED")
        return jsonify({
            **contract,
            "finished": True,
            "outcome": sc.get("recommendation", "PASSED"),
            "overall_score": sc.get("overall_score"),
            "recommendation": sc.get("recommendation"),
            "executive_summary": sc.get("executive_summary"),
            "strengths": sc.get("strengths", []),
            "concerns": sc.get("concerns", []),
            "competencies": sc.get("competencies", []),
            "overall_parameter_scores": sc.get("overall_parameter_scores", [])
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@interview_bp.route("/api/interview/<session_id>/retry", methods=["POST"])
@require_session_access
def interview_retry_route(session_id):
    """Legacy turn replay endpoint (retired when /room-agent is canonical)."""
    if not legacy_room_enabled():
        return jsonify({
            "error": "Legacy turn-based interview room has been retired. Use /room-agent.",
            "error_code": "LEGACY_ROOM_RETIRED",
            "targetUrl": f"/candidate/interview/{session_id}/room-agent",
        }), 410
    try:
        db = get_mongo_db()
        session_doc = getattr(g, "session_document", None)
        if session_doc is None and db is not None:
            session_doc = db.interview_sessions.find_one({"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]})
        current_turn = (session_doc and session_doc.get("turn_index")) or 1
        contract = build_interview_contract(session_id, session_doc, current_turn, "QUESTION_READY")
        return jsonify(contract), 200
    except Exception as e:
        return jsonify({"error": "An unexpected error occurred"}), 500


@interview_bp.route("/api/interview/<session_id>/question-timeout", methods=["POST"])
@require_session_access
def interview_question_timeout_route(session_id):
    """Legacy turn timeout endpoint (retired when /room-agent is canonical)."""
    if not legacy_room_enabled():
        return jsonify({
            "error": "Legacy turn-based interview room has been retired. Use /room-agent.",
            "error_code": "LEGACY_ROOM_RETIRED",
            "targetUrl": f"/candidate/interview/{session_id}/room-agent",
        }), 410
    try:
        data = request.get_json(silent=True) or {}
        if "partial_answer" in data and "answer" not in data:
            data["answer"] = data["partial_answer"]
        # The expired question must still advance: the deadline guard in
        # /answer only lets this in-process caller through. Set on flask.g,
        # never from client JSON, so it cannot be spoofed.
        g.timeout_submission = True
        return interview_answer_route(session_id)
    except Exception as e:
        return jsonify({"error": "An unexpected error occurred"}), 500


@interview_bp.route("/api/interview/<session_id>/media-state", methods=["POST"])
@require_session_access
def interview_media_state_route(session_id):
    """Heartbeat endpoint for ongoing audio/video health."""
    try:
        data = request.get_json(silent=True) or {}
        db = get_mongo_db()
        if db is not None:
            db.interview_sessions.update_one(
                {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]},
                {"$set": {
                    "id": session_id,
                    "session_id": session_id,
                    "last_media_state": data,
                    "media_heartbeat_at": datetime.now(timezone.utc).isoformat()
                }},
                upsert=False
            )
        contract = build_interview_contract(session_id, None, 1, "QUESTION_READY")
        return jsonify(contract), 200
    except Exception as e:
        return jsonify({"error": "An unexpected error occurred"}), 500



# Stage 2 of the routes split: TTS, media/recording, coding, and dossier routes
from app.interview.tts_service import (  # noqa: E402,F401
    _TTS_AUDIO_CACHE,
    _TTS_CACHE_MAX_ENTRIES,
    _TTS_CACHE_MAX_BYTES,
    _tts_cache_key,
    _sanitize_text_for_speech,
    _generate_edge_tts_sync,
    _tts_cache_get,
    _cache_tts_audio,
    _generate_gemini_tts,
    _generate_openai_tts,
    _generate_speech_audio_impl,
    generate_speech_audio,
)
from app.interview.coding_service import get_or_generate_session_coding_problem  # noqa: E402,F401
import app.interview.media_routes as _media_routes  # noqa: E402,F401
