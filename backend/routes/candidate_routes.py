"""
Progeni Atlas — Candidate Blueprint
====================================
Candidate dashboard, resume upload & parsing, skills, notifications,
practice interview creation, drills, turn evaluations, and finalization.
"""

import os
import uuid
import time
import re
import traceback
from datetime import datetime, timezone, timedelta
from core.http_utils import generic_500
from flask import Blueprint, request, jsonify, g, send_from_directory, Response

from core.db import get_mongo_db
from core.security import (
    _authenticate_request, resolve_user, require_auth, link_candidate_records_by_email
)
from core.context import get_current_candidate
from core.constants import BASE_DIR, UPLOAD_DIR, TECH_SKILLS_TAXONOMY
from core.wallet import get_demo_quota, get_user_wallet_balance
from core.scoring_contract import resolve_recommendation
from app.interview.routes import derive_job_context, session_has_scored_answers
import json
from bson import ObjectId

from core.catalog import (
    DRILL_CATALOG_COLLECTION, SKILL_CATALOG_COLLECTION,
    get_active_drill_by_id, get_active_drills,
    get_active_skill_names, _catalog_rows, _catalog_id
)
from app.services.llm_service import LLMError, evaluate_answer

candidate_bp = Blueprint("candidate_bp", __name__)


# ---------------------------------------------------------------------------
# Shared candidate DTO helpers
# ---------------------------------------------------------------------------

def _candidate_owner_filter(user_id: str, email: str) -> dict | None:
    """One owner filter for dashboard, interviews and invitation queries."""
    terms: list[dict] = []
    uid = str(user_id or "").strip()
    normalized_email = str(email or "").strip().lower()
    if uid:
        terms.extend([{"candidate_id": uid}, {"userId": uid}, {"user_id": uid}])
    if normalized_email:
        terms.extend([{"candidate_email": normalized_email}, {"email": normalized_email}])
    return {"$or": terms} if terms else None


def backfill_completed_session_notifications(db, user: dict | None) -> int:
    """Idempotently restore missing completion notices for the caller's sessions.

    Historical finished sessions predate the /finish notification write. This
    read-time backfill only inserts notifications (never emails and never
    mutates a session). A stable ``interview_completed:<session_id>`` id plus
    ``$setOnInsert`` keeps repeated dashboard/notification reads harmless.
    """
    if db is None:
        return 0
    user = user if isinstance(user, dict) else {}
    user_id = str(user.get("id") or user.get("_id") or "").strip()
    email = str(user.get("email") or "").strip().lower()
    owner_filter = _candidate_owner_filter(user_id, email)
    if not owner_filter:
        return 0

    completed_terms = {
        "$or": [
            {"status": {"$in": ["completed", "evaluated", "COMPLETED", "EVALUATED"]}},
            {"state": {"$in": ["COMPLETED", "EVALUATED", "completed", "evaluated"]}},
        ]
    }
    try:
        sessions = list(db.interview_sessions.find(
            {"$and": [owner_filter, completed_terms]},
            {
                "id": 1, "_id": 1, "session_id": 1, "job_title": 1,
                "role_title": 1, "candidate_id": 1, "candidate_email": 1,
            },
        ).limit(200))
    except Exception:
        return 0

    if not sessions:
        return 0

    # Batch-check existing notifications in a single DB query instead of N+1 find_one calls.
    session_ids: list[str] = []
    dedupe_keys: list[str] = []
    session_meta: list[tuple[str, str, dict]] = []
    for session in sessions:
        session = session if isinstance(session, dict) else {}
        session_id = str(
            session.get("id") or session.get("session_id") or session.get("_id") or ""
        ).strip()
        if not session_id:
            continue
        dedupe_key = f"interview_completed:{session_id}"
        session_ids.append(session_id)
        dedupe_keys.append(dedupe_key)
        session_meta.append((session_id, dedupe_key, session))

    if not session_meta:
        return 0

    existing_keys: set[str] = set()
    existing_session_ids: set[str] = set()
    try:
        existing_cursor = db.candidate_notifications.find(
            {
                "$or": [
                    {"dedupe_key": {"$in": dedupe_keys}},
                    {"_id": {"$in": dedupe_keys}},
                    {"sessionId": {"$in": session_ids}},
                    {"session_id": {"$in": session_ids}},
                    {"payload.sessionId": {"$in": session_ids}},
                ]
            },
            {"_id": 1, "dedupe_key": 1, "sessionId": 1, "session_id": 1, "payload.sessionId": 1},
        )
        for existing in existing_cursor:
            if not isinstance(existing, dict):
                continue
            if existing.get("_id"):
                existing_keys.add(str(existing["_id"]))
            if existing.get("dedupe_key"):
                existing_keys.add(str(existing["dedupe_key"]))
            for sid_val in (
                existing.get("sessionId"),
                existing.get("session_id"),
                (existing.get("payload") or {}).get("sessionId") if isinstance(existing.get("payload"), dict) else None,
            ):
                if sid_val:
                    existing_session_ids.add(str(sid_val))
    except Exception:
        return 0

    inserted = 0
    now_iso = datetime.now(timezone.utc).isoformat()
    for session_id, dedupe_key, session in session_meta:
        if dedupe_key in existing_keys or session_id in existing_session_ids:
            continue
        try:
            job_title = str(session.get("job_title") or session.get("role_title") or "Technical Assessment")
            doc = {
                "_id": dedupe_key,
                "id": str(uuid.uuid4()),
                "dedupe_key": dedupe_key,
                "candidate_id": user_id,
                "candidate_email": email,
                "notification_type": "interview_completed",
                "title": f"Interview Completed: {job_title}",
                "body": (
                    f"Your interview for {job_title} is complete. Personal feedback is on its way "
                    f"to your inbox — the hiring team will review the conversation and reach out with next steps."
                ),
                "payload": {"sessionId": session_id, "type": "interview_completed"},
                "sessionId": session_id,
                "is_read": False,
                "created_at": now_iso,
            }
            result = db.candidate_notifications.update_one(
                {"_id": dedupe_key}, {"$setOnInsert": doc}, upsert=True
            )
            if result is None or getattr(result, "upserted_id", None) is not None \
                    or getattr(result, "matched_count", 0) == 0:
                inserted += 1
        except Exception:
            # Backfill is best-effort and must never break a notifications read.
            continue
    return inserted


def _candidate_session_item(session: dict | None, skills: list[str], *, completed: bool) -> dict | None:
    """Project one session into the candidate DTO returned by every list surface.

    Role/company/duration/date come from the shared derivation. A completed
    item is only publishable when at least one genuinely scored answer exists;
    stale stored scores and AI recommendations are re-derived, not trusted.
    """
    s = session if isinstance(session, dict) else {}
    config = s.get("config") if isinstance(s.get("config"), dict) else {}
    context = derive_job_context(s)
    session_id = str(s.get("id") or s.get("_id") or s.get("session_id") or "")
    is_practice = bool(
        config.get("is_practice")
        or s.get("is_practice")
        or s.get("session_type") in ("mock", "practice")
    )
    is_demo = bool(
        s.get("is_demo")
        or s.get("demo_number")
        or config.get("is_demo")
        or config.get("demo_number")
        or s.get("session_type") == "demo"
    )
    item = {
        "sessionId": session_id,
        "id": session_id,
        "roleTitle": context["roleTitle"],
        "job_title": context["roleTitle"],
        "companyName": context["companyName"],
        "company_name": context["companyName"],
        "interviewDate": context["interviewDate"],
        "sessionType": s.get("session_type", "live"),
        "isPractice": is_practice,
        "isDemo": is_demo,
        "demoNumber": config.get("demo_number") or s.get("demo_number"),
        "durationMinutes": context["durationMinutes"],
        "status": s.get("status", "scheduled"),
    }

    if completed:
        if not session_has_scored_answers(s):
            return None
        score_raw = None
        for key in ("total_score", "score", "overall_score"):
            if s.get(key) is not None:
                score_raw = s.get(key)
                break
        score = None
        recommendation = "NOT_EVALUATED"
        if score_raw is not None:
            try:
                score = round(float(score_raw), 1)
                recommendation = resolve_recommendation(score, source=s)
            except (TypeError, ValueError):
                score = None
        completed_at = s.get("completed_at") or s.get("finished_at") or s.get("ended_at")
        duration = f"{context['durationMinutes']} min" if context["durationMinutes"] else None
        item.update({
            "completedAt": completed_at,
            "completed_at": completed_at,
            "score": score,
            "recommendation": recommendation,
            "duration": duration,
            "reportUrl": f"/candidate/interview/{session_id}/report",
            "recordingUrl": s.get("recording_url"),
            "keyHighlights": list(s.get("key_highlights") or []),
        })
        return item

    scheduled_at = s.get("scheduled_at") or s.get("scheduled_time")
    item.update({
        "title": context["roleTitle"],
        "company": context["companyName"],
        "scheduledTime": scheduled_at,
        "scheduled_at": scheduled_at,
        "interviewerName": "Progeni Atlas (Autonomous Screener)",
        "stage": s.get("current_stage", "Technical & Scenario Probe"),
        "lobbyUrl": f"/candidate/interview/{session_id}/lobby",
    })
    return item


def _looks_like_demo_profile(user: dict | None) -> bool:
    """Detect known seeded profile values so they are not shown as real data."""
    user = user if isinstance(user, dict) else {}
    values = [
        user.get("bio"),
        user.get("github_url"),
        user.get("linkedin_url"),
        user.get("portfolio_url"),
        user.get("college_name"),
    ]
    haystack = " ".join(str(value or "") for value in values).casefold()
    markers = (
        "alex-morgan",
        "over 5 years of experience",
        "example.com",
    )
    return any(marker in haystack for marker in markers)


# ---------------------------------------------------------------------------
# Resume delivery helpers
# ---------------------------------------------------------------------------

def resume_proxy_url(resume_doc: dict | None) -> str:
    """Return the same-origin, authenticated URL the frontend should open."""
    if not resume_doc or not resume_doc.get("file_url"):
        return ""
    resume_id = resume_doc.get("id") or resume_doc.get("_id")
    if not resume_id:
        return ""
    return f"/api/candidate/resume/{resume_id}/file"


def _user_owns_resume(resume_doc: dict, user: dict) -> bool:
    role = str(user.get("role") or "").strip().lower()
    if role == "super_admin":
        return True
    uid = str(user.get("id") or user.get("_id") or "").strip()
    email = str(user.get("email") or "").strip().lower()
    if not uid and not email:
        return False
    doc_ids = {
        str(resume_doc.get("candidate_id") or resume_doc.get("user_id") or resume_doc.get("userId") or ""),
    }
    doc_emails = {
        str(resume_doc.get("candidate_email") or resume_doc.get("user_email") or resume_doc.get("email") or "").strip().lower()
    }
    return bool((uid and uid in doc_ids) or (email and email in doc_emails))


def _find_authorized_resume(db, user: dict, resume_id: str) -> dict | None:
    if db is None or not user or not resume_id:
        return None
    queries = [{"id": resume_id}, {"_id": resume_id}]
    try:
        queries.append({"_id": ObjectId(resume_id)})
    except Exception:
        pass
    doc = db.candidate_resumes.find_one({"$or": queries})
    if not doc or not _user_owns_resume(doc, user):
        return None
    return doc


