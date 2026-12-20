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
from core.wallet import get_demo_quota, get_user_wallet_balance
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
    is_valid_rubric_weights,
)

@recruiter_bp.route("/api/recruiter/industries", methods=["GET"])
@require_auth
def get_industry_taxonomy():
    """Canonical industry options for profile forms (NAICS 2022 sectors)."""
    return jsonify({
        "success": True,
        "taxonomy": INDUSTRY_TAXONOMY_VERSION,
        "industries": industry_options(),
    }), 200


@recruiter_bp.route("/api/recruiter/profile", methods=["GET"])
@require_auth
def get_recruiter_profile():
    """Fetch recruiter personal details, organization branding, team invites & quota from MongoDB."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"success": False, "error": "Recruiter authorization required"}), 403

        db = get_mongo_db()
        email = user.get("email", "").strip().lower()

        org_data = None
        team_members = []
        if user.get("org_id") and db is not None:
            try:
                org_data = db.organizations.find_one({"id": str(user["org_id"])})
            except Exception:
                org_data = None
            try:
                team_cursor = db.users.find({"org_id": user["org_id"]})  # org_id from user document, set during JWT issuance
                for tm in team_cursor:
                    team_members.append({
                        "id": str(tm.get("id") or tm.get("_id")),
                        "name": tm.get("full_name") or tm.get("name") or tm.get("email", "").split("@")[0].title(),
                        "email": tm.get("email", ""),
                        "role": tm.get("role", "recruiter"),
                        "status": "active"
                    })
            except Exception:
                pass

        # Safe fallback dictionary so org_data.get(...) NEVER crashes
        org_data = org_data or {}

        raw_user_name = (user and (user.get("full_name") or user.get("name")))
        if not raw_user_name and email:
            clean_email_prefix = re.sub(r'\d+', '', email.split("@")[0]).strip(' ._-')
            if clean_email_prefix:
                user_name = clean_email_prefix.replace(".", " ").replace("_", " ").title()
            else:
                user_name = "Recruiter"
        elif raw_user_name:
            user_name = re.sub(r'\d+$', '', raw_user_name).strip() or "Recruiter"
        else:
            user_name = "Recruiter"

        org_name = org_data.get("name") or (user and user.get("company_name")) or f"{user_name.split()[0]} Workspace"

        raw_industry = org_data.get("industry") or (user and user.get("industry")) or ""
        canonical_industry = canonicalize_industry(raw_industry)

        org_payload = {
            "id": str(org_data.get("id") or (user and user.get("org_id")) or "org-default"),
            "name": org_name,
            "slug": org_data.get("slug") or org_name.lower().replace(" ", "-"),
            "tier": org_data.get("tier") or (user and user.get("tier")) or "starter",
            "websiteUrl": org_data.get("website_url") or (user and user.get("website_url")) or "",
            "industry": canonical_industry["industry"],
            "industryCode": (
                org_data.get("industry_code")
                or (user and user.get("industry_code"))
                or canonical_industry["industryCode"]
            ),
            "industryTaxonomy": (
                org_data.get("industry_taxonomy")
                or (user and user.get("industry_taxonomy"))
                or canonical_industry["industryTaxonomy"]
            ),
            "industryMatched": canonical_industry["industryMatched"],
            "companySize": org_data.get("company_size") or (user and user.get("company_size")) or "",
            "headquartersCity": org_data.get("headquarters_city") or (user and user.get("headquarters_city")) or "",
            "bio": org_data.get("bio") or (user and user.get("bio")) or f"{org_name} hiring workspace.",
            "billingEmail": org_data.get("billing_email") or email or "",
            "logoUrl": org_data.get("logo_url") or (user and user.get("avatar_url")) or ""
        }

        recruiter_id = str(user.get("id") or user.get("_id")) if user else ""
        cand_count = 0
        if db is not None:
            query_conditions = []
            if recruiter_id:
                query_conditions.append({"recruiter_id": recruiter_id})
            if email:
                query_conditions.append({"recruiter_email": email})
            if query_conditions:
                try:
                    filter_doc = {"$or": query_conditions} if len(query_conditions) > 1 else query_conditions[0]
                    cand_count = db.interview_sessions.count_documents(filter_doc)
                except Exception:
                    cand_count = 0

        # Authentic team members fallback
        if not team_members and (user_name or email):
            team_members = [
                {
                    "id": recruiter_id or "usr-current",
                    "name": user_name,
                    "email": email or "",
                    "role": (user and user.get("role")) or "admin",
                    "status": "active"
                }
            ]

        return jsonify({
            "id": recruiter_id or "usr-current",
            "fullName": user_name if user_name != "Recruiter" else (user.get("full_name") if user else ""),
            "email": email or (user and user.get("email")) or "",
            "phone": (user and user.get("phone")) or "",
            "designation": (user and user.get("designation")) or "",
            "department": (user and user.get("department")) or "",
            "linkedinUrl": (user and user.get("linkedin_url")) or "",
            "isOrgAdmin": bool(user.get("is_org_admin", True)) if user else True,
            "monthlyHiringQuota": (user and user.get("monthly_hiring_quota")) or 50,
            "quotaUsed": cand_count,
            "avatarUrl": (user and user.get("avatar_url")) or None,
            "organization": org_payload,
            "teamMembers": team_members,
            "auditLogs": []
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@recruiter_bp.route("/api/recruiter/profile", methods=["PUT"])
@require_auth
def update_recruiter_profile():
    """Update recruiter personal details and organization branding in MongoDB."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"success": False, "error": "Recruiter authorization required"}), 403

        data = request.get_json(silent=True) or {}
        email = user.get("email", "").strip().lower()

        full_name = data.get("fullName", "").strip()
        phone = data.get("phone", "").strip()
        designation = data.get("designation", "").strip()
        department = data.get("department", "").strip()
        linkedin_url = data.get("linkedinUrl", "").strip()

        org = data.get("organization", {})
        org_name = org.get("name", "").strip()
        website_url = org.get("websiteUrl", "").strip()
        # Accept either the canonical label (select) or a NAICS code. Both are
        # normalized through the same taxonomy before persistence.
        industry = org.get("industry", "").strip()
        industry_code = str(org.get("industryCode") or "").strip()
        # "OTHER" without a custom label is a placeholder, not a real value.
        if industry_code.upper() == "OTHER" and not industry:
            industry_code = ""
        canonical_industry = canonicalize_industry(industry or industry_code)
        company_size = org.get("companySize", "").strip()
        headquarters_city = org.get("headquartersCity", "").strip()
        bio = org.get("bio", "").strip()
        billing_email = org.get("billingEmail", "").strip()

        db = get_mongo_db()
        if db is not None:
            user_updates = {
                "updated_at": datetime.now(timezone.utc)
            }
            if full_name: user_updates["full_name"] = full_name
            if phone: user_updates["phone"] = phone
            if designation: user_updates["designation"] = designation
            if department: user_updates["department"] = department
            if linkedin_url: user_updates["linkedin_url"] = linkedin_url

            target_filter = {"_id": user["_id"]} if "_id" in user else {"id": user.get("id")}
            if not target_filter:
                target_filter = {"email": email}

            if target_filter:
                try:
                    db.users.update_one(target_filter, {"$set": user_updates}, upsert=False)
                except Exception as ue:
                    print(f"Could not update user record: {ue}")

            org_id = (user and user.get("org_id")) or (f"org-{str(user.get('_id'))}" if user and user.get("_id") else f"org-{uuid.uuid4().hex[:8]}")
            
            # If user didn't have org_id, associate it with user
            if user and not user.get("org_id") and target_filter:
                try:
                    db.users.update_one(target_filter, {"$set": {"org_id": org_id}})
                except Exception:
                    pass

            org_updates = {"updated_at": datetime.now(timezone.utc)}
            if org_name: org_updates["name"] = org_name
            if website_url: org_updates["website_url"] = website_url
            if canonical_industry["industry"]:
                org_updates["industry"] = canonical_industry["industry"]
                org_updates["industry_code"] = canonical_industry["industryCode"]
                org_updates["industry_taxonomy"] = canonical_industry["industryTaxonomy"]
            elif "industry" in org or "industryCode" in org:
                # Explicit clear from a full-profile form submission.
                org_updates["industry"] = ""
                org_updates["industry_code"] = ""
                org_updates["industry_taxonomy"] = ""
            if company_size: org_updates["company_size"] = company_size
            if headquarters_city: org_updates["headquarters_city"] = headquarters_city
            if bio: org_updates["bio"] = bio
            if billing_email: org_updates["billing_email"] = billing_email

            try:
                db.organizations.update_one(
                    {"id": str(org_id)},
                    {"$set": org_updates},
                    upsert=True
                )
            except Exception as oe:
                print(f"Could not update org record: {oe}")

        return jsonify({
            "success": True,
            "message": "Recruiter workspace and enterprise profile updated successfully!"
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": f"Failed to update recruiter profile: {str(e)}"}), 500


@recruiter_bp.route("/api/recruiter/team-invite", methods=["POST"])
def send_team_invite():
    """Send team member workspace invite via MongoDB (org-bound, role-whitelisted)."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        data = request.get_json() or {}
        invite_email = (data.get("email") or "").strip().lower()
        role = (data.get("role") or "recruiter").strip().lower()
        if role not in ("recruiter", "hr", "admin", "org_admin", "interviewer"):
            return jsonify({"success": False, "error": "Invalid role. Allowed: recruiter, hr, interviewer (evaluation-only), org_admin / admin (org admin)."}), 400
        if not invite_email:
            return jsonify({"error": "Invite email address is required."}), 400
        org_id = str(user.get("org_id") or "").strip()
        if not org_id:
            return jsonify({"success": False, "error": "Your account is not attached to an organization workspace."}), 400

        invite_token = str(uuid.uuid4())
        expires_at = datetime.now(timezone.utc) + timedelta(days=7)

        db = get_mongo_db()
        inviter_id = str(user.get("id") or user.get("_id") or "")
        org_name = "your organization"
        if org_id and db is not None:
            try:
                _org = db.organizations.find_one({"$or": [{"id": org_id}, {"_id": org_id}]})
                if _org and _org.get("name"):
                    org_name = _org["name"]
            except Exception:
                pass

        db.organization_invites.insert_one({
            "email": invite_email,
            "role": role,
            "org_id": org_id,
            "invited_by": inviter_id,
            "status": "pending",
            "token": invite_token,
            "expires_at": expires_at,
            "created_at": datetime.now(timezone.utc)
        })

        frontend_base = os.environ.get("FRONTEND_BASE_URL", "http://localhost:3000").rstrip("/")
        invite_url = f"{frontend_base}/team-invite?token={invite_token}"
        email_delivered = False
        email_error = None
        try:
            email_delivered, email_error = send_team_invite_email_smtp(
                to_email=invite_email,
                org_name=org_name,
                inviter_name=user.get("full_name") or user.get("name") or "Workspace admin",
                role=role,
                invite_url=invite_url,
                expires_in_days=7,
            )
        except Exception as mail_err:
            email_delivered = False
            email_error = str(mail_err)
            print(f"[TEAM INVITE EMAIL EXCEPTION] {mail_err}")

        message = f"Workspace invite sent to {invite_email}!"
        if not email_delivered:
            message = (f"Invite created for {invite_email}, but the invitation email was NOT delivered: "
                       f"{email_error or 'email transport not configured'}")

        print(f"[TEAM INVITE] Workspace invite created for org {org_id} (role: {role}) delivered={email_delivered}")

        return jsonify({
            "success": True,
            "message": message,
            "emailDelivered": bool(email_delivered),
            "emailError": email_error,
            "inviteUrl": invite_url,
            "invite": {
                "id": invite_token,
                "email": invite_email,
                "role": role,
                "status": "pending"
            }
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "Failed to send invite."}), 500


@recruiter_bp.route("/api/recruiter/notifications", methods=["GET"])
def get_recruiter_notifications():
    """Fetch notifications for recruiter."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify([]), 200
        rec_id = str(user.get("id") or user.get("_id") or "")
        rec_email = str(user.get("email") or "").strip().lower()
        db = get_mongo_db()
        notifications = []
        if db is not None:
            q_cond = []
            if rec_id:
                q_cond.append({"recruiter_id": rec_id})
            if rec_email:
                q_cond.append({"recruiter_email": rec_email})
            if not q_cond:
                return jsonify([]), 200
            docs = list(db.recruiter_notifications.find({"$or": q_cond}).sort("created_at", -1).limit(30))
            if not docs and rec_id:
                welcome_doc = {
                    "id": f"notif-welcome-{rec_id[:8]}",
                    "recruiter_id": rec_id,
                    "recruiter_email": rec_email,
                    "notification_type": "SYSTEM",
                    "title": "Autonomous Proctoring Operational",
                    "body": "System ready. AI interview evaluation and candidate dossier generation are live.",
                    "payload": {"action_url": "/recruiter/dossiers"},
                    "is_read": False,
                    "created_at": datetime.now(timezone.utc).isoformat()
                }
                db.recruiter_notifications.insert_one(welcome_doc)
                docs = [welcome_doc]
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


@recruiter_bp.route("/api/recruiter/notifications/mark-read", methods=["POST"])
def mark_recruiter_notifications_read():
    """Mark recruiter notifications as read."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        data = request.get_json() or {}
        nids = data.get("notification_ids", [])
        db = get_mongo_db()
        if db is not None and nids:
            from bson import ObjectId
            caller_id = str(user.get("id") or user.get("_id") or "")
            caller_email = str(user.get("email") or "").strip().lower()
            id_objs = []
            for nid in nids:
                id_objs.append(str(nid))
                if ObjectId.is_valid(str(nid)):
                    id_objs.append(ObjectId(str(nid)))
            # Scope strictly to the caller's own notifications
            owner_filter = {"$or": [{"recruiter_id": caller_id}]}
            if caller_email:
                owner_filter["$or"].append({"recruiter_email": caller_email})
            db.recruiter_notifications.update_many(
                {"$and": [{"$or": [{"id": {"$in": id_objs}}, {"_id": {"$in": id_objs}}]}, owner_filter]},
                {"$set": {"is_read": True}}
            )
        return jsonify({"success": True}), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500


@recruiter_bp.route("/api/recruiter/dashboard", methods=["GET"])
def get_recruiter_dashboard():
    """Fetch recruiter dashboard overview stats, candidate dossiers table, and job profiles with strict multi-tenant isolation."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({
                "error": "Recruiter authentication required. Please log in.",
                "errorType": "unauthorized"
            }), 401

        user_role = str(user.get("role", "")).lower().strip()
        if user_role not in ("recruiter", "admin", "org_admin", "hr", "super_admin"):
            return jsonify({
                "error": "Recruiter or Administrator role required. You are currently logged in with a Candidate account.",
                "errorType": "role_forbidden"
            }), 403

        recruiter_id = str(user.get("id") or user.get("_id"))
        recruiter_email = user.get("email", "").strip().lower()
        org_id = str(user.get("org_id")) if user.get("org_id") else None

        db = get_mongo_db()

        # Multi-tenant query for Job Profiles created by this recruiter / organization
        job_or_conditions = [
            {"recruiter_id": recruiter_id},
            {"recruiter_email": recruiter_email}
        ]
        if org_id:
            job_or_conditions.append({"org_id": org_id})

        jobs_cursor = list(db.job_profiles.find({"$or": job_or_conditions}).sort("created_at", -1))
        jobs_list = []
        for j in jobs_cursor:
            jobs_list.append({
                "id": str(j.get("id") or j.get("_id")),
                "title": j.get("title"),
                "department": j.get("department", "Engineering"),
                "experienceLevel": str(j.get("experience_level", "Mid")).title(),
                "applicantsCount": j.get("applicants_count", 0),
                "skillsRequired": j.get("skills_required", []),
                "jobDescription": j.get("job_description", ""),
                "durationMinutes": j.get("duration_minutes", 30),
                "createdAt": j.get("created_at") or datetime.now(timezone.utc).isoformat()
            })

        # Multi-tenant query for Candidates & Interview Sessions invited/managed by this recruiter
        sess_or_conditions = [
            {"recruiter_id": recruiter_id},
            {"recruiter_email": recruiter_email}
        ]
        if org_id:
            sess_or_conditions.append({"org_id": org_id})

        sessions_cursor = list(db.interview_sessions.find(
            {"$or": sess_or_conditions},
            {"questions": 0, "history": 0, "proctoring_events": 0, "raw_transcript": 0},
        ).sort("created_at", -1).limit(100))
        candidates_list = []
        for s in sessions_cursor:
            raw_score = s.get("total_score")
            score = float(raw_score) if raw_score is not None else None

            rec = s.get("final_recommendation")
            if not rec and score is not None:
                rec = "STRONG_HIRE" if score >= 90 else "HIRE" if score >= 80 else "LEAN_HIRE" if score >= 60 else "REJECT"
            elif not rec:
                rec = "PENDING"

            cand_id = str(s.get("candidate_id") or s.get("id"))
            cand_name = s.get("candidate_name") or "Candidate"
            cand_email = s.get("candidate_email") or ""
            target_pos = s.get("target_position") or s.get("job_title") or s.get("role_title") or "Software Engineer"
            status_str = str(s.get("status", "scheduled")).title()

            candidates_list.append({
                "id": cand_id,
                "sessionId": str(s.get("id") or s.get("_id")),
                "name": cand_name,
                "email": cand_email,
                "targetPosition": target_pos,
                "jobProfileId": str(s.get("job_profile_id") or ""),
                "department": s.get("department") or "Engineering",
                "aiMatchScore": round(score) if score is not None else None,
                "recommendation": rec,
                "status": status_str,
                "stage": str(s.get("current_stage", "intro")).replace("_", " ").title(),
                "appliedDate": s.get("created_at") or datetime.now(timezone.utc).isoformat(),
                "scheduledAt": s.get("scheduled_at"),
                "scheduledDate": s.get("scheduled_date"),
                "scheduledTime": s.get("scheduled_time"),
                "interviewDuration": f"{s.get('duration_minutes', 45)} min",
                "skills": s.get("skills") or s.get("skills_required") or ["Technical Interview"],
                "summary": s.get("summary") or ("Technical evaluation completed." if status_str.lower() == "completed" else "Candidate scheduled for AI technical screening."),
                "breakdown": s.get("score_breakdown") or (
                    {
                        "technicalDepth": round(score),
                        "systemArchitecture": round(score),
                        "communication": round(score),
                        "problemSolving": round(score)
                    } if score is not None else None
                ),
                "keyHighlights": s.get("key_highlights") or [],
                "proctoring": s.get("proctoring") or s.get("proctoring_summary") or None,
                "strengths": s.get("strengths") or s.get("key_highlights") or [],
                "growthAreas": s.get("weaknesses") or s.get("concerns") or s.get("growth_areas") or [],
                "codeSnippets": s.get("code_snippets") or s.get("submitted_code") or [],
                "studentStatus": s.get("student_status") or s.get("hiring_status") or ("inprocess" if status_str.lower() == "scheduled" else "selected" if rec in ("HIRE", "STRONG_HIRE") else "inprocess")
            })

        # Batch-populate candidate aptitude evaluation scorecards (Zero extra roundtrips)
        cand_emails = [str(c.get("email", "")).strip().lower() for c in candidates_list if c.get("email")]
        cand_ids = [str(c.get("id", "")).strip() for c in candidates_list if c.get("id")]

        apt_map = {}
        if db is not None and (cand_emails or cand_ids):
            or_filters = []
            if cand_emails:
                or_filters.append({"candidateEmail": {"$in": cand_emails}})
            if cand_ids:
                or_filters.append({"candidateId": {"$in": cand_ids}})

            if or_filters:
                apt_cursor = list(db.aptitude_sessions.find(
                    {"$or": or_filters, "status": "completed"},
                    {"questions": 0, "answers": 0, "proctoring_events": 0, "events": 0},
                ).sort("completedAt", -1).limit(200))

                for a in apt_cursor:
                    e = str(a.get("candidateEmail", "")).strip().lower()
                    cid = str(a.get("candidateId", "")).strip()
                    sc = a.get("scorecard") or {}
                    apt_obj = {
                        "overallScore": sc.get("overallScore", 0),
                        "percentile": sc.get("percentile"),
                        "percentileBasis": sc.get("percentileBasis", "insufficient_pool"),
                        "normPoolSize": sc.get("normPoolSize", 0),
                        "accuracy": sc.get("accuracyPercent", 0),
                        "trustScore": sc.get("trustScore", 100),
                        "integrityVerdict": sc.get("integrityVerdict", "clean"),
                        "speedIndex": sc.get("speedIndex", "Balanced"),
                        "deltaVsPrevious": sc.get("deltaVsPrevious"),
                        "completedAt": a.get("completedAt")
                    }
                    if e and e not in apt_map:
                        apt_map[e] = apt_obj
                    if cid and cid not in apt_map:
                        apt_map[cid] = apt_obj

        for c in candidates_list:
            cand_email_key = str(c.get("email", "")).strip().lower()
            cand_id_key = str(c.get("id", "")).strip()
            c["aptitudeScore"] = apt_map.get(cand_email_key) or apt_map.get(cand_id_key) or None

        # Calculate accurate real-time stats
        tot_cand = len(candidates_list)
        act_jobs = len(jobs_list)
        sched_count = sum(1 for c in candidates_list if str(c.get("status", "")).lower() == "scheduled")

        scored_candidates = [c["aiMatchScore"] for c in candidates_list if c.get("aiMatchScore") is not None]
        avg_score = round(sum(scored_candidates) / len(scored_candidates), 1) if scored_candidates else 0.0

        quota = int(user.get("monthly_hiring_quota") or 50)

        # One canonical quota resolver shared with the candidate dashboard,
        # wallet page and lobby. Never re-derive it from candidate counts.
        demo_quota = get_demo_quota(user, db)
        free_demos_total = int(demo_quota["totalAllowed"])
        free_demos_used = int(demo_quota["completed"])
        free_demos_remaining = int(demo_quota["remaining"])
        demo_duration_minutes = int(demo_quota["maxDurationSeconds"]) // 60

        return jsonify({
            "overview": {
                "totalCandidates": tot_cand,
                "activePositions": act_jobs,
                "avgMatchScore": avg_score,
                "scheduledInterviews": sched_count,
                "screeningQuota": quota,
                "quotaUsed": tot_cand,
                "freeDemosTotal": free_demos_total,
                "freeDemosUsed": free_demos_used,
                "freeDemosRemaining": free_demos_remaining,
                "demoDurationMinutes": demo_duration_minutes
            },
            "jobProfiles": jobs_list,
            "candidates": candidates_list
        })
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


