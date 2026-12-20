from __future__ import annotations

import json
import os
import re
import time
import traceback
import uuid
from datetime import datetime, timezone, timedelta

from bson import ObjectId
from flask import request, jsonify, g, send_from_directory, Response, redirect

from app.services.object_store import resume_store_from_env

from core.http_utils import generic_500
from core.db import get_mongo_db
from core.security import _authenticate_request, resolve_user, require_auth, link_candidate_records_by_email
from core.context import get_current_candidate
from core.constants import BASE_DIR, UPLOAD_DIR, TECH_SKILLS_TAXONOMY
from core.wallet import get_demo_quota, get_user_wallet_balance, is_demo_session
from app.interview.core.scoring import resolve_recommendation
from app.interview.session_helpers import derive_job_context, session_has_scored_answers
from core.catalog import (
    DRILL_CATALOG_COLLECTION, SKILL_CATALOG_COLLECTION,
    get_active_drill_by_id, get_active_drills,
    get_active_skill_names, _catalog_rows, _catalog_id,
)
from app.services.llm_service import LLMError, evaluate_answer
from routes.candidate.blueprint import candidate_bp
from routes.candidate.practice import _build_practice_stats, _load_practice_sessions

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


_BACKFILL_CACHE: dict[str, float] = {}
_BACKFILL_TTL_SEC = 300.0


def backfill_completed_session_notifications(db, user: dict | None) -> int:
    """Idempotently restore missing completion notices for the caller's sessions."""
    if db is None:
        return 0
    user = user if isinstance(user, dict) else {}
    user_id = str(user.get("id") or user.get("_id") or "").strip()
    email = str(user.get("email") or "").strip().lower()
    cache_key = f"{user_id}:{email}"
    now_mono = time.monotonic()
    last_checked = _BACKFILL_CACHE.get(cache_key)
    if last_checked is not None and (now_mono - last_checked) < _BACKFILL_TTL_SEC:
        return 0
    _BACKFILL_CACHE[cache_key] = now_mono
    if len(_BACKFILL_CACHE) > 2048:
        _BACKFILL_CACHE.clear()
        _BACKFILL_CACHE[cache_key] = now_mono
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
    is_demo = is_demo_session(s)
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
    """Return the authenticated API download URL or presigned R2/S3 entry point."""
    if not resume_doc or (not resume_doc.get("file_url") and not resume_doc.get("storage_key")):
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
        storage_key = str(doc.get("storage_key") or "").strip()
        file_name = secure_filename(os.path.basename(str(doc.get("file_name") or "resume.pdf"))) or "resume.pdf"
        mime_type = doc.get("mime_type") or "application/octet-stream"

        if storage_key:
            store = resume_store_from_env()
            presigned = store.url(storage_key, expires=900)
            if presigned:
                if (request.args.get("format") or "").lower() == "json":
                    return jsonify({"url": presigned, "fileName": file_name, "expiresInSeconds": 900}), 200
                resp = redirect(presigned, code=302)
                resp.headers["Cache-Control"] = "private, no-store"
                return resp
            data = store.get(storage_key)
            if data is not None:
                return Response(
                    data,
                    status=200,
                    mimetype=mime_type,
                    headers={
                        "Content-Disposition": f'inline; filename="{file_name}"',
                        "Cache-Control": "private, no-store",
                    },
                )
            return jsonify({"error": "Resume file not found"}), 404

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


def _scheduled_session_is_stale(session: dict, now: datetime) -> bool:
    """A scheduled slot that passed hours ago must not stay "upcoming"."""
    status = str(session.get("status") or "").strip().lower()
    if status in ("in_progress", "active", "live", "ongoing", "started"):
        return False
    raw = session.get("scheduled_at") or session.get("scheduled_time") or session.get("created_at")
    if not raw:
        return False
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt < now - timedelta(hours=2)
    except (TypeError, ValueError):
        return False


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
        now = datetime.now(timezone.utc)
        # One pass over the same 40 sessions: first live/non-stale non-terminal
        # for upcoming, first five publishable completed/evaluated for recents.
        for session in sessions:
            status = str(session.get("status") or "").strip().lower()
            if (
                upcoming is None
                and status not in terminal_statuses
                and not _scheduled_session_is_stale(session, now)
            ):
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
            readiness_basis = f"Average of {len(scored_values)} scored interview{'s' if len(scored_values) != 1 else ''}"
        elif stats.get("totalDrillsCompleted", 0) > 0 and stats.get("readinessPercentage") is not None:
            readiness_score = round(float(stats["readinessPercentage"]))
            _drills = int(stats.get("totalDrillsCompleted") or 0)
            readiness_basis = f"Average of {_drills} practice drill{'s' if _drills != 1 else ''}"
        else:
            readiness_score = None
            readiness_basis = None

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
                "readinessBasis": readiness_basis,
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