def _cloudinary_public_id(file_url: str) -> tuple[str, str] | None:
    """Extract (public_id, format) from a Cloudinary raw/authenticated URL."""
    from urllib.parse import urlparse
    try:
        parsed = urlparse(str(file_url or ""))
        if "cloudinary.com" not in parsed.netloc.lower():
            return None
        parts = [p for p in parsed.path.split("/") if p]
        resource_type = None
        for marker in ("raw", "image", "video"):
            if marker in parts:
                resource_type = marker
                parts = parts[parts.index(marker) + 1:]
                break
        if not resource_type:
            return None
        # Cloudinary puts delivery type, signed transformation tokens (s--…--)
        # and version (v123) before the actual public ID. All of them are
        # metadata, not part of the stored asset path.
        parts = [
            part for part in parts
            if part not in ("upload", "private", "authenticated")
            and not (part.startswith("s--") and part.endswith("--"))
            and not (len(part) > 1 and part[0] == "v" and part[1:].isdigit())
        ]
        if not parts:
            return None
        if resource_type == "raw":
            # Raw uploads keep the filename (including its extension) in the
            # public ID. Passing only the stem to the Admin API signs a URL for
            # a different/nonexistent asset and makes resume preview fail 404.
            return "/".join(parts), ""
        stem, ext = os.path.splitext(parts[-1])
        public_id = "/".join(parts[:-1] + [stem]) if stem else "/".join(parts)
        return public_id, ext.lstrip(".")
    except Exception:
        return None


def _signed_cloudinary_url(file_url: str) -> str | None:
    """Mint a short-lived signed download URL for an authenticated raw asset."""
    parsed_asset = _cloudinary_public_id(file_url)
    if not parsed_asset:
        return None
    public_id, fmt = parsed_asset
    try:
        import cloudinary
        from cloudinary import utils as cloudinary_utils

        cloud_name = os.environ.get("CLOUDINARY_CLOUD_NAME")
        api_key = os.environ.get("CLOUDINARY_API_KEY")
        api_secret = os.environ.get("CLOUDINARY_API_SECRET")
        # Many deployments provide only CLOUDINARY_URL. The cloudinary SDK can
        # read it on import, but an explicit config here is more reliable and
        # avoids falling back to an unconfigured (or another tenant's) account.
        if not all([cloud_name, api_key, api_secret]):
            from urllib.parse import unquote, urlparse

            parsed = urlparse(os.environ.get("CLOUDINARY_URL") or "")
            if parsed.scheme == "cloudinary" and parsed.hostname:
                cloud_name = cloud_name or parsed.hostname
                api_key = api_key or unquote(parsed.username or "")
                api_secret = api_secret or unquote(parsed.password or "")
        if cloud_name and api_key and api_secret:
            cloudinary.config(cloud_name=cloud_name, api_key=api_key, api_secret=api_secret, secure=True)
        return cloudinary_utils.private_download_url(
            public_id,
            fmt,
            resource_type="raw",
            type="authenticated",
            expires_at=int(time.time()) + 300,
            attachment=False,
        )
    except Exception as exc:
        print(f"[Resume] signed Cloudinary URL failed: {exc}")
        return None


@candidate_bp.route("/api/candidate/resume/<resume_id>/file", methods=["GET"])
@require_auth
def download_candidate_resume_file(resume_id: str):
    """Same-origin authenticated proxy for the caller's own resume only."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"error": "Authentication required"}), 401
        db = get_mongo_db()
        doc = _find_authorized_resume(db, user, resume_id)
        if not doc:
            return jsonify({"error": "Resume not found or not accessible"}), 404

        from werkzeug.utils import secure_filename
        file_url = str(doc.get("file_url") or "")
        file_name = secure_filename(os.path.basename(str(doc.get("file_name") or "resume.pdf"))) or "resume.pdf"
        mime_type = doc.get("mime_type") or "application/octet-stream"

        if file_url.startswith("/uploads/resumes/"):
            basename = os.path.basename(file_url)
            resumes_dir = os.path.join(UPLOAD_DIR, "resumes")
            if not basename or not os.path.isfile(os.path.join(resumes_dir, basename)):
                return jsonify({"error": "Resume file not found"}), 404
            response = send_from_directory(
                resumes_dir, basename, mimetype=mime_type, as_attachment=False,
                download_name=file_name,
            )
            response.headers["Cache-Control"] = "private, no-store"
            return response

        signed_url = _signed_cloudinary_url(file_url)
        if not signed_url:
            return jsonify({"error": "Resume storage is unavailable"}), 502
        import requests
        upstream = requests.get(signed_url, timeout=20, stream=True)
        if upstream.status_code != 200:
            return jsonify({"error": "Resume file not found or not accessible"}), 404
        headers = {
            "Content-Type": upstream.headers.get("Content-Type") or mime_type,
            "Content-Disposition": f'inline; filename="{file_name}"',
            "Cache-Control": "private, no-store",
        }
        return Response(upstream.content, status=200, headers=headers)

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@candidate_bp.route("/api/candidate/dashboard", methods=["GET"])
@candidate_bp.route("/api/candidate/dashboard-data", methods=["GET"])
@require_auth
def get_candidate_dashboard_data():
    """Fetch candidate dashboard data dynamically from user profile, resume, and interview history."""
    try:
        db = get_mongo_db()
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401

        _, resume_doc, skills = get_current_candidate(request)

        user_name = user.get("full_name") or user.get("name") or "Candidate"
        course = user.get("course") or user.get("degree") or "B.Tech"
        branch = user.get("branch") or "Computer Science"
        # Graduates have no academic year; fall back to their education status
        # (e.g. "Fresher (0 years)") instead of a misleading "Senior".
        year = user.get("academic_year") or user.get("education_status") or "Senior"
        academic_tag = f"{course} {branch} • {year}"

        user_id = str(user.get("id") or user.get("_id"))
        user_email = str(user.get("email") or "").strip().lower()
        owner_filter = _candidate_owner_filter(user_id, user_email)
        sessions: list[dict] = []
        if db is not None and owner_filter:
            sessions = list(db.interview_sessions.find(
                owner_filter,
                {"questions": 0, "proctoring_events": 0, "raw_transcript": 0, "code_snippets": 0, "submitted_code": 0},
            ).sort("created_at", -1).limit(40))

        terminal_statuses = {"completed", "evaluated", "expired", "cancelled", "canceled", "terminated", "closed", "finished"}
        upcoming = None
        recent_interviews = []
        # One pass over the same 40 sessions: first non-terminal for upcoming,
        # first five publishable completed/evaluated for recents.
        for session in sessions:
            status = str(session.get("status") or "").strip().lower()
            if upcoming is None and status not in terminal_statuses:
                upcoming = _candidate_session_item(session, skills, completed=False)
            if status in ("completed", "evaluated") and len(recent_interviews) < 5:
                item = _candidate_session_item(session, skills, completed=True)
                if item:
                    recent_interviews.append(item)

        # Readiness comes only from genuine evidence: scored non-demo interviews
        # first, then completed practice drills. No inferred 88/100 baseline.
        practice_sessions = _load_practice_sessions(user_id) if user_id else []
        stats = _build_practice_stats(practice_sessions)
        scored_values = [
            float(item["score"])
            for item in recent_interviews
            if not item.get("isDemo") and isinstance(item.get("score"), (int, float))
        ]
        if scored_values:
            readiness_score = round(sum(scored_values) / len(scored_values))
        elif stats.get("totalDrillsCompleted", 0) > 0 and stats.get("readinessPercentage") is not None:
            readiness_score = round(float(stats["readinessPercentage"]))
        else:
            readiness_score = None

        competency_scores = []
        latest_scored = next(
            (
                s for s in sessions
                if str(s.get("status") or "").strip().lower() in ("completed", "evaluated")
                and isinstance(s.get("scorecard"), dict)
                and isinstance(s["scorecard"].get("competencies"), list)
            ),
            None,
        )
        if latest_scored:
            for comp in latest_scored["scorecard"]["competencies"][:6]:
                c_name = comp.get("competency") or comp.get("name")
                c_pct = comp.get("score")
                if c_name and isinstance(c_pct, (int, float)):
                    pct_val = int(max(0, min(100, round(float(c_pct)))))
                    competency_scores.append({
                        "name": str(c_name),
                        "score": round(pct_val / 10.0, 1),
                        "percent": pct_val,
                    })

        resume_status = {
            "fileName": resume_doc.get("file_name") if resume_doc else "No resume uploaded",
            "sizeBytes": resume_doc.get("file_size_bytes", 0) if resume_doc else 0,
            "status": "PARSED" if resume_doc else "Pending Upload",
            "extractedSkills": skills[:6]
        }

        unread_notifications = 0
        if db is not None and user_id:
            try:
                backfill_completed_session_notifications(db, user)
                notif_filter = {"$or": [{"candidate_id": user_id}]}
                if user and user.get("email"):
                    notif_filter["$or"].append({"candidate_email": user.get("email").strip().lower()})
                unread_notifications = db.candidate_notifications.count_documents({**notif_filter, "is_read": False})
            except Exception:
                pass

        profile_fields = [
            bool(user and (user.get("full_name") or user.get("name"))),
            bool(user and user.get("email")),
            bool(user and (user.get("course") or user.get("academic_year") or user.get("academicYear"))),
            bool(resume_doc),
            len(skills) > 0,
        ]
        profile_completion = int(round(sum(profile_fields) / len(profile_fields) * 100))
        demo_quota = get_demo_quota(user, db)

        return jsonify({
            # Standard CandidateDashboard fields expected by frontend
            "profile_completion": profile_completion,
            "has_resume": bool(resume_doc),
            "resume_status": "PARSED" if resume_doc else None,
            "skill_count": len(skills),
            "unread_notifications": unread_notifications,
            "upcoming_interviews": [upcoming] if upcoming else [],
            "recent_interviews": recent_interviews,
            "free_demos_total": demo_quota["free_demos_total"],
            "free_demos_used": demo_quota["free_demos_used"],
            "free_demos_remaining": demo_quota["free_demos_remaining"],
            "demo_duration_limit_minutes": demo_quota["demo_duration_limit_minutes"],
            "demoQuota": demo_quota,

            # Legacy / Dashboard-data backwards compatibility fields
            "candidate": {
                "name": user_name,
                "academicTag": academic_tag,
                "status": "Active Candidate",
                "readinessScore": readiness_score,
                "percentileRank": None,
                "growthChange": None,
            },
            "upcomingSession": upcoming,
            "competencyScores": competency_scores,
            "resumeStatus": resume_status
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@candidate_bp.route("/api/candidate/invitations", methods=["GET"])
@require_auth
def get_candidate_invitations():
    """Fetch active interview invitations for the candidate."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        candidate_id = str(user.get("id") or user.get("_id"))
        email = (user.get("email") or "").strip().lower()

        db = get_mongo_db()
        invitations = []
        if db is not None:
            inv_filter = {"$or": [{"candidate_id": candidate_id}]}
            if email:
                inv_filter["$or"].append({"candidate_email": email})
            docs = list(db.interview_invitations.find(inv_filter).sort("created_at", -1).limit(30))
            for d in docs:
                sess_id = str(d.get("session_id") or d.get("sessionId") or d.get("id") or d.get("_id"))
                invitations.append({
                    "id": str(d.get("id") or d.get("_id")),
                    "session_id": sess_id,
                    "sessionId": sess_id,
                    "candidate_id": str(d.get("candidate_id") or candidate_id),
                    "job_title": d.get("job_title", "Software Engineer Assessment"),
                    "company_name": d.get("company_name", "Enterprise Hiring Partner"),
                    "org_name": d.get("company_name") or d.get("org_name") or "Enterprise Hiring Partner",
                    "session_type": d.get("session_type", "TECHNICAL"),
                    "status": d.get("status", "PENDING"),
                    "message": d.get("message") or f"Invited for {d.get('job_title', 'Software Engineer')}",
                    "expires_at": d.get("expires_at"),
                    "created_at": d.get("created_at", datetime.now(timezone.utc).isoformat()),
                    "session": {
                        "id": sess_id,
                        "job_id": str(d.get("job_profile_id") or ""),
                        "candidate_id": str(d.get("candidate_id") or candidate_id),
                        "status": "scheduled",
                        "scheduled_at": d.get("scheduled_at") or d.get("created_at"),
                        "duration_minutes": d.get("duration_minutes", 45),
                    }
                })
        return jsonify(invitations), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify([]), 200