@recruiter_bp.route("/api/recruiter/jobs", methods=["GET", "POST"])
def recruiter_jobs():
    """Fetch all recruiter job profiles or create a new job profile."""
    if request.method == "GET":
        try:
            user = get_current_recruiter()
            if not user:
                return jsonify({"error": "Recruiter authentication required."}), 401
            db = get_mongo_db()
            jobs = []
            if db is not None:
                query = {}
                if user:
                    recruiter_id = str(user.get("id") or user.get("_id"))
                    org_id = str(user.get("org_id")) if user.get("org_id") else None
                    or_conditions = [{"recruiter_id": recruiter_id}]
                    if org_id:
                        or_conditions.append({"org_id": org_id})
                    query = {"$or": or_conditions}
                docs = list(db.job_profiles.find(query).sort("created_at", -1)) if query else []
                for d in docs:
                    jid = str(d.get("id") or d.get("_id"))
                    jobs.append({
                        "id": jid,
                        "title": d.get("title", "Technical Position"),
                        "department": d.get("department", "Engineering"),
                        "experienceLevel": str(d.get("experience_level", "Senior")).title(),
                        "applicantsCount": d.get("applicants_count", 0),
                        "skillsRequired": d.get("skills_required", []),
                        "jobDescription": d.get("job_description", ""),
                        "durationMinutes": d.get("duration_minutes", 30),
                        "createdAt": d.get("created_at")
                    })
            return jsonify(jobs), 200
        except Exception as e:
            traceback.print_exc()
            return jsonify([]), 200

    # POST method: create job profile
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"error": "Recruiter authentication required."}), 401

        recruiter_id = str(user.get("id") or user.get("_id"))
        recruiter_email = user.get("email", "").strip().lower()
        org_id = str(user.get("org_id")) if user.get("org_id") else None

        data = request.get_json() or {}
        title = data.get("title", "").strip()
        department = data.get("department", "Engineering").strip()
        experience_level = data.get("experienceLevel", "senior").strip().lower()
        job_description = data.get("jobDescription", "").strip()
        skills = data.get("skillsRequired", [])
        duration_minutes = int(data.get("durationMinutes", 30))
        blueprint_id = str(data.get("blueprintId") or "").strip()
        weights = data.get("weights") or DEFAULT_RUBRIC_WEIGHTS
        custom_instructions = str(data.get("customInstructions") or "").strip()

        if not title:
            return jsonify({"error": "Job title is required."}), 400
        if not is_valid_rubric_weights(weights):
            return jsonify({"error": "Invalid rubric weights: four standard dimensions must sum to 100."}), 400
        if blueprint_id and blueprint_id not in {bp["id"] for bp in INDUSTRY_ROLE_BLUEPRINTS}:
            return jsonify({"error": "Unknown blueprintId."}), 400

        job_id = str(uuid.uuid4())
        created_at = datetime.now(timezone.utc).isoformat()

        db = get_mongo_db()
        db.job_profiles.insert_one({
            "id": job_id,
            "title": title,
            "department": department,
            "experience_level": experience_level,
            "job_description": job_description,
            "skills_required": skills,
            "duration_minutes": duration_minutes,
            "blueprint_id": blueprint_id,
            "weights": weights,
            "custom_instructions": custom_instructions,
            "applicants_count": 0,
            "recruiter_id": recruiter_id,
            "recruiter_email": recruiter_email,
            "org_id": org_id,
            "created_at": created_at
        })

        return jsonify({
            "success": True,
            "message": f"Job profile '{title}' created successfully!",
            "job": {
                "id": job_id,
                "title": title,
                "department": department,
                "experienceLevel": experience_level.title(),
                "applicantsCount": 0,
                "skillsRequired": skills,
                "jobDescription": job_description,
                "durationMinutes": duration_minutes,
                "blueprintId": blueprint_id,
                "weights": weights,
                "customInstructions": custom_instructions,
                "createdAt": created_at
            }
        }), 201
    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": f"Failed to create job profile: {str(e)}"}), 500


