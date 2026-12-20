from __future__ import annotations

import os
import uuid
import time
import io
import re
import traceback
from datetime import datetime, timezone, timedelta
from typing import Any

from flask import request, jsonify, g, Response

from core.http_utils import generic_500, safe_log_tag
from core.db import get_mongo_db
from core.security import (
    _authenticate_request, resolve_user, require_auth,
    send_interview_invite_email_smtp, send_candidate_decision_email_smtp,
    send_team_invite_email_smtp,
)
from core.context import get_current_recruiter
from core.wallet import get_user_wallet_balance
from app.interview.core.params import generate_dynamic_interview_parameters
from core.industry_taxonomy import (
    INDUSTRY_TAXONOMY_VERSION,
    canonicalize_industry,
    industry_display,
    industry_options,
)
from routes.recruiter.blueprint import recruiter_bp
from routes.recruiter.constants import (
    DEFAULT_RUBRIC_WEIGHTS,
    INDUSTRY_ROLE_BLUEPRINTS,
    RUBRIC_WEIGHT_KEYS,
    STANDARD_COMPETENCY_TAXONOMY,
    is_valid_rubric_weights,
)
from routes.recruiter.jobs_scheduling import get_recruiter_dashboard

@recruiter_bp.route("/api/recruiter/invite-candidate", methods=["POST"])
def invite_candidate_screening():
    """Invite a candidate for an AI screening interview session linked to current recruiter."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"error": "Recruiter authentication required."}), 401

        recruiter_id = str(user.get("id") or user.get("_id"))
        recruiter_email = user.get("email", "").strip().lower()
        org_id = str(user.get("org_id")) if user.get("org_id") else None

        # Check recruiter wallet balance: recruiter cannot schedule interview if balance is 0 or negative
        recruiter_bal = get_user_wallet_balance(recruiter_id, org_id)
        if recruiter_bal <= 0:
            return jsonify({
                "success": False,
                "error": "Insufficient wallet balance. Your balance is 0 credits. Recruiters cannot schedule interviews with zero balance. Please recharge your account in Billing.",
                "error_code": "INSUFFICIENT_CREDITS",
                "availableCredits": 0.0
            }), 402

        data = request.get_json() or {}
        candidate_email = data.get("candidateEmail", "").strip().lower()
        candidate_name = data.get("candidateName", "").strip() or candidate_email.split("@")[0].title()
        job_profile_id = data.get("jobProfileId", "").strip()
        role = data.get("role", "").strip() or "Software Engineer"
        jd = data.get("jd", "").strip()
        interview_date = data.get("interviewDate", "")
        interview_time = data.get("interviewTime", "")

        if not candidate_email:
            return jsonify({"error": "Candidate email address is required."}), 400

        db = get_mongo_db()

        # Find candidate if already registered
        cand_user = db.users.find_one({"email": candidate_email}) if db is not None else None
        candidate_id = str(cand_user.get("id") or cand_user.get("_id")) if cand_user else str(uuid.uuid4())

        # If job profile exists, pull details
        job_doc = None
        if db is not None and job_profile_id:
            job_doc = db.job_profiles.find_one({"$or": [{"id": job_profile_id}, {"_id": job_profile_id}]})
            if job_doc:
                role = job_doc.get("title") or role
                if not jd:
                    jd = job_doc.get("job_description", "")

        # Determine organization / company name and canonical industry context
        company_name = user.get("company_name") or user.get("org_name") or user.get("companyName") or user.get("organization") or "Progeni Atlas Hiring Partner"
        org_doc = None
        if org_id and db is not None:
            try:
                org_doc = db.organizations.find_one({"$or": [{"id": org_id}, {"_id": org_id}]})
                if org_doc and org_doc.get("name"):
                    company_name = org_doc.get("name")
            except Exception:
                pass

        raw_industry = ""
        if org_doc:
            raw_industry = org_doc.get("industry_code") or org_doc.get("industry") or ""
        industry_context = industry_display(raw_industry)
        session_jd = jd[:2500] if jd else ""
        if industry_context:
            session_jd = f"Industry context: {industry_context}\n{session_jd}"

        session_id = str(uuid.uuid4())
        invitation_id = str(uuid.uuid4())
        notif_id = str(uuid.uuid4())
        now = datetime.now(timezone.utc)
        now_iso = f"{interview_date}T{interview_time}:00Z" if (interview_date and interview_time) else now.isoformat()
        frontend_base = os.environ.get("FRONTEND_BASE_URL", "http://localhost:3000").rstrip("/")
        invite_url = f"{frontend_base}/candidate/interview/{session_id}"

        # Recruiter determines interview duration (default 30 minutes)
        custom_duration = data.get("durationMinutes") or data.get("duration_minutes") or data.get("duration")
        if custom_duration:
            try:
                duration_minutes = int(custom_duration)
            except (ValueError, TypeError):
                duration_minutes = 30
        elif job_doc and job_doc.get("duration_minutes"):
            duration_minutes = int(job_doc.get("duration_minutes"))
        else:
            duration_minutes = 30

        session_record = {
            "id": session_id,
            "session_id": session_id,
            "recruiter_id": recruiter_id,
            "recruiter_email": recruiter_email,
            "org_id": org_id,
            "company_name": company_name,
            "candidate_id": candidate_id,
            "candidate_name": candidate_name,
            "candidate_email": candidate_email,
            "job_profile_id": job_profile_id or None,
            "target_position": role,
            "job_title": role,
            "role_title": role,
            "department": (job_doc and job_doc.get("department")) or "Engineering",
            "skills": (job_doc and job_doc.get("skills_required")) or ["Technical Interview"],
            "status": "scheduled",
            "student_status": "inprocess",
            "current_stage": "intro",
            "agent_state": "ready",
            "scheduled_at": now_iso,
            "scheduled_date": interview_date or now.strftime("%Y-%m-%d"),
            "scheduled_time": interview_time or "10:00",
            "duration_minutes": duration_minutes,
            "config": {
                "is_practice": False,
                "job_role": role,
                "job_description": session_jd,
                "industry": industry_context,
                "industry_code": raw_industry,
            },
            "created_at": now.isoformat(),
            "updated_at": now.isoformat()
        }

        invitation_record = {
            "id": invitation_id,
            "session_id": session_id,
            "sessionId": session_id,
            "candidate_id": candidate_id,
            "candidate_email": candidate_email,
            "candidate_name": candidate_name,
            "recruiter_id": recruiter_id,
            "recruiter_email": recruiter_email,
            "org_id": org_id,
            "job_title": role,
            "company_name": company_name,
            "org_name": company_name,
            "session_type": "TECHNICAL",
            "status": "PENDING",
            "message": f"You have been invited for a {role} screening interview.",
            "scheduled_at": now_iso,
            "scheduled_date": interview_date or now.strftime("%Y-%m-%d"),
            "scheduled_time": interview_time or "10:00",
            "duration_minutes": duration_minutes,
            "invite_url": invite_url,
            "expires_at": (now + timedelta(days=7)).isoformat(),
            "created_at": now.isoformat(),
            "updated_at": now.isoformat()
        }

        scheduled_info = f" on {interview_date} at {interview_time}" if (interview_date and interview_time) else ""
        notification_record = {
            "id": notif_id,
            "candidate_id": candidate_id,
            "candidate_email": candidate_email,
            "notification_type": "interview_invited",
            "title": f"Interview Invitation: {role}",
            "body": f"You have been invited by {recruiter_email} ({company_name}) for a {role} interview{scheduled_info}.",
            "payload": {
                "sessionId": session_id,
                "session_id": session_id,
                "invitationId": invitation_id,
                "jobTitle": role,
                "companyName": company_name,
                "inviteUrl": invite_url,
                "scheduledAt": now_iso,
                "type": "interview_invited"
            },
            "is_read": False,
            "read_at": None,
            "created_at": now.isoformat()
        }

        if db is not None:
            db.interview_sessions.insert_one(session_record)
            db.interview_invitations.insert_one(invitation_record)
            db.candidate_notifications.insert_one(notification_record)
            try:
                db.notifications.insert_one(notification_record)
            except Exception:
                pass
            if job_profile_id:
                db.job_profiles.update_one(
                    {"$or": [{"id": job_profile_id}, {"_id": job_profile_id}]},
                    {"$inc": {"applicants_count": 1}}
                )

        print(f"[RECRUITER INVITE] AI Interview invite, invitation record, and notification created for {safe_log_tag(candidate_email)} by recruiter {safe_log_tag(recruiter_email)}")

        # Send invitation email with the uploaded JD as an attachment
        email_delivered = False
        email_error = None
        try:
            email_delivered, email_error = send_interview_invite_email_smtp(
                to_email=candidate_email,
                candidate_name=candidate_name,
                role=role,
                company_name=company_name,
                invite_url=invite_url,
                interview_date=interview_date,
                interview_time=interview_time,
                recruiter_name=user.get("full_name") or user.get("name") or "Recruiting Team",
                recruiter_email=recruiter_email,
                jd_text=jd,
                duration_minutes=duration_minutes,
            )
        except Exception as mail_err:
            email_delivered = False
            email_error = str(mail_err)
            print(f"[INVITE EMAIL EXCEPTION] Failed to dispatch email to {safe_log_tag(candidate_email)}: {mail_err}")

        message = f"AI Screening invite dispatched to {candidate_email}."
        if not email_delivered:
            message = (f"Interview created for {candidate_email}, but the invitation email was NOT delivered: "
                       f"{email_error or 'email transport not configured'}")

        return jsonify({
            "success": True,
            "message": message,
            "sessionId": session_id,
            "invitationId": invitation_id,
            "inviteUrl": invite_url,
            "emailDelivered": bool(email_delivered),
            "emailError": email_error,
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@recruiter_bp.route("/api/recruiter/candidates/<candidate_id>/decision", methods=["POST"])
def update_candidate_decision(candidate_id):
    """Update candidate hiring status / student status (selected, rejected, inprocess, backout)."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"error": "Recruiter authentication required."}), 401

        data = request.get_json() or {}
        decision = str(data.get("decision") or data.get("status") or "inprocess").lower().strip()
        session_id = data.get("sessionId")
        if decision not in ("selected", "shortlisted", "rejected", "inprocess", "backout", "advanced_to_panel", "hire", "strong_hire", "no_hire"):
            return jsonify({"error": "Invalid decision value."}), 400

        # Tenant scoping: only sessions belonging to the caller's org (or owned by the caller)
        rec_id = str(user.get("id") or user.get("_id") or "")
        rec_email = str(user.get("email") or "").strip().lower()
        org_id = str(user.get("org_id") or "").strip()
        role = str(user.get("role", "")).lower()

        tenant_clauses = []
        if org_id:
            tenant_clauses.append({"org_id": org_id})
        if rec_id:
            tenant_clauses.append({"recruiter_id": rec_id})
        if rec_email:
            tenant_clauses.append({"recruiter_email": rec_email})
        if role in ("super_admin",):
            tenant_clauses = None  # platform admin may act across tenants
        if tenant_clauses == [] and role not in ("super_admin",):
            return jsonify({"error": "Your account is not attached to an organization workspace."}), 400

        db = get_mongo_db()
        if db is not None:
            base_query = {"$or": [{"candidate_id": candidate_id}, {"id": candidate_id}, {"_id": candidate_id}]}
            if session_id:
                base_query = {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]}
            if tenant_clauses is not None:
                update_query = {"$and": [base_query, {"$or": tenant_clauses}]}
            else:
                update_query = base_query

            result = db.interview_sessions.update_many(
                update_query,
                {"$set": {
                    "student_status": decision,
                    "hiring_status": decision,
                    "updated_at": datetime.now(timezone.utc).isoformat()
                }}
            )
            if session_id and result.matched_count == 0:
                return jsonify({"error": "Session not found or not accessible within your organization."}), 404

            sess_doc = db.interview_sessions.find_one(update_query)
            cand_id = str((sess_doc and sess_doc.get("candidate_id")) or candidate_id)
            cand_email = str((sess_doc and (sess_doc.get("candidate_email") or sess_doc.get("email"))) or "").strip().lower()
            cand_name = str((sess_doc and (sess_doc.get("candidate_name") or sess_doc.get("name"))) or "Candidate").strip()
            title_role = (data.get("role") or data.get("targetPosition") or (sess_doc and (sess_doc.get("job_title") or sess_doc.get("target_position"))) or "Technical Assessment").strip()
            notes = str(data.get("notes") or "").strip()
            company_name = user.get("company_name") or user.get("organization_name") or (sess_doc and sess_doc.get("company_name")) or "Progeni Atlas"

            # Fallback lookup in db.candidates if email still missing
            if not cand_email:
                cand_doc = db.candidates.find_one({"$or": [{"id": cand_id}, {"_id": cand_id}, {"candidate_id": cand_id}]})
                if cand_doc:
                    cand_email = cand_doc.get("email") or cand_doc.get("candidate_email") or ""
                    if not cand_name:
                        cand_name = cand_doc.get("fullName") or cand_doc.get("name") or "Candidate"
                    if title_role == "Technical Assessment":
                        title_role = cand_doc.get("targetPosition") or cand_doc.get("role") or title_role

            # Fallback lookup in db.users
            if not cand_email:
                user_doc = db.users.find_one({"$or": [{"id": cand_id}, {"_id": cand_id}, {"email": cand_id}]})
                if user_doc:
                    cand_email = user_doc.get("email") or ""
                    if not cand_name:
                        cand_name = user_doc.get("fullName") or user_doc.get("name") or "Candidate"

            if not cand_name:
                cand_name = "Candidate"

            # In-App Notification
            decision_label = "Selected for Next Steps" if decision in ("selected", "shortlisted", "advanced_to_panel", "hire", "strong_hire") else ("Application Status Update" if decision == "rejected" else f"Status: {decision.title()}")
            body_text = f"Congratulations! You have been shortlisted for {title_role}." if decision in ("selected", "shortlisted", "advanced_to_panel", "hire", "strong_hire") else (f"Thank you for interviewing for {title_role}. The team has updated your application status." if decision == "rejected" else f"Your status for {title_role} has been updated to {decision.title()}.")
            try:
                db.candidate_notifications.insert_one({
                    "id": str(uuid.uuid4()),
                    "candidate_id": cand_id,
                    "candidate_email": cand_email,
                    "notification_type": "decision_updated",
                    "title": decision_label,
                    "body": body_text,
                    "payload": {
                        "sessionId": str((sess_doc and (sess_doc.get("id") or sess_doc.get("_id"))) or session_id or ""),
                        "decision": decision,
                        "type": "decision_updated"
                    },
                    "is_read": False,
                    "created_at": datetime.now(timezone.utc).isoformat()
                })
            except Exception:
                pass

            # Automated Candidate Email Trigger on Hiring Decision
            email_sent = False
            if cand_email and decision in ("selected", "shortlisted", "advanced_to_panel", "rejected", "hire", "strong_hire"):
                try:
                    sent_ok, err_msg = send_candidate_decision_email_smtp(
                        to_email=cand_email,
                        candidate_name=cand_name,
                        role=title_role,
                        company_name=company_name,
                        decision=decision,
                        notes=notes
                    )
                    email_sent = bool(sent_ok)
                    # Log email dispatch to db.email_dispatch_logs
                    db.email_dispatch_logs.insert_one({
                        "id": f"mail-{uuid.uuid4().hex[:8]}",
                        "to_email": cand_email,
                        "candidate_name": cand_name,
                        "role": title_role,
                        "decision": decision,
                        "company_name": company_name,
                        "status": "SENT" if sent_ok else "FAILED",
                        "error": err_msg,
                        "timestamp": datetime.now(timezone.utc).isoformat()
                    })
                except Exception as email_err:
                    print(f"[DECISION EMAIL ERROR] Failed to send decision email: {email_err}")

            # Outbound dossier auto-sync: honours the org's webhook flags
            # (autoSyncOnDecision). No-ops when the tenant has not opted in.
            # Fire-and-forget so the recruiter's decision response stays fast.
            try:
                import threading as _sync_threading

                from core.dossier_sync import maybe_dispatch_dossier

                _scorecard = (sess_doc or {}).get("scorecard")
                _sync_threading.Thread(
                    target=maybe_dispatch_dossier,
                    args=(db, str((sess_doc or {}).get("org_id") or org_id), "dossier.decision_updated"),
                    kwargs={
                        "candidate": {"id": cand_id, "name": cand_name, "role": title_role},
                        "evaluation": {
                            "overallScore": (
                                _scorecard.get("overall_score")
                                if isinstance(_scorecard, dict)
                                else (sess_doc or {}).get("total_score")
                            ),
                            "recommendation": decision,
                            "scoreBreakdown": (sess_doc or {}).get("score_breakdown"),
                        },
                        "session_id": str((sess_doc or {}).get("id") or session_id or candidate_id),
                    },
                    daemon=True,
                ).start()
            except Exception as sync_err:
                print(f"[DECISION DOSSIER SYNC WARNING] {sync_err}")

        success_msg = f"Candidate status updated to '{decision.upper()}'"
        if cand_email:
            success_msg += f". Automated notification email sent to {cand_email}!"

        return jsonify({
            "success": True,
            "message": success_msg,
            "decision": decision,
            "emailDispatched": email_sent if 'email_sent' in locals() else False,
            "emailRecipient": cand_email if 'cand_email' in locals() else None
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@recruiter_bp.route("/api/recruiter/sessions/<session_id>/reschedule", methods=["POST", "PATCH"])
def reschedule_interview_session(session_id):
    """Reschedule an existing candidate interview session."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"error": "Recruiter authentication required."}), 401

        recruiter_id = str(user.get("id") or user.get("_id"))
        org_id = str(user.get("org_id")) if user.get("org_id") else None

        # Check recruiter balance: cannot reschedule interview if balance is 0 or negative
        recruiter_bal = get_user_wallet_balance(recruiter_id, org_id)
        if recruiter_bal <= 0:
            return jsonify({
                "success": False,
                "error": "Insufficient wallet balance. Your balance is 0 credits. Recruiters cannot reschedule interviews with zero balance. Please recharge your account in Billing.",
                "error_code": "INSUFFICIENT_CREDITS",
                "availableCredits": 0.0
            }), 402

        # Tenant scoping: the session must belong to the caller's org or be owned by the caller
        rec_email = str(user.get("email") or "").strip().lower()
        role = str(user.get("role", "")).lower()
        tenant_clauses = []
        if org_id:
            tenant_clauses.append({"org_id": org_id})
        if recruiter_id:
            tenant_clauses.append({"recruiter_id": recruiter_id})
        if rec_email:
            tenant_clauses.append({"recruiter_email": rec_email})
        if role == "super_admin":
            tenant_clauses = None
        if tenant_clauses == [] and role != "super_admin":
            return jsonify({"error": "Your account is not attached to an organization workspace."}), 400

        data = request.get_json() or {}
        interview_date = data.get("interviewDate", "").strip()
        interview_time = data.get("interviewTime", "").strip()
        message = data.get("message", "").strip()

        db = get_mongo_db()
        if db is not None:
            now_iso = f"{interview_date}T{interview_time}:00Z" if (interview_date and interview_time) else datetime.now(timezone.utc).isoformat()
            session_scope = {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]}
            if tenant_clauses is not None:
                session_scope = {"$and": [session_scope, {"$or": tenant_clauses}]}
            result = db.interview_sessions.update_one(
                session_scope,
                {"$set": {
                    "scheduled_date": interview_date,
                    "scheduled_time": interview_time,
                    "scheduled_at": now_iso,
                    "reschedule_message": message,
                    "status": "scheduled",
                    "updated_at": datetime.now(timezone.utc).isoformat()
                }}
            )
            if result.matched_count == 0:
                return jsonify({"error": "Session not found or not accessible within your organization."}), 404
            try:
                db.interview_invitations.update_many(
                    {"$or": [{"session_id": session_id}, {"sessionId": session_id}]},
                    {"$set": {
                        "scheduled_date": interview_date,
                        "scheduled_time": interview_time,
                        "scheduled_at": now_iso,
                        "updated_at": datetime.now(timezone.utc).isoformat()
                    }}
                )
            except Exception:
                pass

            sess_doc = db.interview_sessions.find_one({"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]})
            if sess_doc:
                cand_id = str(sess_doc.get("candidate_id") or "")
                cand_email = str(sess_doc.get("candidate_email") or "").strip().lower()
                role_title = sess_doc.get("job_title") or "Technical Interview"
                try:
                    db.candidate_notifications.insert_one({
                        "id": str(uuid.uuid4()),
                        "candidate_id": cand_id,
                        "candidate_email": cand_email,
                        "notification_type": "interview_rescheduled",
                        "title": f"Interview Rescheduled: {role_title}",
                        "body": f"Your interview for {role_title} has been rescheduled to {interview_date} at {interview_time}." + (f" Note: {message}" if message else ""),
                        "payload": {
                            "sessionId": session_id,
                            "scheduledDate": interview_date,
                            "scheduledTime": interview_time,
                            "type": "interview_rescheduled"
                        },
                        "is_read": False,
                        "created_at": datetime.now(timezone.utc).isoformat()
                    })
                except Exception:
                    pass

        return jsonify({
            "success": True,
            "message": f"Interview session rescheduled to {interview_date} at {interview_time}!",
            "sessionId": session_id
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


# Duplicate confirm_recruiter_bulk_schedules removed (unified into confirm_bulk_schedules above)


@recruiter_bp.route("/api/recruiter/dossiers/export", methods=["GET"])
def export_candidate_dossiers():
    """Export candidate dossiers (CSV or XLSX) scoped to the calling recruiter's
    tenant. Same data exposure as the dossiers page — nothing more."""
    try:
        fmt = (request.args.get("format") or "xlsx").strip().lower()
        if fmt not in ("xlsx", "csv"):
            return jsonify({"error": "format must be 'xlsx' or 'csv'"}), 400
        job_filter = (request.args.get("jobId") or "").strip()

        resp = get_recruiter_dashboard()
        if hasattr(resp, "get_json"):
            data = resp.get_json() or {}
        elif isinstance(resp, tuple) and len(resp) > 0 and hasattr(resp[0], "get_json"):
            data = resp[0].get_json() or {}
        else:
            data = {}
        candidates = data.get("candidates", []) or []
        if job_filter and job_filter != "all":
            candidates = [c for c in candidates if str(c.get("jobProfileId") or "") == job_filter]

        columns = [
            ("name", "Candidate Name"),
            ("email", "Email"),
            ("targetPosition", "Target Position"),
            ("department", "Department"),
            ("status", "Status"),
            ("stage", "Stage"),
            ("aiMatchScore", "AI Match Score"),
            ("recommendation", "Recommendation"),
            ("interviewDuration", "Duration"),
            ("scheduledDate", "Scheduled Date"),
            ("scheduledTime", "Scheduled Time"),
            ("appliedDate", "Applied Date"),
            ("skills", "Skills"),
            ("summary", "Summary"),
        ]

        def _cell(c, key):
            v = c.get(key)
            if isinstance(v, (list, tuple)):
                v = ", ".join(str(x) for x in v)
            if v is None:
                return ""
            return str(v)

        if fmt == "csv":
            import csv
            import io
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow([label for _, label in columns])
            for c in candidates:
                w.writerow([_cell(c, key) for key, _ in columns])
            body = buf.getvalue().encode("utf-8-sig")
            filename = f"progeni_atlas_candidate_dossiers_{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.csv"
            return Response(
                body,
                mimetype="text/csv",
                headers={"Content-Disposition": f'attachment; filename="{filename}"'},
            )

        try:
            from openpyxl import Workbook
        except ImportError:
            return jsonify({"error": "XLSX export requires openpyxl (not installed on this server). Use format=csv."}), 501

        wb = Workbook()
        ws = wb.active
        ws.title = "Dossiers"
        ws.append([label for _, label in columns])
        for c in candidates:
            ws.append([_cell(c, key) for key, _ in columns])
        for col_idx, (_, label) in enumerate(columns, start=1):
            ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = max(18, min(60, len(label) + 12))
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{ws.cell(row=1, column=len(columns)).column_letter}{max(len(candidates) + 1, 2)}"

        import io
        xbuf = io.BytesIO()
        wb.save(xbuf)
        xbuf.seek(0)
        filename = f"progeni_atlas_candidate_dossiers_{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.xlsx"
        return Response(
            xbuf.getvalue(),
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@recruiter_bp.route("/api/recruiter/dossiers", methods=["GET"])
def get_recruiter_dossiers():
    """Fetch candidate evaluation dossiers with filtering, technical rubrics, and detailed scorecards."""
    try:
        resp = get_recruiter_dashboard()
        if hasattr(resp, "get_json"):
            data = resp.get_json() or {}
        elif isinstance(resp, tuple) and len(resp) > 0 and hasattr(resp[0], "get_json"):
            data = resp[0].get_json() or {}
        else:
            data = {}
        return jsonify({
            "success": True,
            "candidates": data.get("candidates", []),
            "totalCount": len(data.get("candidates", []))
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500



@recruiter_bp.route("/api/recruiter/rubrics", methods=["GET"])
def get_evaluation_rubrics():
    """Fetch all active evaluation rubrics, scoring weights, standard taxonomy, and industry blueprints."""
    try:
        resp = get_recruiter_dashboard()
        if hasattr(resp, "get_json"):
            data = resp.get_json() or {}
        elif isinstance(resp, tuple) and len(resp) > 0 and hasattr(resp[0], "get_json"):
            data = resp[0].get_json() or {}
        else:
            data = {}
        job_profiles = data.get("jobProfiles", [])

        db = get_mongo_db()
        custom_rubrics_map = {}
        if db is not None:
            try:
                for cr in db.evaluation_rubrics.find({}):
                    cr_key = str(cr.get("job_profile_id") or cr.get("id") or "")
                    if cr_key:
                        custom_rubrics_map[cr_key] = cr
            except Exception:
                pass

        rubrics = []
        for job in job_profiles:
            job_id_str = str(job.get("id", ""))
            stored = custom_rubrics_map.get(job_id_str) or custom_rubrics_map.get(f"rubric-{job_id_str}") or {}
            stored_weights = stored.get("weights") or job.get("weights") or DEFAULT_RUBRIC_WEIGHTS

            rubrics.append({
                "id": f"rubric-{job['id']}",
                "jobProfileId": job["id"],
                "title": job["title"],
                "department": job["department"],
                "experienceLevel": stored.get("experience_level") or job.get("experienceLevel") or "Senior",
                "skillsRequired": job.get("skillsRequired") or ["Full Stack"],
                "weights": stored_weights,
                "status": "Active",
                "customInstructions": stored.get("custom_instructions") or f"Focus on production-level scenarios, edge-case resilience, and code clarity for {job['title']}.",
                "blueprintId": stored.get("blueprint_id") or job.get("blueprint_id") or ""
            })

        return jsonify({
            "success": True,
            "rubrics": rubrics,
            "standardTaxonomy": STANDARD_COMPETENCY_TAXONOMY,
            "industryBlueprints": INDUSTRY_ROLE_BLUEPRINTS
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@recruiter_bp.route("/api/recruiter/rubrics", methods=["POST"])
def update_evaluation_rubric():
    """Update custom prompt weights and rubric criteria for a job profile with MongoDB persistence."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"success": False, "error": "Recruiter authentication required."}), 401
        org_id = str(user.get("org_id") or "").strip()
        rec_id = str(user.get("id") or user.get("_id") or "")
        role = str(user.get("role", "")).lower()
        data = request.get_json() or {}
        rubric_id = str(data.get("rubricId") or uuid.uuid4())
        job_profile_id = data.get("jobProfileId")
        title = data.get("title", "Software Engineer").strip()
        weights = data.get("weights") or DEFAULT_RUBRIC_WEIGHTS
        experience_level = data.get("experienceLevel", "Senior")
        custom_instructions = data.get("customInstructions", "")
        blueprint_id = data.get("blueprintId") or ""

        # Server-side contract: same four dimensions, non-negative numbers,
        # exactly 100% total, and a known role-family blueprint id. The UI
        # enforces this too, but API clients must not be able to bypass it.
        if not is_valid_rubric_weights(weights):
            return jsonify({"success": False, "error": "Weights must contain exactly the four standard dimensions and sum to 100."}), 400
        if blueprint_id and blueprint_id not in {bp["id"] for bp in INDUSTRY_ROLE_BLUEPRINTS}:
            return jsonify({"success": False, "error": "Unknown blueprintId."}), 400

        db = get_mongo_db()
        if db is not None:
            update_data = {
                "weights": weights,
                "custom_instructions": custom_instructions,
                "experience_level": experience_level,
                "blueprint_id": blueprint_id,
                "updated_at": datetime.now(timezone.utc).isoformat()
            }
            if job_profile_id:
                try:
                    from bson import ObjectId
                    job_scope = {"$or": [{"id": job_profile_id}, {"_id": job_profile_id}]}
                    if role != "super_admin":
                        owner_clauses = [{"recruiter_id": rec_id}]
                        if org_id:
                            owner_clauses.append({"org_id": org_id})
                        job_scope = {"$and": [job_scope, {"$or": owner_clauses}]}
                    db.job_profiles.update_many(
                        job_scope,
                        {"$set": update_data}
                    )
                except Exception:
                    pass

            rubric_filter = {"$or": [{"id": rubric_id}, {"_id": rubric_id}] + ([{"job_profile_id": job_profile_id}] if job_profile_id else [])}
            if role != "super_admin":
                owner_clauses = [{"recruiter_id": rec_id}]
                if org_id:
                    owner_clauses.append({"org_id": org_id})
                owner_clauses.append({"id": rubric_id})  # new rubric owned by caller
                rubric_filter = {"$and": [rubric_filter, {"$or": owner_clauses}]}
            db.evaluation_rubrics.update_many(
                rubric_filter,
                {"$set": {**update_data, "id": rubric_id, "title": title, "recruiter_id": rec_id, "org_id": org_id or None}},
            )

            # Ensure the rubric exists (create owned record on first save)
            db.evaluation_rubrics.update_one(
                {"id": rubric_id},
                {"$setOnInsert": {
                    "id": rubric_id,
                    "title": title,
                    "job_profile_id": job_profile_id,
                    "weights": weights,
                    "custom_instructions": custom_instructions,
                    "experience_level": experience_level,
                    "blueprint_id": blueprint_id,
                    "recruiter_id": rec_id,
                    "org_id": org_id or None,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }},
                upsert=True,
            )

        print(f"⚙️ [RUBRIC UPDATE] Rubric {rubric_id} updated for '{title}' with weights: {weights}")

        return jsonify({
            "success": True,
            "message": f"Evaluation rubric for '{title}' updated successfully!",
            "rubric": {
                "id": rubric_id,
                "title": title,
                "weights": weights,
                "experienceLevel": experience_level,
                "customInstructions": custom_instructions,
                "updatedAt": datetime.now(timezone.utc).isoformat()
            }
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500




@recruiter_bp.route("/api/recruiter/generate-rubric", methods=["POST"])
def api_generate_recruiter_rubric():
    """
    Recruiter auto-generate rubric helper using Dynamic Parameter Generator.
    """
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"success": False, "error": "Recruiter authentication required."}), 401
        data = request.get_json() or {}
        jd = data.get("jobDescription", "") or data.get("job_description", "")
        if not jd:
            return jsonify({"error": "Job description is required"}), 400

        result = generate_dynamic_interview_parameters(jd)
        return jsonify({
            "success": True,
            "rubric": result
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500