@candidate_bp.route("/api/candidate/profile", methods=["GET"])
@require_auth
def get_candidate_profile():
    """Fetch candidate profile and active resume dynamically without placeholder values."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401

        _, resume_doc, skills = get_current_candidate(request)

        resume_data = None
        if resume_doc:
            size_bytes = resume_doc.get("file_size_bytes", 0)
            size_mb = round(size_bytes / (1024 * 1024), 2)
            resume_data = {
                "id": str(resume_doc.get("id") or resume_doc.get("_id")),
                "fileName": resume_doc.get("file_name", "Resume.pdf"),
                "fileSizeFormatted": f"{size_mb} MB" if size_mb >= 0.1 else f"{round(size_bytes/1024, 1)} KB",
                "fileUrl": resume_proxy_url(resume_doc),
                "uploadedAt": resume_doc.get("uploaded_at"),
                "extractedSkills": resume_doc.get("extracted_skills", []),
                "isActive": bool(resume_doc.get("is_active", True))
            }

        demo_profile = _looks_like_demo_profile(user)
        def profile_value(key: str) -> str:
            return "" if demo_profile else str(user.get(key) or "")

        return jsonify({
            "id": str(user.get("id") or user.get("_id")),
            "fullName": user.get("full_name") or user.get("name") or "Candidate",
            "full_name": user.get("full_name") or user.get("name") or "Candidate",
            "email": user.get("email") or "",
            "phone": user.get("phone") or "",
            "course": user.get("course") or "",
            "branch": user.get("branch") or "",
            "academicYear": user.get("academic_year") or user.get("education_status") or "",
            "academic_year": user.get("academic_year") or user.get("education_status") or "",
            "education_status": user.get("education_status") or "",
            "years_experience": user.get("years_experience"),
            "collegeName": profile_value("college_name"),
            "college_name": profile_value("college_name"),
            "bio": profile_value("bio"),
            "githubUrl": profile_value("github_url"),
            "github_url": profile_value("github_url"),
            "linkedinUrl": profile_value("linkedin_url"),
            "linkedin_url": profile_value("linkedin_url"),
            "portfolioUrl": profile_value("portfolio_url"),
            "portfolio_url": profile_value("portfolio_url"),
            "skillsSummary": skills,
            "twoFactorEnabled": bool(user.get("two_factor_enabled", False)),
            "avatarUrl": user.get("avatar_url"),
            "resume": resume_data,
            "is_email_verified": bool(user.get("is_email_verified", True)),
            "isDemoProfile": demo_profile,
            "role": user.get("role", "candidate")
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@candidate_bp.route("/api/candidate/profile", methods=["PUT"])
@require_auth
def update_candidate_profile():
    """Update candidate profile fields in MongoDB."""
    try:
        data = request.get_json(silent=True, force=True) or {}
        user = g.user
        if not user:
            return jsonify({"success": False, "error": "Authentication required to update profile."}), 401

        def _pick(*keys):
            for key in keys:
                if key in data and data[key] is not None:
                    return data[key]
            return None

        two_factor_raw = _pick("twoFactorEnabled", "two_factor_enabled")
        update_fields = {}
        for k, v in [
            ("full_name", _pick("fullName", "full_name")),
            ("phone", _pick("phone")),
            ("course", _pick("course")),
            ("branch", _pick("branch")),
            ("academic_year", _pick("academicYear", "academic_year")),
            ("education_status", _pick("educationStatus", "education_status")),
            ("years_experience", _pick("yearsExperience", "years_experience")),
            ("college_name", _pick("collegeName", "college_name")),
            ("bio", _pick("bio")),
            ("github_url", _pick("githubUrl", "github_url")),
            ("linkedin_url", _pick("linkedinUrl", "linkedin_url")),
            ("portfolio_url", _pick("portfolioUrl", "portfolio_url")),
            ("skills_summary", _pick("skillsSummary", "skills_summary")),
            ("two_factor_enabled", bool(two_factor_raw) if two_factor_raw is not None else None),
        ]:
            if v is not None:
                update_fields[k] = v

        update_fields["updated_at"] = datetime.now(timezone.utc)

        db = get_mongo_db()
        if db is not None:
            user_filter = {"_id": user["_id"]} if user.get("_id") else ({"id": user["id"]} if user.get("id") else None)
            if not user_filter and user.get("email"):
                user_filter = {"email": user.get("email")}
            if not user_filter:
                return jsonify({"success": False, "error": "Authentication required to update profile."}), 401

            db.users.update_one(
                user_filter,
                {"$set": update_fields},
                upsert=False
            )

            updated_user = db.users.find_one(user_filter)
            if updated_user:
                updated_user["id"] = str(updated_user.get("id") or updated_user.get("_id"))
                if "skillsSummary" in data or "skills_summary" in data:
                    try:
                        db.candidate_drills.delete_many({"candidate_id": updated_user["id"]})
                    except Exception:
                        pass
                if "_id" in updated_user:
                    del updated_user["_id"]

            return jsonify({
                "success": True,
                "message": "Profile updated successfully!",
                "user": updated_user
            }), 200

        return jsonify({"success": True, "message": "Updated"}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": f"Failed to update profile: {str(e)}"}), 500


@candidate_bp.route("/api/candidate/notifications", methods=["GET"])
@require_auth
def get_candidate_notifications():
    """Fetch candidate notifications from MongoDB."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        candidate_id = str(user.get("id") or user.get("_id"))
        email = (user.get("email") or "").strip().lower()

        db = get_mongo_db()
        notifications = []
        if db is not None:
            # Historical completed sessions predate the completion-notification
            # write; restore missing notices before reading the inbox.
            backfill_completed_session_notifications(db, user)
            notif_filter = {"$or": [{"candidate_id": candidate_id}]}
            if email:
                notif_filter["$or"].append({"candidate_email": email})
            docs = list(db.candidate_notifications.find(
                notif_filter
            ).sort("created_at", -1).limit(20))
            for d in docs:
                notifications.append({
                    "id": str(d.get("id") or d.get("_id")),
                    "notification_type": d.get("notification_type", "INFO"),
                    "title": d.get("title", ""),
                    "body": d.get("body", ""),
                    "payload": d.get("payload", {}),
                    "is_read": bool(d.get("is_read", False)),
                    "created_at": d.get("created_at", datetime.now(timezone.utc).isoformat())
                })
        return jsonify(notifications), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify([]), 200