@recruiter_bp.route("/api/recruiter/parse-jd", methods=["POST"])
def parse_recruiter_jd():
    """Extract plain text from an uploaded Job Description file (.pdf, .docx, .doc, .txt, .md)."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"success": False, "error": "Recruiter authentication required."}), 401
        if "file" not in request.files:
            data = request.get_json(silent=True, force=True) or {}
            raw_text = data.get("text") or data.get("jobDescription") or data.get("job_description")
            if raw_text:
                return jsonify({"success": True, "text": str(raw_text).strip(), "charCount": len(str(raw_text).strip()), "filename": "pasted_jd.txt"}), 200
            return jsonify({"success": False, "error": "No file uploaded. Please select a valid document."}), 400

        file = request.files["file"]
        if not file or not file.filename:
            return jsonify({"success": False, "error": "Empty filename."}), 400

        filename = file.filename.lower()
        allowed_exts = {".pdf", ".docx", ".doc", ".txt", ".md", ".rtf"}
        if not any(filename.endswith(ext) for ext in allowed_exts):
            return jsonify({
                "success": False,
                "error": f"Unsupported file type '{file.filename}'. Please upload a .pdf, .docx, or .txt file."
            }), 400

        file_bytes = file.read()
        if not file_bytes:
            return jsonify({"success": False, "error": "Uploaded file is empty."}), 400

        if len(file_bytes) > 10 * 1024 * 1024:
            return jsonify({"success": False, "error": "File size exceeds 10 MB limit."}), 413

        content_type = file.content_type or ""
        text = ""

        # Primary extraction using app.services.resume_parser
        try:
            from app.services.resume_parser import extract_text
            text = extract_text(file_bytes, content_type)
        except Exception as primary_err:
            print(f"[parse-jd primary extraction warning] {primary_err}")
            # Fallback direct extraction
            try:
                if filename.endswith(".pdf"):
                    import pymupdf
                    doc = pymupdf.open(stream=file_bytes, filetype="pdf")
                    pages = [page.get_text() for page in doc]
                    text = "\n".join(pages)
                elif filename.endswith((".docx", ".doc")):
                    import docx
                    doc = docx.Document(io.BytesIO(file_bytes))
                    text = "\n".join([p.text for p in doc.paragraphs if p.text.strip()])
                else:
                    text = file_bytes.decode("utf-8", errors="ignore")
            except Exception as fallback_err:
                traceback.print_exc()
                return jsonify({
                    "success": False,
                    "error": f"Failed to extract readable text from '{file.filename}': {str(fallback_err)}"
                }), 422

        clean_text = text.strip()
        if not clean_text:
            return jsonify({
                "success": False,
                "error": f"No readable text could be extracted from '{file.filename}'. Please paste the text manually."
            }), 422

        return jsonify({
            "success": True,
            "text": clean_text,
            "charCount": len(clean_text),
            "filename": file.filename
        }), 200

    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": f"Internal parsing error: {str(e)}"}), 500


@recruiter_bp.route("/api/recruiter/jobs/<path:job_id>/resumes/bulk", methods=["POST"])
def bulk_parse_resumes(job_id):
    """Parse multiple uploaded candidate resumes and extract names, emails, and matched skills."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"success": False, "error": "Recruiter authentication required."}), 401
        files = request.files.getlist("files") or request.files.getlist("file")
        if not files:
            return jsonify({"success": False, "error": "No resume files uploaded."}), 400

        target_role = request.form.get("role") or request.form.get("roleTitle") or "Software Engineer"
        parsed_candidates = []

        from app.services.resume_parser import extract_text

        db = get_mongo_db()
        job_req_skills: list[str] = []
        if db is not None and job_id:
            target_job = db.recruiter_jobs.find_one(
                {"$or": [{"id": job_id}, {"_id": job_id}]},
                {"skills_required": 1},
            ) or {}
            job_req_skills = [
                str(sk).strip().lower()
                for sk in (target_job.get("skills_required") or [])
                if str(sk).strip()
            ]

        common_skills = [
            "JavaScript", "TypeScript", "Python", "Java", "React", "Node.js", "Next.js",
            "SQL", "MongoDB", "PostgreSQL", "Docker", "AWS", "Kubernetes", "Git", "C++",
            "HTML", "CSS", "Tailwind CSS", "Redux", "GraphQL", "REST APIs", "FastAPI",
        ]
        skill_patterns = [
            (sk, re.compile(r"(?<![a-zA-Z0-9])" + re.escape(sk.lower()) + r"(?![a-zA-Z0-9])"))
            for sk in common_skills
        ]

        for f in files:
            if not f or not f.filename:
                continue
            fname = f.filename
            fbytes = f.read()
            if not fbytes:
                continue

            text = ""
            try:
                text = extract_text(fbytes, f.content_type)
            except Exception:
                try:
                    if fname.lower().endswith(".pdf"):
                        import pymupdf
                        doc = pymupdf.open(stream=fbytes, filetype="pdf")
                        text = "\n".join([page.get_text() for page in doc])
                    elif fname.lower().endswith((".docx", ".doc")):
                        import docx
                        doc = docx.Document(io.BytesIO(fbytes))
                        text = "\n".join([p.text for p in doc.paragraphs if p.text.strip()])
                    else:
                        text = fbytes.decode("utf-8", errors="ignore")
                except Exception:
                    text = ""

            clean_text = text.strip()
            text_lower = clean_text.lower()

            candidate_name = ""
            lines = [l.strip() for l in clean_text.split("\n") if l.strip()]
            for line in lines[:3]:
                words = line.split()
                if 1 <= len(words) <= 4 and all(re.match(r"^[A-Za-z\.\'-]+$", w) for w in words):
                    if not any(k in line.lower() for k in ["resume", "curriculum", "page", "email", "phone"]):
                        candidate_name = line.title()
                        break

            if not candidate_name:
                base_name = os.path.splitext(fname)[0]
                cleaned = re.sub(r"[-_]+", " ", base_name)
                cleaned = re.sub(r"(?i)\b(resume|cv|profile)\b", "", cleaned).strip()
                candidate_name = cleaned.title() if cleaned else "Candidate"

            email_match = re.search(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", clean_text)
            if email_match:
                candidate_email = email_match.group(0).lower()
            else:
                slug = re.sub(r"[^a-z0-9]+", ".", candidate_name.lower()).strip(".")
                candidate_email = f"{slug or 'applicant'}@candidate.progeni.atlas"

            found_skills = [sk for sk, rx in skill_patterns if rx.search(text_lower)]

            if job_req_skills:
                found_lower = {sk.lower() for sk in found_skills}
                matched_count = sum(1 for req in job_req_skills if req in found_lower)
                match_score = round((matched_count / len(job_req_skills)) * 100)
            else:
                match_score = min(100, len(found_skills) * 12) if found_skills else None

            parsed_candidates.append({
                "candidateId": str(uuid.uuid4()),
                "name": candidate_name,
                "email": candidate_email,
                "skills": found_skills[:5],
                "matchScore": match_score,
                "filename": fname,
                "parsedText": clean_text[:2000]
            })

        if not parsed_candidates:
            return jsonify({"success": False, "error": "No valid resume documents could be read."}), 422

        return jsonify({
            "success": True,
            "candidates": parsed_candidates,
            "count": len(parsed_candidates)
        }), 200

    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@recruiter_bp.route("/api/recruiter/schedules/generate", methods=["POST"])
def generate_bulk_schedules():
    """Generate non-conflicting interview timeslots across upcoming business days."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"error": "Recruiter authentication required."}), 401
        data = request.get_json() or {}
        candidates = data.get("candidates", [])
        candidate_ids = data.get("candidateIds", [])
        duration_minutes = int(data.get("interviewDurationMinutes") or 30)

        candidates_by_id = {c.get("candidateId"): c for c in candidates if isinstance(c, dict)}
        available_times = ["10:00", "11:00", "14:00", "15:00", "16:00"]
        now = datetime.now(timezone.utc)
        curr_day = now + timedelta(days=1)

        proposals = []
        slot_idx = 0
        day_offset = 0

        for idx, cid in enumerate(candidate_ids):
            cand_info = candidates_by_id.get(cid, {})
            target_date = curr_day + timedelta(days=day_offset)
            while target_date.weekday() >= 5:
                day_offset += 1
                target_date = curr_day + timedelta(days=day_offset)

            time_slot = available_times[slot_idx]
            date_str = target_date.strftime("%Y-%m-%d")

            proposals.append({
                "candidateId": cid,
                "candidateName": cand_info.get("name") or f"Candidate {idx + 1}",
                "candidateEmail": cand_info.get("email") or f"candidate_{idx + 1}@applicant.local",
                "proposedDate": date_str,
                "proposedTime": time_slot,
                "durationMinutes": duration_minutes,
            })

            slot_idx += 1
            if slot_idx >= len(available_times):
                slot_idx = 0
                day_offset += 1

        return jsonify({
            "success": True,
            "proposals": proposals,
            "count": len(proposals)
        }), 200

    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@recruiter_bp.route("/api/recruiter/schedules/confirm", methods=["POST"])
def confirm_bulk_schedules():
    """Persist scheduled candidate sessions in bulk, generate tokens, and optionally notify candidates."""
    try:
        user = get_current_recruiter()
        if not user:
            return jsonify({"error": "Recruiter authentication required."}), 401

        recruiter_id = str(user.get("id") or user.get("_id"))
        recruiter_email = user.get("email", "").strip().lower()
        org_id = str(user.get("org_id")) if user.get("org_id") else None

        recruiter_bal = get_user_wallet_balance(recruiter_id, org_id)
        if recruiter_bal <= 0:
            return jsonify({
                "success": False,
                "error": "Insufficient wallet balance. Your balance is 0 credits. Please recharge your account in Billing.",
                "error_code": "INSUFFICIENT_CREDITS"
            }), 402

        data = request.get_json() or {}
        job_id = data.get("jobId")
        role = data.get("role") or "Software Engineer"
        schedules = data.get("schedules", [])
        notify = data.get("notifyCandidates", True)
        custom_message = data.get("message", "")

        db = get_mongo_db()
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
        base_jd = custom_message or f"Technical interview for {role} role."
        if industry_context:
            base_jd = f"Industry context: {industry_context}\n{base_jd}"

        job_jd = ""
        if job_id and job_id != "custom" and db is not None:
            try:
                _jd_doc = db.job_profiles.find_one(
                    {"$or": [{"id": job_id}, {"_id": job_id}]},
                    {"job_description": 1},
                )
                if _jd_doc:
                    job_jd = str(_jd_doc.get("job_description") or "")
            except Exception:
                job_jd = ""
        frontend_base = os.environ.get("FRONTEND_BASE_URL", "http://localhost:3000").rstrip("/")
        now = datetime.now(timezone.utc)
        confirmed_count = 0
        email_results = []

        session_records: list[dict] = []
        invitation_records: list[dict] = []
        email_jobs: list[dict] = []

        for sch in schedules:
            cand_id = sch.get("candidateId") or str(uuid.uuid4())
            cand_name = sch.get("candidateName") or "Candidate"
            cand_email = sch.get("candidateEmail", "").strip().lower()
            sched_date = sch.get("scheduledDate") or (now + timedelta(days=1)).strftime("%Y-%m-%d")
            sched_time = sch.get("scheduledTime") or "10:00"
            duration = int(sch.get("durationMinutes") or 30)

            session_id = str(uuid.uuid4())
            invitation_id = str(uuid.uuid4())
            invite_url = f"{frontend_base}/candidate/interview/{session_id}"
            sched_iso = f"{sched_date}T{sched_time}:00Z"

            session_records.append({
                "id": session_id,
                "session_id": session_id,
                "recruiter_id": recruiter_id,
                "recruiter_email": recruiter_email,
                "org_id": org_id,
                "company_name": company_name,
                "candidate_id": cand_id,
                "candidate_name": cand_name,
                "candidate_email": cand_email,
                "job_profile_id": job_id if job_id != "custom" else None,
                "target_position": role,
                "job_title": role,
                "role_title": role,
                "department": "Engineering",
                "skills": ["Technical Interview"],
                "status": "scheduled",
                "student_status": "inprocess",
                "current_stage": "intro",
                "agent_state": "ready",
                "scheduled_at": sched_iso,
                "scheduled_date": sched_date,
                "scheduled_time": sched_time,
                "duration_minutes": duration,
                "config": {
                    "is_practice": False,
                    "job_role": role,
                    "job_description": base_jd,
                    "industry": industry_context,
                    "industry_code": raw_industry,
                },
                "created_at": now.isoformat(),
                "updated_at": now.isoformat()
            })

            invitation_records.append({
                "id": invitation_id,
                "session_id": session_id,
                "sessionId": session_id,
                "candidate_id": cand_id,
                "candidate_email": cand_email,
                "candidate_name": cand_name,
                "recruiter_id": recruiter_id,
                "recruiter_email": recruiter_email,
                "org_id": org_id,
                "job_title": role,
                "company_name": company_name,
                "org_name": company_name,
                "session_type": "TECHNICAL",
                "status": "PENDING",
                "message": custom_message or f"You have been invited for a {role} screening interview.",
                "scheduled_at": sched_iso,
                "scheduled_date": sched_date,
                "scheduled_time": sched_time,
                "duration_minutes": duration,
                "invite_url": invite_url,
                "expires_at": (now + timedelta(days=7)).isoformat(),
                "created_at": now.isoformat(),
                "updated_at": now.isoformat()
            })

            if notify and cand_email:
                email_jobs.append({
                    "to_email": cand_email,
                    "candidate_name": cand_name,
                    "role": role,
                    "company_name": company_name,
                    "invite_url": invite_url,
                    "interview_date": sched_date,
                    "interview_time": sched_time,
                    "recruiter_name": user.get("full_name") or user.get("name") or "Recruiting Team",
                    "recruiter_email": recruiter_email,
                    "jd_text": job_jd,
                    "duration_minutes": duration,
                })

            confirmed_count += 1

        if db is not None and session_records:
            db.interview_sessions.insert_many(session_records)
            db.interview_invitations.insert_many(invitation_records)

        if email_jobs:
            import threading

            def _send_bulk_invites(jobs: list[dict]) -> None:
                for job in jobs:
                    try:
                        send_interview_invite_email_smtp(**job)
                    except Exception:
                        pass

            threading.Thread(target=_send_bulk_invites, args=(email_jobs,), daemon=True).start()
            email_results = [{"email": j["to_email"], "queued": True} for j in email_jobs]

        requested_count = len(email_results)
        message = f"Successfully scheduled {confirmed_count} candidate interview(s)."
        if requested_count:
            message += f" Queued {requested_count} invitation email(s) for delivery."
        else:
            message += " No notification emails were requested."

        return jsonify({
            "success": True,
            "confirmedCount": confirmed_count,
            "message": message,
            "emailRequested": requested_count,
            "emailsQueued": requested_count,
            "emailResults": email_results,
        }), 200

    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500