@candidate_bp.route("/api/candidate/notifications/mark-read", methods=["POST"])
@require_auth
def mark_candidate_notifications_read():
    """Mark candidate notifications as read in MongoDB."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        data = request.get_json(silent=True, force=True) or {}
        notification_ids = data.get("notification_ids", [])
        db = get_mongo_db()
        if db is not None and notification_ids:
            from bson import ObjectId
            caller_id = str(user.get("id") or user.get("_id") or "")
            caller_email = str(user.get("email") or "").strip().lower()
            id_objs = []
            for nid in notification_ids:
                id_objs.append(str(nid))
                if ObjectId.is_valid(str(nid)):
                    id_objs.append(ObjectId(str(nid)))
            # Scope strictly to the caller's own notifications — never touch others'.
            owner_filter = {"$or": [{"candidate_id": caller_id}]}
            if caller_email:
                owner_filter["$or"].append({"candidate_email": caller_email})
            db.candidate_notifications.update_many(
                {"$and": [{"$or": [{"id": {"$in": id_objs}}, {"_id": {"$in": id_objs}}]}, owner_filter]},
                {"$set": {"is_read": True}}
            )
        return jsonify({"success": True}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


# ------------------------------------------------------------------------------
# RESUME PARSER & SKILL EXTRACTION ENGINE
# ------------------------------------------------------------------------------

TECH_SKILLS_TAXONOMY = [
    # Languages
    "Python", "JavaScript", "TypeScript", "Java", "C++", "C#", "Go", "Golang", "Rust", "Ruby", "PHP", "SQL",
    # Frontend
    "React", "React.js", "Next.js", "Vue", "Vue.js", "Angular", "HTML5", "CSS3", "Tailwind CSS", "Redux", "Zustand",
    # Backend & APIs
    "Node.js", "Express", "FastAPI", "Django", "Flask", "Spring Boot", "GraphQL", "REST APIs", "WebSockets", "WebRTC",
    # Databases & Caches
    "MongoDB", "Redis", "MySQL", "SQLite", "Cassandra", "DynamoDB", "Elasticsearch",
    # Cloud & DevOps
    "Docker", "Kubernetes", "AWS", "GCP", "Azure", "Terraform", "CI/CD", "Linux", "Git",
    # Architecture & Messaging
    "System Design", "Microservices", "Kafka", "Apache Kafka", "RabbitMQ", "Saga Pattern",
    # Core CS
    "Data Structures", "Algorithms", "Concurrency", "Multithreading", "Distributed Systems",
    # AI & ML
    "Machine Learning", "Deep Learning", "PyTorch", "TensorFlow", "Pandas", "NumPy", "Scikit-Learn", "NLP", "LLMs", "Vector DBs", "Qdrant"
]

@candidate_bp.route("/api/candidate/skills/suggestions", methods=["GET"])
def get_skills_suggestions():
    """Return the active, database-managed skill catalog."""
    return jsonify({
        "success": True,
        "suggestions": get_active_skill_names()
    }), 200

def extract_skills_from_text(text: str) -> list[str]:
    if not text:
        return []
    found = []
    text_lower = text.lower()
    for skill in _catalog_rows("skills", active_only=True):
        name = str(skill.get("name", "")).strip()
        terms = [name, *(skill.get("aliases") or [])]
        if any(
            re.search(
                r'(?<![a-zA-Z0-9_\-\.])' + re.escape(str(term).lower()) + r'(?![a-zA-Z0-9_\-\.])',
                text_lower,
            )
            for term in terms
            if term
        ):
            display_name = "React" if name == "React.js" else ("Next.js" if name == "Next.js" else name)
            if display_name and display_name not in found:
                found.append(display_name)

    # Dynamic LLM skill discovery for niche or emergent engineering technologies
    if len(text.split()) > 30:
        try:
            from app.services import llm_service
            sys_msg = (
                "Extract technical software skills, languages, tools, databases, or frameworks explicitly stated in the text. "
                "Return a JSON array of strings only, e.g. [\"Rust\", \"Kafka\", \"GraphQL\"]."
            )
            prompt = f"Extract verified technical engineering skills from this resume text:\n{text[:2500]}"
            raw = llm_service.call_llm(prompt, system=sys_msg, temperature=0.1)
            parsed = llm_service._json_from(raw) if hasattr(llm_service, "_json_from") else json.loads(raw)
            if isinstance(parsed, list):
                db = get_mongo_db()
                now = datetime.now(timezone.utc)
                for sk in parsed:
                    if isinstance(sk, str) and len(sk.strip()) > 1:
                        clean_sk = sk.strip()
                        if clean_sk not in found:
                            found.append(clean_sk)
                            # Dynamically add to live skill catalog
                            if db is not None:
                                s_id = _catalog_id(clean_sk)
                                if s_id:
                                    db[SKILL_CATALOG_COLLECTION].update_one(
                                        {"id": s_id},
                                        {"$setOnInsert": {
                                            "id": s_id,
                                            "name": clean_sk,
                                            "category": "Discovered",
                                            "aliases": [],
                                            "active": True,
                                            "created_at": now,
                                            "updated_at": now
                                        }},
                                        upsert=True
                                    )
        except Exception:
            pass

    return found

def extract_text_and_skills_from_file(file_path: str, filename: str) -> tuple[str, list[str]]:
    text = ""
    lower_fn = filename.lower()
    try:
        if lower_fn.endswith(".pdf"):
            import pymupdf
            doc = pymupdf.open(file_path)
            pages = [page.get_text() for page in doc]
            text = "\n".join(pages)
        elif lower_fn.endswith((".docx", ".doc")):
            import docx
            doc = docx.Document(file_path)
            text = "\n".join([p.text for p in doc.paragraphs if p.text.strip()])
        else:
            with open(file_path, "r", encoding="utf-8", errors="ignore") as f:
                text = f.read()
    except Exception as e:
        print(f"[ResumeParser] Text extraction error: {e}")

    skills = extract_skills_from_text(text)
    return text, skills


@candidate_bp.route("/api/candidate/resume", methods=["GET", "POST"])
@require_auth
def candidate_resume_endpoint():
    """Handle resume retrieval (GET) or resume upload, automated text/skills extraction, and cloud sync (POST)."""
    user = getattr(g, "user", None)
    if not user:
        return jsonify({"success": False, "error": "Authentication required"}), 401

    if request.method == "GET":
        try:
            db = get_mongo_db()
            _, resume_doc, skills = get_current_candidate(request)

            candidate_id = str(user.get("id") or user.get("_id"))
            candidate_email = (user.get("email") or "").strip().lower()

            resumes = []
            if db is not None and candidate_id:
                filter_conds = [{"candidate_id": candidate_id}]
                if candidate_email:
                    filter_conds.append({"candidate_email": candidate_email})
                docs = list(db.candidate_resumes.find(
                    {"$or": filter_conds}
                ).sort("uploaded_at", -1))
                for r in docs:
                    f_size = r.get("file_size_bytes") or r.get("file_size") or 0
                    size_fmt = f"{round(f_size / 1024, 1)} KB" if f_size < 1024 * 1024 else f"{round(f_size / (1024 * 1024), 2)} MB"
                    resumes.append({
                        "id": str(r.get("id") or r.get("_id")),
                        "file_name": r.get("file_name", "Resume.pdf"),
                        "fileName": r.get("file_name", "Resume.pdf"),
                        "file_size": f_size,
                        "file_size_bytes": f_size,
                        "fileSizeBytes": f_size,
                        "fileSizeFormatted": size_fmt,
                        "file_url": resume_proxy_url(r),
                        "fileUrl": resume_proxy_url(r),
                        "status": "PARSED",
                        "is_active": r.get("is_active", True),
                        "isActive": r.get("is_active", True),
                        "uploaded_at": r.get("uploaded_at", datetime.now(timezone.utc).isoformat()),
                        "uploadedAt": r.get("uploaded_at", datetime.now(timezone.utc).isoformat()),
                        "extracted_skills": r.get("extracted_skills", []),
                        "extractedSkills": r.get("extracted_skills", [])
                    })

            if not resumes and resume_doc:
                f_size = resume_doc.get("file_size_bytes", 0)
                size_fmt = f"{round(f_size / 1024, 1)} KB" if f_size < 1024 * 1024 else f"{round(f_size / (1024 * 1024), 2)} MB"
                resumes.append({
                    "id": str(resume_doc.get("id") or resume_doc.get("_id")),
                    "file_name": resume_doc.get("file_name", "Resume.pdf"),
                    "fileName": resume_doc.get("file_name", "Resume.pdf"),
                    "file_size": f_size,
                    "file_size_bytes": f_size,
                    "fileSizeBytes": f_size,
                    "fileSizeFormatted": size_fmt,
                    "file_url": resume_proxy_url(resume_doc),
                    "fileUrl": resume_proxy_url(resume_doc),
                    "status": "PARSED",
                    "is_active": True,
                    "isActive": True,
                    "uploaded_at": resume_doc.get("uploaded_at"),
                    "uploadedAt": resume_doc.get("uploaded_at"),
                    "extracted_skills": resume_doc.get("extracted_skills", []),
                    "extractedSkills": resume_doc.get("extracted_skills", [])
                })

            return jsonify(resumes), 200
        except Exception as e:
            traceback.print_exc()
            return jsonify({"error": "An unexpected error occurred"}), 500

    # POST: Upload resume file, extract skills, and persist to MongoDB
    try:
        # Pre-auth verification before accepting file write to disk
        db = get_mongo_db()
        user = getattr(g, "user", None) or resolve_user(request)
        if not user:
            user, _, _ = get_current_candidate(request)
        if not user:
            return jsonify({"error": "Authentication required to upload a resume"}), 401

        saved_path = None
        if 'file' in request.files:
            file = request.files['file']
            from werkzeug.utils import secure_filename
            raw_name = file.filename or "resume.pdf"
            file_name = secure_filename(raw_name) or f"resume_{int(time.time())}.pdf"

            # Strict extension & MIME validation
            ext = os.path.splitext(file_name)[1].lower()
            allowed_exts = {".pdf", ".docx", ".doc"}
            if ext not in allowed_exts:
                return jsonify({"error": f"Invalid file format '{ext}'. Only PDF and Word documents (.pdf, .docx, .doc) are permitted."}), 400

            content_type = (file.content_type or "").strip().lower()
            allowed_mimes = os.environ.get(
                "ALLOWED_RESUME_MIME",
                "application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document,application/msword"
            ).split(",")
            allowed_mimes = [m.strip().lower() for m in allowed_mimes if m.strip()]
            if content_type and allowed_mimes and content_type not in allowed_mimes and content_type != "application/octet-stream":
                return jsonify({"error": f"Unsupported file MIME type '{content_type}'."}), 400

            resumes_dir = os.path.join(UPLOAD_DIR, "resumes")
            os.makedirs(resumes_dir, exist_ok=True)
            saved_path = os.path.join(resumes_dir, f"{int(time.time())}_{uuid.uuid4().hex[:12]}_{file_name}")
            file.save(saved_path)
            file_size = os.path.getsize(saved_path)
            file_url = f"/uploads/resumes/{os.path.basename(saved_path)}"
        else:
            data = request.get_json(silent=True) or {}
            file_name = str(data.get("fileName") or "").strip()
            if not file_name:
                return jsonify({"error": "Resume file or valid fileName is required"}), 400
            file_size = int(data.get("fileSizeBytes") or 0)
            file_url = str(data.get("fileUrl") or "").strip() or None

        parsed_text = ""
        extracted_skills = []
        if saved_path and os.path.exists(saved_path):
            parsed_text, extracted_skills = extract_text_and_skills_from_file(saved_path, file_name)

        size_fmt = f"{round(file_size / 1024, 1)} KB" if file_size < 1024 * 1024 else f"{round(file_size / (1024 * 1024), 2)} MB"

        if db is not None:
            candidate_id = str(user.get("id") or user.get("_id"))
            candidate_email = (user.get("email") or "").strip().lower()
            # Tenant scope for every downstream search/vector copy. Individual
            # candidates may have no org; such resumes are simply not returned
            # to org-scoped recruiter search.
            org_id = str(user.get("org_id") or user.get("orgId") or "").strip()

            db.candidate_resumes.update_many(
                {"$or": [{"candidate_id": candidate_id}, {"candidate_email": candidate_email}]},
                {"$set": {"is_active": False}}
            )
            res_id = str(uuid.uuid4())
            now_iso = datetime.now(timezone.utc).isoformat()
            db.candidate_resumes.insert_one({
                "id": res_id,
                "candidate_id": candidate_id,
                "candidate_email": candidate_email,
                "org_id": org_id or None,
                "file_name": file_name,
                "file_size_bytes": file_size,
                "file_url": file_url,
                "mime_type": "application/pdf" if file_name.lower().endswith(".pdf") else "application/octet-stream",
                "parsed_text": parsed_text,
                "extracted_skills": extracted_skills,
                "is_active": True,
                "uploaded_at": now_iso
            })

            # Embed this resume for semantic search (best-effort, never blocks upload).
            try:
                from core.semantic_search import embed_resume_doc
                embed_resume_doc({
                    "id": res_id,
                    "candidate_id": candidate_id,
                    "candidate_email": candidate_email,
                    "org_id": org_id or None,
                    "parsed_text": parsed_text,
                    "extracted_skills": extracted_skills,
                    "file_name": file_name,
                })
            except Exception:
                pass

            # Sync extracted skills into candidate user profile if available
            if extracted_skills and user:
                curr_skills = user.get("skills_summary") or []
                combined = list(dict.fromkeys(curr_skills + extracted_skills))
                db.users.update_one({"_id": user["_id"]}, {"$set": {"skills_summary": combined}})

            # Retention: keep only the most recent resume per candidate
            try:
                from core.resume_retention import retain_recent_resumes
                retention = retain_recent_resumes(candidate_id, candidate_email, keep=2)
                if retention.get("removed_docs"):
                    print(f"[ResumeRetention] dropped {retention['removed_docs']} older resume(s) for candidate {candidate_id[:8]}…")
            except Exception as retention_err:
                print(f"[ResumeRetention] Warning: {retention_err}")

            # Invalidate old practice drills so newly extracted resume skills build fresh drills
            try:
                db.candidate_drills.delete_many({"candidate_id": candidate_id})
            except Exception:
                pass

            return jsonify({
                "success": True,
                "message": f"Resume parsed and synchronized successfully! Extracted {len(extracted_skills)} technical skills.",
                "extractedSkills": extracted_skills,
                "extracted_skills": extracted_skills,
                "resume": {
                    "id": res_id,
                    "fileName": file_name,
                    "file_name": file_name,
                    "file_size_bytes": file_size,
                    "fileSizeBytes": file_size,
                    "fileSizeFormatted": size_fmt,
                    "fileUrl": resume_proxy_url({"id": res_id, "file_url": file_url}),
                    "file_url": resume_proxy_url({"id": res_id, "file_url": file_url}),
                    "uploadedAt": now_iso,
                    "uploaded_at": now_iso,
                    "status": "PARSED",
                    "isActive": True,
                    "is_active": True,
                    "extractedSkills": extracted_skills,
                    "extracted_skills": extracted_skills
                }
            }), 200

        return jsonify({
            "success": True,
            "message": "Resume uploaded successfully!",
            "extractedSkills": extracted_skills,
            "resume": {
                "id": str(uuid.uuid4()),
                "fileName": file_name,
                "file_name": file_name,
                "file_size_bytes": file_size,
                "fileSizeFormatted": size_fmt,
                "fileUrl": file_url,
                "uploadedAt": datetime.now(timezone.utc).isoformat(),
                "status": "PARSED",
                "isActive": True,
                "extractedSkills": extracted_skills
            }
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@candidate_bp.route("/api/candidate/resume-parse", methods=["POST"])
def parse_candidate_resume_preview():
    """Instant pre-registration parsing endpoint to extract text and skills from uploaded resume."""
    try:
        saved_path = None
        file_name = "resume.pdf"
        file_size = 0

        if 'file' in request.files:
            file = request.files['file']
            raw_name = file.filename or "resume.pdf"
            # Sanitize: strip path components, keep only safe characters
            from werkzeug.utils import secure_filename
            safe_name = secure_filename(raw_name) or "resume.pdf"
            ext = os.path.splitext(safe_name)[1].lower()
            if ext not in (".pdf", ".doc", ".docx", ".txt", ".md"):
                return jsonify({"error": "Unsupported file type. Please upload a PDF, DOC, DOCX or TXT resume."}), 400

            resumes_dir = os.path.join(UPLOAD_DIR, "resumes")
            os.makedirs(resumes_dir, exist_ok=True)
            saved_path = os.path.join(resumes_dir, f"temp_{int(time.time())}_{uuid.uuid4().hex[:8]}_{safe_name}")
            file.save(saved_path)
            file_size = os.path.getsize(saved_path)
            MAX_RESUME_BYTES = 5 * 1024 * 1024
            if file_size > MAX_RESUME_BYTES:
                try:
                    os.remove(saved_path)
                except OSError:
                    pass
                return jsonify({"error": "Resume file exceeds the 5 MB limit."}), 400
            file_name = safe_name
        else:
            data = request.get_json(silent=True) or {}
            file_name = data.get("fileName", "resume.pdf")
            file_size = data.get("fileSizeBytes", 0)

        parsed_text = ""
        extracted_skills = []
        if saved_path and os.path.exists(saved_path):
            try:
                parsed_text, extracted_skills = extract_text_and_skills_from_file(saved_path, file_name)
            finally:
                # Temp pre-registration file is single-use — never retain resume PII on disk
                try:
                    os.remove(saved_path)
                except OSError:
                    pass

        size_fmt = f"{round(file_size / 1024, 1)} KB" if file_size < 1024 * 1024 else f"{round(file_size / (1024 * 1024), 2)} MB"

        return jsonify({
            "success": True,
            "status": "PARSED",
            "fileName": file_name,
            "file_name": file_name,
            "fileSizeBytes": file_size,
            "fileSizeFormatted": size_fmt,
            "extractedSkills": extracted_skills,
            "extracted_skills": extracted_skills,
            "skillsCount": len(extracted_skills),
            "previewSnippet": (parsed_text[:300] + "...") if len(parsed_text) > 300 else parsed_text
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@candidate_bp.route("/api/candidate/diagnostics", methods=["POST"])
@require_auth
def log_hardware_diagnostics():
    """Log WebRTC pre-flight hardware diagnostic results to MongoDB Atlas."""
    try:
        data = request.get_json(silent=True, force=True) or {}
        mic_status = data.get("micStatus", "passed")
        camera_status = data.get("cameraStatus", "passed")
        latency_ms = data.get("latencyMs", 35)
        user_agent = request.headers.get("User-Agent", "")

        user = getattr(g, "user", None) or {}
        candidate_email = str(user.get("email") or "").strip().lower()

        doc = {
            "diagnosticId": str(uuid.uuid4()),
            "candidateEmail": candidate_email,
            "micStatus": mic_status,
            "cameraStatus": camera_status,
            "latencyMs": latency_ms,
            "browser": user_agent,
            "timestamp": datetime.now(timezone.utc).isoformat()
        }

        try:
            db = get_mongo_db()
            if db is not None:
                db.hardware_diagnostics.insert_one(doc)
        except Exception as mongo_err:
            print(f"[Diagnostics] MongoDB log warning: {mongo_err}")

        return jsonify({
            "success": True,
            "diagnosticId": doc["diagnosticId"],
            "loggedAt": doc["timestamp"],
            "status": "HEALTHY" if mic_status == "passed" and camera_status == "passed" else "ATTENTION_REQUIRED"
        }), 200
    except Exception as e:
        return jsonify({"error": "An unexpected error occurred"}), 500




# ------------------------------------------------------------------------------
# CANDIDATE INTERVIEWS & SKILL INSIGHTS ENDPOINTS
# ------------------------------------------------------------------------------

@candidate_bp.route("/api/candidate/interviews", methods=["GET"])
@require_auth
def get_candidate_interviews():
    """Fetch candidate scheduled interviews, completed session history, recordings & reports dynamically."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        db = get_mongo_db()
        _, resume_doc, skills = get_current_candidate(request)
        user_id = str(user.get("id") or user.get("_id"))
        user_email = (user.get("email") or "").strip().lower()

        upcoming = []
        completed = []

        owner_filter = _candidate_owner_filter(user_id, user_email)
        if db is not None and owner_filter:
            cursor = db.interview_sessions.find(
                owner_filter,
                {"questions": 0, "proctoring_events": 0, "raw_transcript": 0, "code_snippets": 0, "submitted_code": 0},
            ).sort("created_at", -1).limit(40)
            terminal_statuses = {"completed", "evaluated", "expired", "cancelled", "canceled", "terminated", "closed", "finished"}
            for s in cursor:
                status = str(s.get("status") or "scheduled").strip().lower()
                if status in ("completed", "evaluated"):
                    item = _candidate_session_item(s, skills, completed=True)
                    if item:
                        completed.append(item)
                elif status not in terminal_statuses:
                    item = _candidate_session_item(s, skills, completed=False)
                    if item:
                        upcoming.append(item)

        return jsonify({
            "success": True,
            "upcoming": upcoming,
            "completed": completed
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@candidate_bp.route("/api/candidate/competencies", methods=["GET"])
@require_auth
def get_candidate_competencies():
    """Canonical competency profile aggregated from completed interview scorecards."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        user_id = str(user.get("id") or user.get("_id") or "")
        user_email = (user.get("email") or "").strip().lower()

        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503

        query: dict = {"status": {"$in": ["completed", "COMPLETED"]}}
        owners = [{"candidate_id": user_id}] if user_id else []
        if user_email:
            owners.append({"candidate_email": user_email})
        if owners:
            query["$or"] = owners
        sessions = list(
            db.interview_sessions.find(query, {"_id": 0, "scorecard": 1, "created_at": 1})
            .sort("created_at", -1)
            .limit(20)
        )

        from app.interview.core.competencies import aggregate_competencies
        profile = aggregate_competencies([session.get("scorecard") for session in sessions])
        return jsonify({"success": True, **profile}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@candidate_bp.route("/api/candidate/skills", methods=["GET"])
@candidate_bp.route("/api/candidate/skill-insights", methods=["GET"])
@require_auth
def get_candidate_skill_insights():
    """Fetch candidate skill matrix, technical competency scores, and AI improvement recommendations dynamically."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        _, resume_doc, skills = get_current_candidate(request)
        user_id = str(user.get("id") or user.get("_id"))
        user_email = (user.get("email") or "").strip().lower()

        db = get_mongo_db()
        completed_sessions = []
        if db is not None and (user_id or user_email):
            filter_q = {"status": {"$in": ["completed", "COMPLETED"]}}
            or_conds = []
            if user_id:
                or_conds.extend([{"candidate_id": user_id}, {"candidate_id": str(user_id)}])
            if user_email:
                or_conds.append({"candidate_email": user_email})
            if or_conds:
                filter_q["$or"] = or_conds
            completed_sessions = list(db.interview_sessions.find(filter_q).sort("created_at", -1))

        # Check practice drills
        practice_sessions = _load_practice_sessions(user_id) if user_id else []
        practice_stats = _build_practice_stats(practice_sessions)

        # Aggregate competencies and scores from real completed interview scorecards
        competency_map = {}
        session_scores = []

        for session in completed_sessions:
            scorecard = session.get("scorecard")
            if not isinstance(scorecard, dict):
                continue
            sc_score = scorecard.get("overall_score")
            if sc_score is not None and isinstance(sc_score, (int, float)):
                session_scores.append(float(sc_score))

            for comp in scorecard.get("competencies", []):
                c_name = comp.get("competency") or comp.get("name")
                c_score = comp.get("score")
                if not c_name or c_score is None:
                    continue
                c_name = str(c_name).strip()
                if c_name not in competency_map:
                    competency_map[c_name] = {
                        "name": c_name,
                        "scores": [],
                        "evidence": comp.get("evidence", ""),
                        "sources": ["interview"]
                    }
                competency_map[c_name]["scores"].append(float(c_score))

        # Build dynamic competencies list (normalized to the canonical taxonomy
        # so rubric keys, LLM topic names and stage labels share one bucket).
        from app.interview.core.competencies import normalize_competency

        grouped_competencies: dict = {}
        for c_name, data in competency_map.items():
            normalized = normalize_competency(c_name)
            entry = grouped_competencies.setdefault(normalized["id"], {
                "name": normalized["label"],
                "scores": [],
                "evidence": data.get("evidence", ""),
                "sources": data.get("sources", ["interview"]),
            })
            entry["scores"].extend(data["scores"])
            if not entry["evidence"] and data.get("evidence"):
                entry["evidence"] = data["evidence"]

        competencies = []
        for c_id, data in grouped_competencies.items():
            avg_c = round(sum(data["scores"]) / len(data["scores"]))
            lvl = (
                "Master" if avg_c >= 90
                else "Expert" if avg_c >= 80
                else "Advanced" if avg_c >= 70
                else "Proficient" if avg_c >= 60
                else "Needs Growth"
            )
            competencies.append({
                "id": c_id,
                "name": data["name"],
                "score": avg_c,
                "benchmark": 80,
                "level": lvl,
                "sources": data["sources"],
                "evidence": data["evidence"]
            })

        # Calculate overall readiness
        overall_readiness = None
        readiness_tier = "Not evaluated"

        if session_scores:
            overall_readiness = round(sum(session_scores) / len(session_scores))
            if overall_readiness >= 85:
                readiness_tier = "Senior Level Ready"
            elif overall_readiness >= 75:
                readiness_tier = "Mid-Level Engineer"
            elif overall_readiness >= 60:
                readiness_tier = "Associate Ready"
            else:
                readiness_tier = "Developing Foundations"
        elif practice_stats.get("totalDrillsCompleted", 0) > 0:
            overall_readiness = round(practice_stats.get("averageScore", 75))
            readiness_tier = "Practice Evaluated"

        # Demo-ready skill scoring: for each resume skill, compute a 0-5 mark
        # from tagged practice-drill sessions (drill catalog match_skills /
        # coreSkillsTested) plus interview scorecard competency evidence that
        # shares the same stem. Skills without evidence render as 0 stars.
        def _norm(value) -> str:
            return str(value).strip().lower()

        def _skill_matches(candidate_skill: str, tag: str) -> bool:
            return bool(candidate_skill) and (
                candidate_skill == tag
                or candidate_skill in tag
                or tag in candidate_skill
            )

        try:
            drill_catalog = get_active_drills()
        except Exception:
            drill_catalog = []
        drill_index = {d.get("id"): d for d in drill_catalog if isinstance(d, dict) and d.get("id")}

        # Aggregate practice evidence per skill tag (lowercased)
        practice_evidence: dict[str, list[float]] = {}
        for session in practice_sessions:
            drill_id = session.get("drillId")
            score = session.get("score")
            if drill_id is None or not isinstance(score, (int, float)):
                continue
            drill = drill_index.get(str(drill_id))
            if not drill:
                continue
            tags = set()
            for key in ("match_skills", "coreSkillsTested"):
                for item in (drill.get(key) or []):
                    tags.add(_norm(item))
            for raw_skill in skills:
                sk = _norm(raw_skill)
                if not any(_skill_matches(sk, tag) for tag in tags):
                    continue
                practice_evidence.setdefault(sk, []).append(float(score))

        # Aggregate interview evidence per skill (normalized lower)
        interview_evidence: dict[str, list[float]] = {}
        for c_name, data in competency_map.items():
            cl = _norm(c_name)
            for raw_skill in skills:
                sk = _norm(raw_skill)
                if _skill_matches(sk, cl):
                    interview_evidence.setdefault(sk, []).extend(data["scores"])

        def _stars(scores: list[float]) -> float:
            if not scores:
                return 0.0
            return max(0.0, min(5.0, round(sum(scores) / len(scores) / 20.0, 1)))

        def _level(out_of_5: float) -> str:
            if out_of_5 >= 4.5:
                return "Expert"
            if out_of_5 >= 3.5:
                return "Advanced"
            if out_of_5 >= 2.5:
                return "Competent"
            if out_of_5 >= 1.5:
                return "Developing"
            if out_of_5 >= 0.5:
                return "Learning"
            return "Unexplored"

        # Build per-skill rows with 0-5 scores for the candidate skills page
        formatted_skills = []
        for raw_skill in skills:
            sk = _norm(raw_skill)
            practice_scores = practice_evidence.get(sk, [])
            interview_scores = interview_evidence.get(sk, [])
            all_scores = practice_scores + interview_scores
            out_of_5 = _stars(all_scores)
            sources = []
            if interview_scores:
                sources.append("interview")
            if practice_scores:
                sources.append("practice")
            formatted_skills.append({
                "name": str(raw_skill),
                "category": "resume",
                "scoreOutOf5": out_of_5,
                "level": _level(out_of_5),
                "assessed": bool(all_scores),
                "sources": sources,
                "sessionsCount": len(practice_scores),
                "interviewEvidenceCount": len(interview_scores),
            })

        personalized = get_candidate_personalized_drills(user_id) if user_id else []
        recommended_drills = [
            {
                "title": d.get("title"),
                "category": str(d.get("category", "")).replace("_", " ").title(),
                "estimatedTime": f"{d.get('estimatedMinutes', 10)} min",
                "difficulty": str(d.get("difficulty", "INTERMEDIATE")).capitalize(),
            }
            for d in personalized[:2]
        ]

        return jsonify({
            "success": True,
            "overallReadinessScore": overall_readiness,
            "readinessTier": readiness_tier,
            "competencies": competencies,
            "skills": formatted_skills,
            "recommendedDrills": recommended_drills
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@candidate_bp.route("/api/candidate/practice/job-roles", methods=["GET"])
def get_practice_job_roles():
    """Fetch suggested job roles for technical interview practice."""
    return jsonify({
        "roles": [
            "Full-Stack Engineer",
            "Backend Systems Engineer",
            "Frontend Engineer",
            "Distributed Systems Architect",
            "DevOps & Cloud Engineer",
            "AI / Machine Learning Engineer",
            "Mobile App Engineer"
        ]
    }), 200


@candidate_bp.route("/api/candidate/practice/suggest-jd", methods=["POST"])
@require_auth
def suggest_practice_jd():
    """Dynamically generate a targeted job description for technical interview practice using LLM or live job postings."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        data = request.get_json(silent=True) or {}
        job_role = (data.get("job_role") or "Software Engineer").strip()
        _, resume_doc, skills = get_current_candidate(request)

        # 1. Check MongoDB for live matching job postings
        db = get_mongo_db()
        if db is not None:
            regex = re.compile(re.escape(job_role), re.IGNORECASE)
            live_job = db.job_postings.find_one({"$or": [{"title": regex}, {"job_title": regex}, {"role": regex}]})
            if not live_job:
                live_job = db.jobs.find_one({"$or": [{"title": regex}, {"job_title": regex}, {"role": regex}]})

            if live_job and live_job.get("description"):
                return jsonify({
                    "job_description": live_job.get("description"),
                    "source": "job_posting",
                    "job_title": live_job.get("title") or live_job.get("job_title") or job_role,
                    "company_name": live_job.get("company_name") or live_job.get("company") or "Tech Talent Solutions"
                }), 200

        # 2. Dynamically synthesize via LLM
        candidate_skills_str = ", ".join(skills[:6]) if skills else "System Architecture, Clean Code, Scalable APIs"
        sys_msg = (
            "You are a Principal Engineering Recruiter and Technical Hiring Manager. "
            "Write an authentic, highly detailed technical job description for practice interviews. "
            "Return STRICT JSON only without Markdown fences:\n"
            "{\n"
            '  "company_name": "<realistic high-growth technology company name>",\n'
            '  "job_title": "<exact standard title>",\n'
            '  "job_description": "<rich, formatted description with Overview, Key Responsibilities, Technical Requirements, and Nice-to-Haves>"\n'
            "}"
        )
        user_msg = (
            f"Generate a realistic, industry-calibrated job description for the role: '{job_role}'.\n"
            f"Contextual technical skills: {candidate_skills_str}.\n"
            f"Ensure the responsibilities and requirements are rigorous, specific, and realistic for a modern engineering team."
        )

        try:
            from app.services import llm_service
            raw_resp = llm_service.call_llm(user_msg, system=sys_msg, temperature=0.3)
            parsed = llm_service._json_from(raw_resp) if hasattr(llm_service, "_json_from") else json.loads(raw_resp)
            if isinstance(parsed, dict) and parsed.get("job_description"):
                return jsonify({
                    "job_description": parsed.get("job_description"),
                    "source": "ai_generated",
                    "job_title": parsed.get("job_title") or job_role,
                    "company_name": parsed.get("company_name") or f"{job_role.split()[0]} Systems Labs"
                }), 200
        except Exception as llm_err:
            print(f"[suggest_practice_jd LLM fallback] {llm_err}")

        # 3. Structural template fallback when live LLM generation is unavailable
        role_lower = job_role.lower()
        domain_name = "Target Hiring Organization"
        if any(w in role_lower for w in ["frontend", "react", "ui", "web"]):
            core_tech = "TypeScript, React / Next.js, Tailwind CSS, State Management, Web Vitals"
            resp_list = [
                "Architect and deliver responsive, accessible web applications with strong interaction performance.",
                "Implement modular frontend architecture and clean state management patterns.",
                "Profile and eliminate client-side rendering bottlenecks and layout shifts.",
                "Partner with product designers and backend engineers to integrate streaming APIs."
            ]
        elif any(w in role_lower for w in ["backend", "distributed", "systems", "microservices"]):
            core_tech = "Python / Go / Node.js, REST / gRPC, PostgreSQL, Redis, Distributed Tracing"
            resp_list = [
                "Design and operate reliable backend services and APIs.",
                "Build resilient background workers, caching topologies, and data pipelines.",
                "Optimize relational and NoSQL database schemas and query performance.",
                "Enforce clean observability, testing, and zero-downtime deployment patterns."
            ]
        elif any(w in role_lower for w in ["ai", "machine learning", "ml", "data science"]):
            core_tech = "Python, PyTorch, Vector Indexing, LLM Evaluation & Guardrails, Docker"
            resp_list = [
                "Design and deploy low-latency ML/LLM inference pipelines and retrieval workflows.",
                "Evaluate model quality, token budgets, and structured output reliability.",
                "Build scalable data pipelines and evaluation harnesses."
            ]
        elif any(w in role_lower for w in ["devops", "cloud", "infra", "sre", "platform"]):
            core_tech = "Terraform, Kubernetes, Cloud IAM, CI/CD, Prometheus/Grafana, Linux"
            resp_list = [
                "Automate cloud infrastructure using declarative Infrastructure as Code.",
                "Scale container orchestration clusters and ingress controllers reliably.",
                "Implement observability, SLO/SLA alerting budgets, and failover procedures."
            ]
        else:
            core_tech = f"{skills[0] if skills else 'Core CS'}, {skills[1] if len(skills) > 1 else 'System Architecture'}, Automated Testing"
            resp_list = [
                f"Own end-to-end design, implementation, and maintenance of systems for {job_role}.",
                "Write clean, idiomatic, and thoroughly tested production code.",
                "Collaborate cross-functionally across engineering teams and review architecture decisions."
            ]

        responsibilities_text = "\n".join(f"- {r}" for r in resp_list)
        fallback_jd = (
            f"### Role Overview ({job_role})\n"
            f"We are seeking a **{job_role}** to contribute to core engineering systems and product delivery.\n\n"
            f"### Key Responsibilities\n"
            f"{responsibilities_text}\n\n"
            f"### Technical Requirements & Skills\n"
            f"- Practical proficiency in **{core_tech}**.\n"
            f"- Understanding of algorithmic complexity, debugging, and automated testing."
        )

        return jsonify({
            "job_description": fallback_jd,
            "source": "template_fallback",
            "job_title": job_role,
            "company_name": domain_name
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500




@candidate_bp.route("/api/candidate/practice-interview", methods=["POST"])
@candidate_bp.route("/api/candidate/practice", methods=["POST"])
@require_auth
def create_candidate_practice_interview():
    """Create a new technical practice interview session tailored to the candidate's target role and JD."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({
                "success": False,
                "error": "Authentication required to start a practice interview. Please sign in.",
                "error_code": "AUTH_REQUIRED"
            }), 401
        _, resume_doc, skills = get_current_candidate(request)
        candidate_id = str(user.get("id") or user.get("_id"))
        candidate_name = user.get("full_name") or user.get("name") or "Candidate"
        candidate_email = user.get("email") or ""

        # Check wallet balance: candidate cannot go for practice interview if balance is 0 or negative
        cand_bal = get_user_wallet_balance(candidate_id)
        if cand_bal <= 0:
            return jsonify({
                "success": False,
                "error": "Insufficient balance. Your wallet balance is 0 credits. You cannot start a practice interview with zero balance. Please recharge your wallet to proceed.",
                "error_code": "INSUFFICIENT_CREDITS",
                "availableCredits": 0.0
            }), 402

        job_role = ""
        job_description = ""
        content_type = request.headers.get("content-type", "").lower()

        if "multipart/form-data" in content_type:
            job_role = request.form.get("job_role") or request.form.get("jobRole") or ""
            job_description = request.form.get("job_description") or request.form.get("jobDescription") or ""
            file = request.files.get("file") or request.files.get("jd_file")
            if file and not job_description:
                job_description = file.read().decode("utf-8", errors="ignore")
        else:
            data = request.get_json(silent=True) or {}
            job_role = data.get("job_role") or data.get("jobRole") or ""
            job_description = data.get("job_description") or data.get("jobDescription") or ""

        target_role = str(job_role).strip() or (skills[0] + " Engineer" if skills else "Full-Stack Software Engineer")
        target_jd = str(job_description).strip() or f"Practice technical screening for {target_role} role focusing on core architectures, data structures, and engineering problem solving."

        session_id = str(uuid.uuid4())
        job_id = "job-" + uuid.uuid4().hex[:8]
        now = datetime.now(timezone.utc)

        session_record = {
            "id": session_id,
            "session_id": session_id,
            "job_id": job_id,
            "org_id": "org-progeni-atlas-default",
            "candidate_id": candidate_id,
            "candidate_name": candidate_name,
            "candidate_email": candidate_email,
            "job_title": target_role,
            "role_title": target_role,
            "company_name": "Progeni Atlas Assessment Drive",
            "session_type": "mock",
            "status": "scheduled",
            "current_stage": "intro",
            "agent_state": "ready",
            "scheduled_at": now.isoformat(),
            "scheduled_time": "Immediate Practice",
            "duration_minutes": 10,
            "config": {
                "is_practice": True,
                "job_role": target_role,
                "job_description": target_jd[:2500]
            },
            "created_at": now.isoformat(),
            "updated_at": now.isoformat()
        }

        db = get_mongo_db()
        if db is not None:
            db.interview_sessions.insert_one(session_record)

        return jsonify({
            "session_id": session_id,
            "job_id": job_id,
            "target_url": f"/candidate/interview/{session_id}/lobby",
            "status": "ready"
        }), 201
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500




@candidate_bp.route("/api/candidate/practice/generate-drill", methods=["POST"])
@require_auth
def candidate_generate_drill():
    """Dynamically generate an authentic practice drill for any technology or topic on demand."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        data = request.get_json(silent=True) or {}
        skill = (data.get("skill") or data.get("skill_name") or data.get("topic") or "System Architecture").strip()
        category = data.get("category")
        difficulty = data.get("difficulty", "INTERMEDIATE")
        drill = generate_dynamic_drill(skill, target_category=category, difficulty=difficulty)
        return jsonify({
            "success": True,
            "drill": drill
        }), 201
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


PRACTICE_MONGO_COLLECTION = "practice_sessions"
PRACTICE_MAX_TURNS = 2


def generate_dynamic_drill(skill_name: str, target_category: str = None, difficulty: str = "INTERMEDIATE") -> dict:
    """Dynamically synthesize a new practice drill for a technical skill using LLM or domain synthesis and persist to MongoDB."""
    skill_clean = str(skill_name).strip()
    slug = re.sub(r'[^a-z0-9]+', '-', skill_clean.lower()).strip('-')
    drill_id = f"drill-gen-{slug}"

    db = get_mongo_db()
    if db is not None:
        try:
            existing = db[DRILL_CATALOG_COLLECTION].find_one({"$or": [{"id": drill_id}, {"match_skills": skill_clean.lower()}]})
            if existing:
                existing.pop("_id", None)
                return existing
        except Exception:
            pass

    drill_data = None
    try:
        from app.services import llm_service
        sys_msg = (
            "You are a Principal Engineering Interviewer and Staff Curriculum Architect. "
            "Generate an authentic, highly rigorous practice interview drill for the given technical skill. "
            "Return STRICT JSON only without Markdown fences:\n"
            "{\n"
            f'  "id": "{drill_id}",\n'
            '  "title": "<Concise, professional drill title>",\n'
            '  "category": "SYSTEM_DESIGN" | "BACKEND" | "FRONTEND" | "DATABASE_INTERNALS" | "DISTRIBUTED_SYSTEMS" | "DEVOPS" | "AI_ML" | "DATA_STRUCTURES",\n'
            f'  "difficulty": "{difficulty}",\n'
            '  "estimatedMinutes": 10,\n'
            '  "coreSkillsTested": ["<Skill 1>", "<Skill 2>", "<Skill 3>"],\n'
            '  "description": "<1-2 sentence real-world production engineering description>",\n'
            '  "sampleStarterQuestion": "<Probing, scenario-based interview question testing deep architecture and tradeoffs>"\n'
            "}"
        )
        user_msg = f"Generate an in-depth practice drill for the technical skill: '{skill_clean}'. Category hint: {target_category or 'TECHNICAL'}."
        raw_resp = llm_service.call_llm(user_msg, system=sys_msg, temperature=0.3)
        parsed = llm_service._json_from(raw_resp) if hasattr(llm_service, "_json_from") else json.loads(raw_resp)
        if isinstance(parsed, dict) and parsed.get("title") and parsed.get("sampleStarterQuestion"):
            drill_data = parsed
    except Exception as llm_err:
        print(f"[generate_dynamic_drill LLM fallback] {llm_err}")

    if not drill_data:
        cat = target_category or "SYSTEM_DESIGN"
        drill_data = {
            "id": drill_id,
            "title": f"{skill_clean} Architecture, Protocols & Production Scaling",
            "category": cat,
            "difficulty": difficulty,
            "estimatedMinutes": 10,
            "coreSkillsTested": [skill_clean, "Concurrency & Latency", "Failure Modes & Edge Cases"],
            "description": f"Deep architectural exploration of {skill_clean} under high-throughput production workloads, fault tolerance, and concurrency.",
            "sampleStarterQuestion": f"In a mission-critical system leveraging {skill_clean}, walk me through how you design for high concurrency, handle network partition failures, and minimize tail latency.",
        }

    drill_data["match_skills"] = [skill_clean.lower(), slug]
    drill_data["recommendedReason"] = f"Dynamically synthesized for your {skill_clean} background"
    drill_data["active"] = True
    now = datetime.now(timezone.utc)
    drill_data["created_at"] = now
    drill_data["updated_at"] = now

    if db is not None:
        try:
            db[DRILL_CATALOG_COLLECTION].update_one({"id": drill_data["id"]}, {"$set": drill_data}, upsert=True)
            skill_id = _catalog_id(skill_clean)
            if skill_id:
                db[SKILL_CATALOG_COLLECTION].update_one(
                    {"id": skill_id},
                    {"$setOnInsert": {
                        "id": skill_id,
                        "name": skill_clean,
                        "category": drill_data.get("category", "General"),
                        "aliases": [slug],
                        "active": True,
                        "created_at": now,
                        "updated_at": now
                    }},
                    upsert=True
                )
        except Exception as save_err:
            print(f"[save dynamic drill error] {save_err}")

    drill_data.pop("_id", None)
    if isinstance(drill_data.get("created_at"), datetime):
        drill_data["created_at"] = drill_data["created_at"].isoformat()
    if isinstance(drill_data.get("updated_at"), datetime):
        drill_data["updated_at"] = drill_data["updated_at"].isoformat()

    return drill_data


def build_personalized_drills_for_candidate(
    skills: list[str], resume_doc: dict = None, past_sessions: list = None,
    drill_catalog: list[dict] | None = None,
) -> list[dict]:
    """Select drills from the live catalog using candidate skills and growth areas, dynamically synthesizing missing drills."""
    skills_lower = {str(s).lower().strip() for s in (skills or []) if s}
    active_catalog = drill_catalog if drill_catalog is not None else get_active_drills()

    # Track past growth areas where user scored < 80
    weak_categories = set()
    if past_sessions:
        for s in past_sessions:
            score = s.get("score")
            cat = s.get("category")
            if cat and isinstance(score, (int, float)) and score < 80:
                weak_categories.add(cat)

    selected = []
    seen_ids = set()

    # Dynamically synthesize drills for candidate skills that have no matches in the catalog
    unmatched_skills = [
        sk for sk in (skills or [])
        if sk and not any(
            str(sk).lower().strip() in [ms.lower() for ms in d.get("match_skills", [])]
            for d in active_catalog
        )
    ]
    for un_skill in unmatched_skills[:2]:
        try:
            gen_drill = generate_dynamic_drill(un_skill)
            if gen_drill and gen_drill.get("id") not in seen_ids:
                selected.append(gen_drill)
                seen_ids.add(gen_drill["id"])
        except Exception:
            pass

    # Score each catalog drill based on how well it matches the candidate's skills
    scored_drills = []
    for drill in active_catalog:
        match_count = 0
        matched_skill_name = None
        for ms in drill.get("match_skills", []):
            if ms in skills_lower or any(ms in sk for sk in skills_lower):
                match_count += 1
                if not matched_skill_name:
                    matched_skill_name = ms.title()

        # Bonus if in a category the candidate previously struggled with
        if drill.get("category") in weak_categories:
            match_count += 2

        scored_drills.append((match_count, matched_skill_name, drill))

    # Sort descending by match relevance
    scored_drills.sort(key=lambda x: -x[0])

    # Guarantee at least 1 drill per major category for balanced readiness
    category_drills = {}
    for match_count, matched_skill, drill in scored_drills:
        cat = drill.get("category")
        if cat not in category_drills:
            category_drills[cat] = (matched_skill, drill)

    for cat, (matched_skill, drill) in category_drills.items():
        if drill["id"] not in seen_ids:
            item = dict(drill)
            if cat in weak_categories:
                item["recommendedReason"] = f"Triggered by your recent interview growth area in {cat.replace('_', ' ').title()}"
            elif matched_skill:
                item["recommendedReason"] = f"Customized for your {matched_skill} resume background"
            selected.append(item)
            seen_ids.add(drill["id"])

    # Fill up to 7-9 drills from the highest-matching remaining items
    for match_count, matched_skill, drill in scored_drills:
        if drill["id"] not in seen_ids and len(selected) < 9:
            item = dict(drill)
            if matched_skill:
                item["recommendedReason"] = f"Matched to your {matched_skill} experience"
            selected.append(item)
            seen_ids.add(drill["id"])

    return selected


def get_candidate_personalized_drills(user_id: str, force_refresh: bool = False) -> list[dict]:
    """Build personalized drills from the current catalog (no stale per-user cache)."""
    db = get_mongo_db()

    # Resolve candidate profile & active resume
    user = None
    resume_doc = None
    if db is not None:
        try:
            user = db.users.find_one({"$or": [{"_id": user_id}, {"id": user_id}]})
            resume_doc = db.candidate_resumes.find_one({"candidate_id": user_id, "is_active": True})
        except Exception:
            pass

    skills = []
    if user and user.get("skills_summary"):
        skills.extend(user.get("skills_summary"))
    if resume_doc and resume_doc.get("extracted_skills"):
        skills.extend(resume_doc.get("extracted_skills"))

    past_sessions = _load_practice_sessions(user_id)
    return build_personalized_drills_for_candidate(
        skills,
        resume_doc=resume_doc,
        past_sessions=past_sessions,
        drill_catalog=get_active_drills(),
    )




def _get_mongo_collection():
    """Return the practice_sessions collection using the shared MongoClient."""
    db = get_mongo_db()
    if db is None:
        return None
    return db[PRACTICE_MONGO_COLLECTION]


def _load_practice_sessions(user_id: str) -> list[dict]:
    """All persisted sessions for a candidate, newest first. Memoized per request."""
    cache_key = f"_practice_sessions_{user_id}"
    cached = getattr(g, cache_key, None)
    if cached is not None:
        return cached
    col = _get_mongo_collection()
    if col is None:
        result = []
    else:
        try:
            cursor = col.find({"userId": user_id}).sort("completedAt", -1)
            result = list(cursor)
        except Exception:
            traceback.print_exc()
            result = []
    try:
        setattr(g, cache_key, result)
    except Exception:
        pass
    return result


def _build_practice_stats(sessions: list[dict]) -> dict:
    """Derive candidate stats from persisted sessions only.

    Returns zeroes rather than placeholder numbers when there is no history,
    so the UI never displays invented performance data.
    """
    if not sessions:
        return {
            "totalDrillsCompleted": 0,
            "averageScore": 0,
            "totalPracticeMinutes": 0,
            "readinessPercentage": 0,
            "categoryBreakdown": {},
        }

    scores = [s.get("score") for s in sessions if isinstance(s.get("score"), (int, float))]
    total_minutes = sum(s.get("durationSeconds", 0) or 0 for s in sessions) / 60.0

    category_totals: dict[str, float] = {}
    for s in sessions:
        category = s.get("category")
        score = s.get("score")
        if category and isinstance(score, (int, float)):
            category_totals[category] = category_totals.get(category, 0.0) + score

    total_scored = sum(category_totals.values())
    breakdown = {
        category: round(total / total_scored * 100)
        for category, total in sorted(category_totals.items(), key=lambda kv: -kv[1])
    }

    average = round(sum(scores) / len(scores)) if scores else 0
    return {
        "totalDrillsCompleted": len(sessions),
        "averageScore": average,
        "totalPracticeMinutes": round(total_minutes),
        "readinessPercentage": average,
        "categoryBreakdown": breakdown,
    }


@candidate_bp.route("/api/v1/practice/drills", methods=["GET"])
@require_auth
def get_practice_drills():
    """List personalized practice drills dynamically generated for caller's resume & skills."""
    try:
        category = request.args.get("category", "ALL").upper()
        difficulty = request.args.get("difficulty", "ALL").upper()
        search = request.args.get("search", "").strip().lower()
        force_refresh = request.args.get("refresh", "false").lower() in ("true", "1")

        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401

        user_id = str(user.get("id") or user.get("_id"))
        sessions = _load_practice_sessions(user_id)

        # Retrieve or synthesize drills tailored to this student's skills & resume
        candidate_drills = get_candidate_personalized_drills(user_id, force_refresh=force_refresh)

        filtered = list(candidate_drills)
        if category != "ALL":
            filtered = [d for d in filtered if d.get("category") == category]
        if difficulty != "ALL":
            filtered = [d for d in filtered if d.get("difficulty") == difficulty]
        if search:
            def matches(drill: dict) -> bool:
                haystack = " ".join(
                    [
                        str(drill.get("title", "")),
                        str(drill.get("description", "")),
                        " ".join(drill.get("coreSkillsTested", []) or []),
                        " ".join(drill.get("match_skills", []) or []),
                    ]
                ).lower()
                return search in haystack

            filtered = [d for d in filtered if matches(d)]
            if not filtered and category == "ALL" and difficulty == "ALL" and len(search) > 1:
                # Skill-specific deep links (/candidate/practice?skill=React) can
                # hit zero matches even though the candidate would benefit from a
                # drill. Synthesize one on demand — generate_dynamic_drill is
                # cached in the catalog, so the cost is paid once per skill.
                try:
                    dynamic = generate_dynamic_drill(search)
                    if dynamic:
                        filtered = [dynamic]
                except Exception:
                    traceback.print_exc()

        best_by_drill: dict[str, float] = {}
        for session in sessions:
            drill_id = session.get("drillId")
            score = session.get("score")
            if not drill_id or not isinstance(score, (int, float)):
                continue
            best_by_drill[drill_id] = max(best_by_drill.get(drill_id, 0), float(score))

        # Recommend the weakest attempted drill the candidate has not mastered.
        attempted_scores = [
            s["score"] for s in sessions if isinstance(s.get("score"), (int, float))
        ]
        target_score = (
            round(sum(attempted_scores) / len(attempted_scores)) if attempted_scores else 80
        )

        drills = []
        for drill in filtered:
            item = {
                k: v for k, v in drill.items()
                if k not in (
                    "userBestScore", "recommendedReason", "candidate_id", "_id",
                    "active", "created_at", "updated_at", "updated_by",
                )
            }
            best = best_by_drill.get(drill["id"])
            if best is not None:
                item["userBestScore"] = round(best)
            if best is not None and best < target_score:
                item["recommendedReason"] = f"Strengthen identified growth area in {drill.get('title')}"
            else:
                item["recommendedReason"] = drill.get("recommendedReason") or "Targeted for your career growth"
            drills.append(item)

        return jsonify({
            "success": True,
            "drills": drills,
            "stats": _build_practice_stats(sessions),
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@candidate_bp.route("/api/v1/practice/sessions/evaluate-turn", methods=["POST"])
@require_auth
def evaluate_practice_turn():
    """Score a candidate answer with the real LLM and return a follow-up question.

    No heuristic fallback: if every configured LLM provider fails this returns
    502 rather than a fabricated score, consistent with app/services/llm_service.py.
    """
    try:
        from app.services.llm_service import LLMError, evaluate_answer
    except ImportError as exc:
        traceback.print_exc()
        return jsonify({
            "success": False,
            "error": "Evaluation service unavailable",
            "detail": str(exc),
        }), 503

    data = request.get_json(silent=True) or {}

    user = getattr(g, "user", None)
    if not user:
        user, _, _ = get_current_candidate(request)
    user_id = str(user.get("id") or user.get("_id")) if user else None
    if user_id and get_user_wallet_balance(user_id) <= 0:
        return jsonify({
            "success": False,
            "error": "Insufficient wallet balance. Your balance is 0 credits. Please recharge your wallet to continue practice.",
            "error_code": "INSUFFICIENT_CREDITS",
            "availableCredits": 0.0
        }), 402

    drill_id = data.get("drillId")
    drill = get_active_drill_by_id(drill_id) if drill_id else None
    if drill is None:
        return jsonify({"success": False, "error": f"Unknown drill '{drill_id}'"}), 404

    turn_index = data.get("turnIndex", 1)
    try:
        turn_index = int(turn_index)
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "turnIndex must be an integer"}), 400

    if turn_index < 1 or turn_index > PRACTICE_MAX_TURNS:
        return jsonify({
            "success": False,
            "error": f"turnIndex must be between 1 and {PRACTICE_MAX_TURNS}",
        }), 400

    answer = str(data.get("candidateAnswer", "") or "").strip()
    if not answer:
        return jsonify({"success": False, "error": "candidateAnswer is required"}), 400

    question = str(data.get("questionContext", "") or "").strip() or drill["sampleStarterQuestion"]

    try:
        evaluation = evaluate_answer(
            question=question,
            expected_concepts=list(drill.get("coreSkillsTested", []) or []),
            answer=answer,
            job_description=drill.get("description"),
            turn_index=turn_index,
        )
    except LLMError as exc:
        traceback.print_exc()
        return jsonify({
            "success": False,
            "error": "Scoring model is unavailable. Please retry shortly.",
            "detail": str(exc),
        }), 502
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "Failed to evaluate answer"}), 500

    is_final_turn = turn_index >= PRACTICE_MAX_TURNS
    follow_up = None if is_final_turn else evaluation.recommended_follow_up
    if follow_up:
        follow_up = str(follow_up).strip()

    feedback = evaluation.evaluator_notes or ""
    if evaluation.missing_concepts:
        feedback = f"{feedback}\n\nNot yet covered: {', '.join(evaluation.missing_concepts)}."

    return jsonify({
        "success": True,
        "evaluation": {
            "turnIndex": turn_index,
            "question": question,
            "userAnswer": answer,
            "scores": {
                "relevance": round(evaluation.relevance_score, 1),
                "depth": round(evaluation.depth_score, 1),
                "correctness": round(evaluation.correctness_score, 1),
            },
            "feedback": feedback,
            "followUpQuestion": follow_up,
            "isFinalTurn": is_final_turn,
            "modelUsed": evaluation.model_used,
        },
    }), 200


@candidate_bp.route("/api/v1/practice/sessions/finalize", methods=["POST"])
@require_auth
def finalize_practice_session():
    """Persist a completed drill session and return the updated stats."""
    data = request.get_json(silent=True) or {}
    drill_id = data.get("drillId")
    drill = get_active_drill_by_id(drill_id) if drill_id else None
    if drill is None:
        return jsonify({"success": False, "error": f"Unknown drill '{drill_id}'"}), 404

    turns = data.get("turns") or []
    if not isinstance(turns, list):
        return jsonify({"success": False, "error": "turns must be a list"}), 400

    scores = [
        t.get("scores", {}).get(k)
        for t in turns
        if isinstance(t, dict)
        for k in ("relevance", "depth", "correctness")
        if isinstance(t.get("scores", {}).get(k), (int, float))
    ]
    if not scores:
        return jsonify({
            "success": False,
            "error": "Cannot finalize a session with no scored turns",
        }), 400

    # LLM scores are 0-10; the UI presents them as a 0-100 percentage.
    overall = round(sum(scores) / len(scores) * 10)
    duration_seconds = max(0, int(data.get("durationSeconds") or 0))

    session_doc = {
        "userId": str(g.user["id"]),
        "userEmail": g.user.get("email"),
        "drillId": drill_id,
        "drillTitle": drill.get("title"),
        "category": drill.get("category"),
        "difficulty": drill.get("difficulty"),
        "score": overall,
        "durationSeconds": duration_seconds,
        "turns": turns,
        "completedAt": datetime.now(timezone.utc),
    }

    collection = _get_mongo_collection()
    if collection is None:
        return jsonify({
            "success": False,
            "error": "Practice storage is unavailable; this session was not saved.",
        }), 503

    try:
        collection.insert_one(session_doc)
    except Exception:
        traceback.print_exc()
        return jsonify({
            "success": False,
            "error": "Failed to save practice session",
        }), 500

    sessions = _load_practice_sessions(str(g.user["id"]))
    return jsonify({
        "success": True,
        "message": "Practice session finalized and readiness score updated.",
        "drillId": drill_id,
        "score": overall,
        "turnsProcessed": len(turns),
        "stats": _build_practice_stats(sessions),
    }), 200


@candidate_bp.route("/api/candidate/practice/history", methods=["GET"])
@require_auth
def get_candidate_practice_history():
    """Retrieve all past practice sessions and drills with evaluation scores for the logged-in candidate."""
    try:
        user = getattr(g, "user", None)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        user_id = str(user.get("id") or user.get("_id"))
        
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": True, "attempts": [], "practice_interviews": [], "stats": {}}), 200

        # 1. Fetch practice drills from practice_sessions collection
        cursor = db.practice_sessions.find({
            "$or": [{"userId": user_id}, {"userId": str(user_id)}, {"candidateId": user_id}, {"candidate_id": user_id}]
        }).sort("completedAt", -1).limit(50)
        
        attempts = []
        for doc in cursor:
            completed_val = doc.get("completedAt")
            if hasattr(completed_val, "isoformat"):
                c_str = completed_val.isoformat()
            else:
                c_str = str(completed_val or "")
            attempts.append({
                "id": str(doc.get("_id") or doc.get("id")),
                "drillId": doc.get("drillId"),
                "drillTitle": doc.get("drillTitle") or "Technical Practice Drill",
                "category": doc.get("category") or "TECHNICAL",
                "difficulty": doc.get("difficulty") or "MEDIUM",
                "score": doc.get("score") or 0,
                "durationSeconds": doc.get("durationSeconds") or 0,
                "turns": doc.get("turns") or [],
                "completedAt": c_str
            })
        
        # 2. Fetch practice mock interviews from interview_sessions
        mock_cursor = db.interview_sessions.find({
            "$or": [
                {"candidate_id": user_id, "session_type": "mock"},
                {"candidate_id": user_id, "config.is_practice": True},
                {"userId": user_id, "session_type": "mock"},
                {"userId": user_id, "config.is_practice": True}
            ]
        }).sort("created_at", -1).limit(20)
        
        practice_interviews = []
        for m in mock_cursor:
            m_id = str(m.get("id") or m.get("_id"))
            score = m.get("total_score") or m.get("score")
            practice_interviews.append({
                "sessionId": m_id,
                "roleTitle": m.get("role_title") or m.get("job_title") or "Technical Practice Interview",
                "companyName": m.get("company_name") or "Progeni Atlas Practice Drive",
                "status": m.get("status") or "scheduled",
                "scheduledAt": m.get("scheduled_at") or m.get("created_at"),
                "completedAt": m.get("completed_at") or m.get("ended_at"),
                "score": round(float(score)) if score is not None else None,
                "recommendation": m.get("final_recommendation"),
                "reportUrl": f"/candidate/interview/{m_id}/report",
                "lobbyUrl": f"/candidate/interview/{m_id}/lobby",
                "durationMinutes": m.get("duration_minutes", 10)
            })
        
        # 3. Calculate practice stats
        sessions_list = _load_practice_sessions(user_id)
        stats = _build_practice_stats(sessions_list)
        
        return jsonify({
            "success": True,
            "attempts": attempts,
            "practice_interviews": practice_interviews,
            "stats": stats
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500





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
