"""
Progeni Atlas â€” Super Admin Blueprint
======================================
Platform overview, catalog, health, audit logs, user administration,
organizations, entitlements, quotas, packages, AI configuration, billing accounts.
"""

import os
import uuid
import re
import time
import traceback
from datetime import datetime, timezone, timedelta
from core.http_utils import generic_500
from flask import Blueprint, request, jsonify, g, make_response

import pymongo
from bson import ObjectId
from core.db import get_mongo_db, check_mongo_connection, check_qdrant_connection
from core.audit_chain import chain_append
from core.security import (
    _authenticate_request, resolve_user, require_auth, require_super_admin
)
from core.catalog import (
    _catalog_rows, _catalog_collection, _normalize_catalog_payload,
    _catalog_string_list, _catalog_id, _ensure_catalog_seeded,
    DRILL_CATALOG_COLLECTION, SKILL_CATALOG_COLLECTION, DRILL_CATALOG
)

super_admin_bp = Blueprint("super_admin_bp", __name__)

@super_admin_bp.route("/api/super-admin/catalog", methods=["GET"])
@require_super_admin
def list_admin_catalog():
    try:
        return jsonify({
            "success": True,
            "skills": _catalog_rows("skills", strict=True),
            "drills": _catalog_rows("drills", strict=True),
        }), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "Catalog database unavailable"}), 503


@super_admin_bp.route("/api/super-admin/catalog/<kind>", methods=["POST"])
@require_super_admin
def create_catalog_item(kind):
    if kind not in {"skills", "drills"}:
        return jsonify({"success": False, "error": "Catalog type must be 'skills' or 'drills'"}), 404
    try:
        item = _normalize_catalog_payload(kind, request.get_json(silent=True) or {})
        db = get_mongo_db()
        _ensure_catalog_seeded(db)
        now = datetime.now(timezone.utc)
        item.update({"created_at": now, "updated_at": now, "updated_by": g.user.get("email")})
        _catalog_collection(db, kind).insert_one(item)
        response_item = dict(item)
        response_item.pop("_id", None)
        response_item["created_at"] = now.isoformat()
        response_item["updated_at"] = now.isoformat()
        return jsonify({"success": True, "item": response_item}), 201
    except pymongo.errors.DuplicateKeyError:
        return jsonify({"success": False, "error": "An item with this id already exists"}), 409
    except ValueError as exc:
        return jsonify({"success": False, "error": generic_500(exc)}), 400
    except Exception as exc:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(exc)}), 500


@super_admin_bp.route("/api/super-admin/catalog/<kind>/<item_id>", methods=["PUT", "DELETE"])
@require_super_admin
def update_catalog_item(kind, item_id):
    if kind not in {"skills", "drills"}:
        return jsonify({"success": False, "error": "Catalog type must be 'skills' or 'drills'"}), 404
    try:
        db = get_mongo_db()
        _ensure_catalog_seeded(db)
        collection = _catalog_collection(db, kind)
        if not collection.find_one({"id": item_id}):
            return jsonify({"success": False, "error": "Catalog item not found"}), 404
        update = {"active": False} if request.method == "DELETE" else _normalize_catalog_payload(
            kind, request.get_json(silent=True) or {}, item_id
        )
        update.update({"updated_at": datetime.now(timezone.utc), "updated_by": g.user.get("email")})
        collection.update_one({"id": item_id}, {"$set": update})
        item = collection.find_one({"id": item_id})
        item.pop("_id", None)
        for key in ("created_at", "updated_at"):
            if isinstance(item.get(key), datetime):
                item[key] = item[key].isoformat()
        return jsonify({"success": True, "item": item}), 200
    except ValueError as exc:
        return jsonify({"success": False, "error": generic_500(exc)}), 400
    except Exception as exc:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(exc)}), 500

# ------------------------------------------------------------------------------
# SUPER ADMIN PLATFORM MANAGEMENT & GOVERNANCE ENDPOINTS
# ------------------------------------------------------------------------------

@super_admin_bp.route("/api/super-admin/overview", methods=["GET"])
@require_super_admin
def super_admin_overview():
    try:
        db = get_mongo_db()
        org_docs = list(db.organizations.find({})) if db is not None else []
        user_docs = list(db.users.find({})) if db is not None else []
        session_docs = list(db.interview_sessions.find({})) if db is not None else []

        candidates_count = sum(1 for u in user_docs if str(u.get("role", "")).lower() == "candidate")
        recruiters_count = sum(1 for u in user_docs if str(u.get("role", "")).lower() in ("recruiter", "hr"))
        completed_interviews = sum(1 for s in session_docs if str(s.get("status", "")).lower() in ("completed", "evaluated"))

        org_items = []
        for org in org_docs:
            org_id = str(org.get("id") or org.get("_id"))
            org_candidates = sum(1 for u in user_docs if str(u.get("org_id")) == org_id and str(u.get("role", "")).lower() == "candidate")
            org_sessions = [s for s in session_docs if str(s.get("org_id")) == org_id]
            org_completed = sum(1 for s in org_sessions if str(s.get("status", "")).lower() in ("completed", "evaluated"))
            org_items.append({
                "id": org_id,
                "name": org.get("name", "Unnamed Org"),
                "candidates": org_candidates,
                "interviews": len(org_sessions),
                "completed": org_completed,
                "completionRate": round((org_completed / len(org_sessions) * 100), 1) if org_sessions else 0
            })

        mongo_health = check_mongo_connection()
        db_ok = mongo_health.get("status") in ("connected", "ok", "disabled")
        return jsonify({
            "success": True,
            "stats": {
                "organizations": len(org_docs),
                "candidates": candidates_count,
                "interviews": len(session_docs),
                "completedInterviews": completed_interviews,
                "recruiters": recruiters_count
            },
            "organizations": org_items,
            "platformHealth": {
                "database": "operational" if db_ok else "degraded",
                "api": "operational"
            }
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/security-alerts", methods=["GET"])
@require_super_admin
def super_admin_security_alerts():
    """Recent wallet/credit abuse anomaly alerts (read-only)."""
    try:
        from core.anomaly import recent_alerts

        limit = request.args.get("limit", 50, type=int) or 50
        alerts = recent_alerts(limit=max(1, min(200, int(limit))))
        return jsonify({"success": True, "count": len(alerts), "alerts": alerts}), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500


@super_admin_bp.route("/api/super-admin/system-health", methods=["GET"])
@require_super_admin
def super_admin_system_health():
    try:
        mongo_status = check_mongo_connection()
        qdrant_status = check_qdrant_connection()
        db_healthy = mongo_status.get("status") in ("connected", "ok")
        qdrant_healthy = qdrant_status.get("status") in ("connected", "ok")

        livekit_enabled = (os.environ.get("LIVEKIT_ENABLED") or "true").strip().lower() not in ("0", "false", "no")
        livekit_url = (os.environ.get("LIVEKIT_URL") or "").strip()
        livekit_key = (os.environ.get("LIVEKIT_API_KEY") or "").strip()
        livekit_secret = (os.environ.get("LIVEKIT_API_SECRET") or "").strip()
        livekit_placeholder = any(
            v.startswith("your_") or "example" in v.lower()
            for v in (livekit_url, livekit_key, livekit_secret) if v
        )
        livekit_ok = bool(livekit_enabled and livekit_url and livekit_key and livekit_secret and not livekit_placeholder)

        cloudinary_ok = bool(
            (os.environ.get("CLOUDINARY_URL") or "").strip()
            or (
                (os.environ.get("CLOUDINARY_CLOUD_NAME") or "").strip()
                and (os.environ.get("CLOUDINARY_API_KEY") or "").strip()
                and (os.environ.get("CLOUDINARY_API_SECRET") or "").strip()
            )
        )

        services = [
            {
                "key": "mongodb",
                "label": "MongoDB Atlas",
                "status": "operational" if db_healthy else "degraded",
                "detail": "Document & Session storage active" if db_healthy else f"MongoDB status: {mongo_status.get('status', 'unavailable')}",
            },
            {
                "key": "qdrant",
                "label": "Qdrant Vector Engine",
                "status": "operational" if qdrant_healthy else "degraded",
                "detail": "Semantic search engine active" if qdrant_healthy else f"Qdrant status: {qdrant_status.get('status', 'unavailable')}",
            },
            {"key": "api", "label": "Enterprise API Server", "status": "operational", "detail": "Flask API process responding"},
            {"key": "auth", "label": "JWT & RBAC Gatekeeper", "status": "operational", "detail": "Token validation and session security active"},
            {
                "key": "livekit",
                "label": "LiveKit WebRTC Media Server",
                "status": "operational" if livekit_ok else "degraded",
                "detail": "LiveKit credentials configured" if livekit_ok else "LiveKit disabled or credentials not configured",
            },
            {
                "key": "cloudinary",
                "label": "Cloudinary Storage",
                "status": "operational" if cloudinary_ok else "degraded",
                "detail": "Cloudinary credentials configured" if cloudinary_ok else "Cloudinary credentials not configured",
            },
        ]
        op_count = sum(1 for s in services if s["status"] == "operational")

        return jsonify({
            "success": True,
            "overall": "operational" if op_count == len(services) else "degraded",
            "operationalCount": op_count,
            "totalCount": len(services),
            "services": services,
            "checkedAt": datetime.now(timezone.utc).isoformat()
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/audit-logs", methods=["GET"])
@require_super_admin
def super_admin_audit_logs():
    try:
        db = get_mongo_db()
        limit = int(request.args.get("limit", 25))
        action_filter = request.args.get("action", "").strip().lower()

        logs = []
        if db is not None:
            query = {}
            if action_filter:
                query["action"] = {"$regex": action_filter, "$options": "i"}
            docs = list(db.audit_logs.find(query).sort("created_at", -1).limit(limit))
            for d in docs:
                logs.append({
                    "id": str(d.get("id") or d.get("_id")),
                    "actorId": str(d.get("actor_id") or d.get("actorId") or ""),
                    "actorEmail": d.get("actor_email") or d.get("actorEmail") or "admin@progeni.atlas",
                    "actorName": d.get("actor_name") or d.get("actorName") or "Super Administrator",
                    "action": d.get("action", "system.event"),
                    "entityType": d.get("entity_type") or d.get("entityType") or "session",
                    "entityId": str(d.get("entity_id") or d.get("entityId") or ""),
                    "detail": d.get("detail") or {},
                    "orgId": str(d.get("org_id") or d.get("orgId") or ""),
                    "timestamp": d.get("timestamp") or d.get("created_at") or datetime.now(timezone.utc).isoformat()
                })

        return jsonify({
            "success": True,
            "logs": logs,
            "items": logs,
            "total": len(logs),
            "count": len(logs),
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/organizations", methods=["GET", "POST"])
@require_super_admin
def super_admin_organizations():
    try:
        db = get_mongo_db()
        if request.method == "POST":
            data = request.get_json() or {}
            name = data.get("name", "").strip()
            if not name:
                return jsonify({"success": False, "error": "Organization name is required"}), 400
            org_id = str(uuid.uuid4())
            new_org = {
                "id": org_id,
                "name": name,
                "slug": data.get("slug") or re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-"),
                "tier": data.get("tier", "growth"),
                "status": "active",
                "company_size": data.get("companySize", "50-200"),
                "billing_email": data.get("billingEmail", ""),
                "created_at": datetime.now(timezone.utc).isoformat(),
                "updated_at": datetime.now(timezone.utc).isoformat()
            }
            if db is not None:
                db.organizations.insert_one(new_org)
            new_org.pop("_id", None)
            return jsonify({"success": True, "organization": new_org}), 201

        # GET
        q = request.args.get("q", "").strip().lower()
        status_filter = request.args.get("status", "all").strip().lower()
        limit = int(request.args.get("limit", 50))

        org_docs = list(db.organizations.find({})) if db is not None else []
        if not org_docs and db is not None:
            default_org = {
                "id": "org-progeni-atlas-hq",
                "name": "Progeni Atlas Enterprise HQ",
                "slug": "progeni-atlas-hq",
                "tier": "enterprise",
                "status": "active",
                "company_size": "500+",
                "billing_email": "billing@progeni.atlas",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "updated_at": datetime.now(timezone.utc).isoformat()
            }
            db.organizations.insert_one(default_org)
            org_docs = [default_org]

        user_docs = list(db.users.find({})) if db is not None else []
        session_docs = list(db.interview_sessions.find({})) if db is not None else []

        items = []
        for org in org_docs:
            org_id = str(org.get("id") or org.get("_id"))
            org_status = str(org.get("status", "active")).lower()
            org_name = org.get("name", "Unnamed")
            if status_filter != "all" and org_status != status_filter:
                continue
            if q and q not in org_name.lower():
                continue

            cands = sum(1 for u in user_docs if str(u.get("org_id")) == org_id)
            sess = sum(1 for s in session_docs if str(s.get("org_id")) == org_id)
            items.append({
                "id": org_id,
                "name": org_name,
                "slug": org.get("slug") or org_name.lower().replace(" ", "-"),
                "tier": str(org.get("tier", "growth")).title(),
                "status": org_status,
                "companySize": org.get("company_size") or "50-200",
                "billingEmail": org.get("billing_email") or "",
                "candidateCount": cands,
                "interviewCount": sess,
                "createdAt": org.get("created_at") or datetime.now(timezone.utc).isoformat()
            })

        return jsonify({
            "success": True,
            "items": items[:limit],
            "total": len(items)
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/organizations/<org_id>", methods=["GET"])
@require_super_admin
def super_admin_organization_detail(org_id):
    try:
        db = get_mongo_db()
        org = db.organizations.find_one({"$or": [{"id": org_id}, {"_id": org_id}]}) if db is not None else None
        if not org and org_id in ("org-progeni-atlas-hq", "default"):
            org = {
                "id": org_id,
                "name": "Progeni Atlas Enterprise HQ",
                "slug": "progeni-atlas-hq",
                "tier": "enterprise",
                "status": "active",
                "company_size": "500+",
                "billing_email": "billing@progeni.atlas",
                "website": "https://progeni.atlas",
                "created_at": datetime.now(timezone.utc).isoformat()
            }
        elif not org:
            return jsonify({"success": False, "error": f"Organization {org_id} not found"}), 404

        actual_org_id = str(org.get("id") or org.get("_id"))
        user_docs = list(db.users.find({"org_id": actual_org_id})) if db is not None else []
        session_docs = list(db.interview_sessions.find({"org_id": actual_org_id})) if db is not None else []
        job_docs = list(db.recruiter_jobs.find({"$or": [{"org_id": actual_org_id}, {"company_name": org.get("name")}]})) if db is not None else []

        cands = sum(1 for u in user_docs if str(u.get("role", "")).lower() == "candidate")
        recrs = sum(1 for u in user_docs if str(u.get("role", "")).lower() in ("recruiter", "hr"))

        users_list = []
        for u in user_docs:
            users_list.append({
                "id": str(u.get("id") or u.get("_id")),
                "email": u.get("email", ""),
                "fullName": u.get("full_name") or u.get("name") or "User",
                "role": str(u.get("role", "candidate")),
                "status": str(u.get("status", "active")),
                "createdAt": u.get("created_at")
            })

        interviews_list = []
        for s in session_docs:
            interviews_list.append({
                "id": str(s.get("id") or s.get("_id")),
                "candidateName": s.get("candidate_name") or s.get("candidate_email") or "Candidate",
                "candidateEmail": s.get("candidate_email"),
                "jobTitle": s.get("job_title") or s.get("role_title") or "Software Engineer",
                "status": str(s.get("status", "scheduled")),
                "overallScore": s.get("total_score"),
                "createdAt": s.get("created_at")
            })

        jobs_list = []
        for j in job_docs:
            jobs_list.append({
                "id": str(j.get("id") or j.get("_id")),
                "title": j.get("title") or j.get("role_title") or "Technical Role",
                "department": j.get("department") or "Engineering",
                "status": str(j.get("status", "active")),
                "createdAt": j.get("created_at")
            })

        return jsonify({
            "success": True,
            "organization": {
                "id": actual_org_id,
                "name": org.get("name", "Organization"),
                "slug": org.get("slug") or org.get("name", "").lower().replace(" ", "-"),
                "tier": str(org.get("tier", "growth")).title(),
                "status": str(org.get("status", "active")).lower(),
                "companySize": org.get("company_size") or "",
                "billingEmail": org.get("billing_email") or "",
                "website": org.get("website", ""),
                "candidateCount": cands,
                "recruiterCount": recrs,
                "interviewCount": len(session_docs),
                "jobCount": len(job_docs),
                "createdAt": org.get("created_at")
            },
            "users": users_list,
            "interviews": interviews_list,
            "jobs": jobs_list,
            "billing": (
                lambda acc: _normalize_billing_account(acc) if acc else None
            )(
                db.billing_accounts.find_one({"$or": [{"orgId": actual_org_id}, {"org_id": actual_org_id}]})
                if db is not None
                else None
            )
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/organizations/<org_id>/status", methods=["PATCH"])
@require_super_admin
def super_admin_update_org_status(org_id):
    try:
        db = get_mongo_db()
        data = request.get_json() or {}
        new_status = data.get("status", "active").strip().lower()
        if db is not None:
            db.organizations.update_one(
                {"$or": [{"id": org_id}, {"_id": org_id}]},
                {"$set": {"status": new_status, "updated_at": datetime.now(timezone.utc).isoformat()}}
            )
        return jsonify({"success": True, "status": new_status}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/organizations/<org_id>/free-quota", methods=["GET", "POST", "PATCH"])
@require_super_admin
def super_admin_org_free_quota(org_id):
    try:
        db = get_mongo_db()
        if request.method in ("PATCH", "POST"):
            data = request.get_json() or {}
            update_fields = {
                "free_quota_override": data,
                "updated_at": datetime.now(timezone.utc).isoformat()
            }
            if db is not None:
                db.organizations.update_one(
                    {"$or": [{"id": org_id}, {"_id": org_id}]},
                    {"$set": update_fields}
                )
            return jsonify({"success": True, "message": "Organization free quota override updated successfully"}), 200

        org = db.organizations.find_one({"$or": [{"id": org_id}, {"_id": org_id}]}) if db is not None else {}
        override = org.get("free_quota_override") if org else {}
        return jsonify({
            "success": True,
            "entitlement": override or {
                "org_id": org_id,
                "is_free_quotas_enabled": True,
                "free_demo_count_override": 10,
                "max_demo_duration_seconds_override": 1800,
                "promo_bonus_allowance": 0
            }
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/users", methods=["GET"])
@require_super_admin
def super_admin_users():
    try:
        db = get_mongo_db()
        limit = int(request.args.get("limit", 500))
        role_filter = request.args.get("role", "all").strip().lower()
        search = (request.args.get("search") or request.args.get("q") or "").strip().lower()

        user_docs = list(db.users.find({})) if db is not None else []
        org_docs = {str(o.get("id") or o.get("_id")): o.get("name") for o in (db.organizations.find({}) if db is not None else [])}

        users_list = []
        for u in user_docs:
            uid = str(u.get("id") or u.get("_id"))
            role = str(u.get("role", "candidate")).lower()
            if role_filter != "all" and role != role_filter:
                continue
            email = u.get("email", "")
            name = u.get("full_name") or u.get("name") or "User"
            if search and search not in email.lower() and search not in name.lower():
                continue

            org_id = str(u.get("org_id")) if u.get("org_id") else None
            org_name = org_docs.get(org_id) if org_id else None

            users_list.append({
                "id": uid,
                "email": email,
                "fullName": name,
                "role": role,
                "status": str(u.get("status", "active")).lower(),
                "orgId": org_id,
                "organizationName": org_name,
                "createdAt": u.get("created_at") or datetime.now(timezone.utc).isoformat()
            })

        return jsonify({
            "success": True,
            "users": users_list[:limit],
            "items": users_list[:limit],
            "total": len(users_list)
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/users/<user_id>/role", methods=["PATCH"])
@require_super_admin
def super_admin_update_user_role(user_id):
    try:
        db = get_mongo_db()
        data = request.get_json() or {}
        new_role = data.get("role", "candidate").strip().lower()
        if db is not None:
            db.users.update_one(
                {"$or": [{"id": user_id}, {"_id": user_id}, {"email": user_id.lower()}]},
                {"$set": {"role": new_role, "updated_at": datetime.now(timezone.utc).isoformat()}}
            )
        return jsonify({"success": True, "role": new_role}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/users/<user_id>/status", methods=["PATCH"])
@require_super_admin
def super_admin_update_user_status(user_id):
    try:
        db = get_mongo_db()
        data = request.get_json() or {}
        new_status = data.get("status", "active").strip().lower()
        if db is not None:
            db.users.update_one(
                {"$or": [{"id": user_id}, {"_id": user_id}, {"email": user_id.lower()}]},
                {"$set": {"status": new_status, "updated_at": datetime.now(timezone.utc).isoformat()}}
            )
        return jsonify({"success": True, "status": new_status}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/users/<user_id>/aptitude", methods=["GET"])
@require_super_admin
def super_admin_user_aptitude(user_id):
    """Per-user aptitude profile: attempts, aggregates, section accuracy, integrity."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503

        user = db.users.find_one(
            {"$or": [{"id": user_id}, {"_id": user_id}, {"email": user_id.lower()}]},
            {"_id": 0, "id": 1, "email": 1, "full_name": 1, "name": 1, "role": 1, "status": 1},
        )
        if not user:
            return jsonify({"success": False, "error": "User not found"}), 404

        owner_id = str(user.get("id") or user_id)
        owner_email = str(user.get("email") or "").strip().lower()

        owner_query: dict = {"candidateId": owner_id}
        if owner_email:
            owner_query = {"$or": [{"candidateId": owner_id}, {"candidateEmail": owner_email}]}

        projection = {
            "_id": 0, "sessionId": 1, "templateId": 1, "templateTitle": 1, "status": 1,
            "startedAt": 1, "completedAt": 1, "terminatedReason": 1, "durationMinutes": 1,
            "scorecard.overallScore": 1, "scorecard.accuracyPercent": 1,
            "scorecard.percentile": 1, "scorecard.trustScore": 1,
            "scorecard.integrityVerdict": 1, "scorecard.sectionBreakdown": 1,
        }
        sessions = list(
            db.aptitude_sessions.find(owner_query, projection)
            .sort("startedAt", -1)
            .limit(100)
        )

        completed = [s for s in sessions if str(s.get("status") or "").lower() == "completed"]
        scores = [float((s.get("scorecard") or {}).get("overallScore") or 0) for s in completed]
        accuracies = [float((s.get("scorecard") or {}).get("accuracyPercent") or 0) for s in completed]
        trusts = [float((s.get("scorecard") or {}).get("trustScore") or 0) for s in completed]
        percentiles = [
            float((s.get("scorecard") or {}).get("percentile"))
            for s in completed
            if (s.get("scorecard") or {}).get("percentile") is not None
        ]

        sections: dict = {}
        for session in completed:
            for name, sec in ((session.get("scorecard") or {}).get("sectionBreakdown") or {}).items():
                agg = sections.setdefault(name, {"section": name, "attempted": 0, "correct": 0})
                agg["attempted"] += int(sec.get("attempted") or 0)
                agg["correct"] += int(sec.get("correct") or 0)

        attempts = []
        for session in sessions:
            scorecard = session.get("scorecard") or {}
            attempts.append({
                "sessionId": session.get("sessionId"),
                "templateId": session.get("templateId"),
                "templateTitle": session.get("templateTitle") or "Aptitude Assessment",
                "status": str(session.get("status") or "in_progress").lower(),
                "overallScore": scorecard.get("overallScore"),
                "accuracyPercent": scorecard.get("accuracyPercent"),
                "percentile": scorecard.get("percentile"),
                "trustScore": scorecard.get("trustScore"),
                "integrityVerdict": scorecard.get("integrityVerdict"),
                "startedAt": session.get("startedAt"),
                "completedAt": session.get("completedAt"),
                "durationMinutes": session.get("durationMinutes"),
                "terminatedReason": session.get("terminatedReason"),
            })

        return jsonify({
            "success": True,
            "user": {
                "id": owner_id,
                "email": user.get("email"),
                "name": user.get("full_name") or user.get("name"),
                "role": user.get("role"),
                "status": user.get("status"),
            },
            "summary": {
                "attempts": len(sessions),
                "completed": len(completed),
                "inProgress": sum(1 for s in sessions if str(s.get("status") or "").lower() == "in_progress"),
                "terminated": sum(1 for s in sessions if str(s.get("status") or "").lower() == "terminated"),
                "bestScore": max(scores) if scores else None,
                "avgScore": round(sum(scores) / len(scores), 1) if scores else None,
                "avgAccuracy": round(sum(accuracies) / len(accuracies), 1) if accuracies else None,
                "avgTrust": round(sum(trusts) / len(trusts), 1) if trusts else None,
                "bestPercentile": max(percentiles) if percentiles else None,
            },
            "sections": [
                {
                    "section": value["section"],
                    "attempted": value["attempted"],
                    "correct": value["correct"],
                    "accuracy": round(value["correct"] / value["attempted"] * 100, 1) if value["attempted"] else 0.0,
                }
                for value in sections.values()
            ],
            "attempts": attempts,
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/users/<user_id>/free-quota", methods=["GET", "POST", "PATCH"])
@require_super_admin
def super_admin_user_free_quota(user_id):
    try:
        db = get_mongo_db()
        if request.method in ("PATCH", "POST"):
            data = request.get_json() or {}
            update_fields = {
                "free_quota_override": data,
                "updated_at": datetime.now(timezone.utc).isoformat()
            }
            if db is not None:
                db.users.update_one(
                    {"$or": [{"id": user_id}, {"_id": user_id}, {"email": user_id.lower()}]},
                    {"$set": update_fields}
                )
            return jsonify({"success": True, "message": "User free quota override saved"}), 200

        u = db.users.find_one({"$or": [{"id": user_id}, {"_id": user_id}, {"email": user_id.lower()}]}) if db is not None else {}
        override = u.get("free_quota_override") if u else {}
        return jsonify({
            "success": True,
            "entitlement": override or {
                "user_id": user_id,
                "is_free_quotas_enabled": True,
                "free_demo_count": 3,
                "default_free_demo_count": 3,
                "max_demo_duration_seconds": 600,
                "promo_bonus_allowance": 0
            }
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/interviews", methods=["GET"])
@super_admin_bp.route("/api/super-admin/interviews/<session_id>", methods=["GET"])
@require_super_admin
def super_admin_interviews(session_id=None):
    try:
        db = get_mongo_db()
        target_id = session_id or request.args.get("id")
        if target_id:
            s = db.interview_sessions.find_one({"$or": [{"id": target_id}, {"_id": target_id}]}) if db is not None else None
            if not s:
                return jsonify({"success": False, "error": "Interview session not found"}), 404

            c_name = s.get("candidate_name") or s.get("candidate_email") or "Candidate"
            role_t = s.get("job_title") or s.get("role_title") or s.get("target_position") or "Software Engineer"
            violations = s.get("proctoring_violations", [])
            v_count = len(violations) if isinstance(violations, list) else 0

            return jsonify({
                "success": True,
                "session": {
                    "id": str(s.get("id") or s.get("_id")),
                    "orgId": str(s.get("org_id") or ""),
                    "organizationName": s.get("company_name") or "Progeni Atlas Assessment",
                    "candidateId": str(s.get("candidate_id") or ""),
                    "candidateName": c_name,
                    "candidateEmail": s.get("candidate_email"),
                    "recruiterId": str(s.get("recruiter_id") or ""),
                    "status": str(s.get("status", "scheduled")).lower(),
                    "currentStage": s.get("stage", "technical"),
                    "sessionType": s.get("session_type", "technical"),
                    "mode": s.get("mode", "real"),
                    "jobTitle": role_t,
                    "durationMinutes": s.get("duration_minutes", 45),
                    "overallScore": s.get("total_score"),
                    "proctoringFlags": v_count,
                    "scheduledAt": s.get("scheduled_at") or s.get("created_at"),
                    "startedAt": s.get("started_at"),
                    "endedAt": s.get("ended_at") or s.get("finished_at"),
                    "createdAt": s.get("created_at")
                }
            }), 200

        status_filter = request.args.get("status", "all").strip().lower()
        q = request.args.get("q", "").strip().lower()
        limit = int(request.args.get("limit", 50))
        page = int(request.args.get("page", 1))

        sessions = list(db.interview_sessions.find({}).sort("created_at", -1)) if db is not None else []
        items = []
        completed_count = 0
        in_progress_count = 0
        scheduled_count = 0
        cancelled_count = 0

        for s in sessions:
            st = str(s.get("status", "scheduled")).lower()
            if st in ("completed", "evaluated"):
                completed_count += 1
            elif st in ("in_progress", "live"):
                in_progress_count += 1
            elif st in ("cancelled", "abandoned"):
                cancelled_count += 1
            else:
                scheduled_count += 1

            if status_filter != "all" and st != status_filter:
                continue
            role_t = s.get("job_title") or s.get("role_title") or s.get("target_position") or "Software Engineer"
            c_name = s.get("candidate_name") or s.get("candidate_email") or "Candidate"
            if q and q not in role_t.lower() and q not in c_name.lower():
                continue

            sid = str(s.get("id") or s.get("_id"))
            violations = s.get("proctoring_violations", [])
            v_count = len(violations) if isinstance(violations, list) else 0

            items.append({
                "id": sid,
                "orgId": str(s.get("org_id") or ""),
                "candidateId": str(s.get("candidate_id") or ""),
                "candidateName": c_name,
                "candidateEmail": s.get("candidate_email", ""),
                "recruiterId": str(s.get("recruiter_id") or ""),
                "status": st,
                "sessionType": s.get("session_type", "technical"),
                "mode": s.get("mode", "real"),
                "durationMinutes": s.get("duration_minutes", 45),
                "jobTitle": role_t,
                "companyName": s.get("company_name") or "Progeni Atlas Assessment",
                "organizationName": s.get("company_name") or "Progeni Atlas Assessment",
                "totalScore": s.get("total_score"),
                "recommendation": s.get("final_recommendation"),
                "proctoringFlags": v_count,
                "createdAt": s.get("created_at") or datetime.now(timezone.utc).isoformat(),
                "startedAt": s.get("started_at"),
                "endedAt": s.get("ended_at") or s.get("finished_at")
            })

        start_idx = max(0, (page - 1) * limit)
        return jsonify({
            "success": True,
            "items": items[start_idx:start_idx + limit],
            "total": len(items),
            "page": page,
            "limit": limit,
            "stats": {
                "total": len(sessions),
                "in_progress": in_progress_count,
                "completed": completed_count,
                "scheduled": scheduled_count,
                "cancelled_or_abandoned": cancelled_count
            }
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/interviews/<session_id>/status", methods=["PATCH", "POST"])
@require_super_admin
def super_admin_interview_status(session_id):
    try:
        db = get_mongo_db()
        data = request.get_json() or {}
        new_status = data.get("status", "").strip().lower()
        reason = data.get("reason", f"Administrative update to {new_status}")
        if not new_status:
            return jsonify({"success": False, "error": "Status is required"}), 400

        if db is not None:
            db.interview_sessions.update_one(
                {"$or": [{"id": session_id}, {"_id": session_id}]},
                {"$set": {"status": new_status, "status_reason": reason, "updated_at": datetime.now(timezone.utc).isoformat()}}
            )
            # Record audit log
            chain_append(db.audit_logs, {
                "id": str(uuid.uuid4()),
                "actor_id": str((getattr(g, "user", None) or {}).get("id") or (getattr(g, "user", None) or {}).get("_id") or ""),
                "actor_email": str((getattr(g, "user", None) or {}).get("email") or ""),
                "actor_name": str((getattr(g, "user", None) or {}).get("full_name") or "Super Administrator"),
                "action": f"interview.{new_status}",
                "entity_type": "interview_session",
                "entity_id": session_id,
                "detail": {"status": new_status, "reason": reason},
                "created_at": datetime.now(timezone.utc).isoformat()
            })
        return jsonify({"success": True, "message": f"Session status updated to {new_status}."}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/permissions", methods=["GET"])
@require_super_admin
def super_admin_permissions():
    try:
        matrix = [
            {
                "feature": "Candidate Profile & Resume Upload",
                "candidate": {"verdict": "allow", "text": "Can upload and parse their own resume"},
                "recruiter": {"verdict": "allow", "text": "Can view candidate dossier within assigned org"},
                "super_admin": {"verdict": "allow", "text": "Full administrative override"}
            },
            {
                "feature": "Job Posting & Rubric Calibration",
                "candidate": {"verdict": "deny", "text": "Read-only job discovery"},
                "recruiter": {"verdict": "allow", "text": "Create and publish org rubrics"},
                "super_admin": {"verdict": "allow", "text": "Full platform rubric oversight"}
            },
            {
                "feature": "AI Interview Execution & Sandbox",
                "candidate": {"verdict": "allow", "text": "Can join assigned live interview lobby"},
                "recruiter": {"verdict": "conditional", "text": "Spectate and review scorecards only"},
                "super_admin": {"verdict": "allow", "text": "Monitor and terminate any active session"}
            },
            {
                "feature": "System Health & Provider Configuration",
                "candidate": {"verdict": "deny", "text": "No infrastructure access"},
                "recruiter": {"verdict": "deny", "text": "No infrastructure access"},
                "super_admin": {"verdict": "allow", "text": "Full provider governance & keys"}
            }
        ]

        hierarchy = [
            {"id": "super_admin", "label": "Super Administrator", "scope": "Global Platform & Infrastructure"},
            {"id": "recruiter", "label": "Recruiter / Talent Partner", "scope": "Organization-Scoped Hiring & Evaluation"},
            {"id": "candidate", "label": "Candidate / Student", "scope": "Personal Profile & Assigned Interviews"}
        ]

        modules = [
            {
                "id": "org_governance",
                "title": "Multi-Tenant Organization Governance",
                "summary": "Tenant provisioning, quota isolation and status lifecycle.",
                "capabilities": ["Create tenant", "Adjust billing tier", "Suspend/activate tenant"],
                "guardrails": ["Audit-logged", "Enforces strict database tenancy"]
            },
            {
                "id": "ai_governance",
                "title": "LLM & Provider Fallback Management",
                "summary": "Model selection, token budget and failover routing.",
                "capabilities": ["Enable Gemini/OpenAI", "Set temperature and tokens", "Test latency"],
                "guardrails": ["Secrets are write-only", "Never logs raw API keys"]
            }
        ]

        policy = [
            {"action": "tenant.provision", "policy": "SuperAdmin only", "verdict": "allow"},
            {"action": "interview.cancel", "policy": "Assigned Recruiter or SuperAdmin", "verdict": "conditional"},
            {"action": "telemetry.purge", "policy": "SuperAdmin under compliance policy", "verdict": "allow"}
        ]

        return jsonify({
            "success": True,
            "roleHierarchy": hierarchy,
            "permissionMatrix": matrix,
            "superAdminModules": modules,
            "actionPolicy": policy,
            "principles": [
                "Least privilege access principle across all endpoints",
                "Strict tenant boundaries separating organization candidates",
                "Complete immutability of session audit logs"
            ],
            "enforcement": {
                "candidatePrivacy": True,        # candidate endpoints ownership-scoped
                "tenantIsolation": True,         # org_id/recruiter_id-scoped queries & writes
                "privilegedActionAudit": True,   # admin actions write audit_logs
                "auditLogImmutability": True,    # no delete/update endpoint for audit_logs
                "liveJoinRequiresReason": True,  # support grant requires an explicit reason
                "liveKitTokenAuthorization": True,  # LiveKit tokens only for session owners via signed grants
                "backendApiAuthorization": True, # require_auth + role checks across the admin API
                "passwordVisibility": False      # passwords are never returned by any admin endpoint
            }
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/usage", methods=["GET"])
@require_super_admin
def super_admin_usage():
    try:
        db = get_mongo_db()
        days = int(request.args.get("days", 30))

        sessions = list(db.interview_sessions.find({})) if db is not None else []
        users = list(db.users.find({})) if db is not None else []
        orgs = list(db.organizations.find({})) if db is not None else []

        completed = sum(1 for s in sessions if str(s.get("status", "")).lower() in ("completed", "evaluated"))

        status_counts = {}
        for s in sessions:
            st = str(s.get("status", "scheduled")).title()
            status_counts[st] = status_counts.get(st, 0) + 1

        role_counts = {}
        for u in users:
            r = str(u.get("role", "candidate")).title()
            role_counts[r] = role_counts.get(r, 0) + 1

        top_orgs = []
        for o in orgs[:5]:
            oid = str(o.get("id") or o.get("_id"))
            o_sess = [s for s in sessions if str(s.get("org_id")) == oid]
            top_orgs.append({
                "orgId": oid,
                "name": o.get("name", "Organization"),
                "interviews": len(o_sess),
                "completed": sum(1 for s in o_sess if str(s.get("status", "")).lower() in ("completed", "evaluated"))
            })

        daily = []
        now = datetime.now(timezone.utc)
        for i in range(min(days, 14), -1, -1):
            day_str = (now - timedelta(days=i)).strftime("%Y-%m-%d")
            day_cnt = sum(1 for s in sessions if str(s.get("created_at", "")).startswith(day_str))
            daily.append({"date": day_str, "count": day_cnt})

        # Aptitude (cognitive screening) metering
        aptitude = {"sessions": 0, "completed": 0, "avgAccuracy": None, "avgScore": None, "events": []}
        try:
            apt_sessions = list(db.aptitude_sessions.find({}, {"_id": 0, "status": 1, "scorecard": 1, "templateTitle": 1, "startedAt": 1})) if db is not None else []
            apt_completed = [s for s in apt_sessions if str(s.get("status", "")).lower() == "completed"]
            scores = [float((s.get("scorecard") or {}).get("overallScore") or 0) for s in apt_completed]
            accs = [float((s.get("scorecard") or {}).get("accuracyPercent") or 0) for s in apt_completed]
            aptitude = {
                "sessions": len(apt_sessions),
                "completed": len(apt_completed),
                "avgScore": round(sum(scores) / len(scores), 1) if scores else None,
                "avgAccuracy": round(sum(accs) / len(accs), 1) if accs else None,
                "events": [],
            }
            try:
                evt_counts = list(db.aptitude_events.aggregate([
                    {"$group": {"_id": "$name", "count": {"$sum": 1}}},
                    {"$sort": {"count": -1}},
                ])) if db is not None else []
                aptitude["events"] = [{"name": e.get("_id"), "count": e.get("count", 0)} for e in evt_counts]
            except Exception:
                pass
        except Exception:
            pass

        ai_eval_count = 0
        if db is not None:
            try:
                ai_eval_count = int(db.platform_shadow_usage_events.count_documents({"service_category": "llm", "ok": True}))
            except Exception:
                ai_eval_count = 0
        if ai_eval_count == 0:
            ai_eval_count = sum(1 for s in sessions if s.get("scorecard") or s.get("evaluation_complete"))

        return jsonify({
            "success": True,
            "days": days,
            "totals": {
                "interviews": len(sessions),
                "completed": completed,
                "aiEvaluations": ai_eval_count,
                "users": len(users)
            },
            "aptitude": aptitude,
            "statusBreakdown": [{"status": k, "count": v} for k, v in status_counts.items()],
            "roleBreakdown": [{"role": k, "count": v} for k, v in role_counts.items()],
            "daily": daily,
            "topOrganizations": top_orgs
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/data-governance", methods=["GET"])
@require_super_admin
def super_admin_data_governance():
    try:
        db = get_mongo_db()
        users_count = db.users.count_documents({}) if db is not None else 0
        sessions_count = db.interview_sessions.count_documents({}) if db is not None else 0
        invites_count = db.interview_invitations.count_documents({}) if db is not None else 0
        notifs_count = db.candidate_notifications.count_documents({}) if db is not None else 0

        return jsonify({
            "success": True,
            "objects": [
                {"key": "users", "label": "Registered Accounts & Credentials", "count": users_count},
                {"key": "sessions", "label": "AI Interview Records & Turn History", "count": sessions_count},
                {"key": "invitations", "label": "Candidate Screening Invitations", "count": invites_count},
                {"key": "notifications", "label": "In-App Alerts & Message Logs", "count": notifs_count}
            ],
            "retention": [
                {"key": "sessions", "label": "Full Audio & Code Submissions", "policy": "180 days after completion"},
                {"key": "transcripts", "label": "Verbatim LLM Chat Transcripts", "policy": "365 days rolling retention"},
                {"key": "proctoring", "label": "Biometric & Video Proctoring Flags", "policy": "90 days rolling retention"}
            ],
            "deletionNote": "Candidate right-to-be-forgotten requests trigger PII redaction, local recording purge, and an auditable deletion request; external cloud media requires manual/scheduled operator cleanup."
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/settings", methods=["GET", "POST", "PUT"])
@require_super_admin
def super_admin_settings():
    try:
        db = get_mongo_db()
        six_rows = [
            {
                "key": "maintenance_mode",
                "label": "Maintenance mode",
                "note": "Requires a scheduled, announced window.",
                "category": "general",
                "config": {
                    "enabled": False,
                    "message": "Progeni Atlas is currently undergoing scheduled platform maintenance. Services will resume shortly.",
                    "scheduled_start": "",
                    "scheduled_end": "",
                    "allow_super_admin": True,
                },
            },
            {
                "key": "rate_limits",
                "label": "API rate limiting",
                "note": "Applied per client to protect shared capacity.",
                "category": "platform",
                "config": {
                    "enforced": True,
                    "requests_per_minute": 120,
                    "burst_limit": 200,
                    "exempt_super_admin": True,
                    "strategy": "Token Bucket",
                },
            },
            {
                "key": "allowed_integrations",
                "label": "Allowed integrations",
                "note": "New third-party integrations require review.",
                "category": "integrations",
                "config": {
                    "policy": "allowlist_only",
                    "allowed_providers": [
                        {"id": "slack", "name": "Slack Enterprise Webhooks", "enabled": True},
                        {"id": "google_workspace", "name": "Google Workspace Calendar & SSO", "enabled": True},
                        {"id": "github", "name": "GitHub OAuth & Code Sync", "enabled": True},
                        {"id": "greenhouse", "name": "Greenhouse ATS Connector", "enabled": False},
                        {"id": "lever", "name": "Lever ATS Connector", "enabled": False},
                        {"id": "workday", "name": "Workday HCM Integration", "enabled": False},
                    ],
                },
            },
            {
                "key": "default_interview",
                "label": "Default interview settings",
                "note": "Tenants may narrow, not weaken, these defaults.",
                "category": "interviews",
                "config": {
                    "duration_minutes": 30,
                    "proctoring_warning_threshold": 5,
                    "proctoring_terminate_on_flagged": False,
                    "camera_required": True,
                    "microphone_required": True,
                    "screen_share_required": False,
                    "auto_evaluation": True,
                },
            },
            {
                "key": "languages",
                "label": "Supported languages",
                "note": "Interview language set at the platform level.",
                "category": "interviews",
                "config": {
                    "primary_language": "English (US)",
                    "supported_languages": [
                        "English (US)",
                        "English (UK)",
                        "Spanish (ES)",
                        "French (FR)",
                        "German (DE)",
                        "Hindi (IN)",
                        "Mandarin Chinese",
                        "Japanese",
                    ],
                },
            },
            {
                "key": "notifications",
                "label": "Notification templates",
                "note": "Transactional templates are version-controlled.",
                "category": "comms",
                "config": {
                    "email_notifications": True,
                    "in_app_notifications": True,
                    "slack_alerts": False,
                    "send_interview_invitations": True,
                    "send_candidate_reminders": True,
                    "send_scorecard_ready": True,
                    "sender_name": "Progeni Atlas Notifications",
                },
            },
        ]

        def _badge_tone_for(key: str, cfg: dict) -> tuple:
            if key == "maintenance_mode":
                enabled = bool(cfg.get("enabled"))
                return ("On" if enabled else "Off", "ON" if enabled else "OFF", "rose" if enabled else "neutral")
            if key == "rate_limits":
                if cfg.get("enforced"):
                    rpm = int(cfg.get("requests_per_minute", 120))
                    return (f"{rpm} RPM (Enforced)", "ENFORCED", "cyan")
                return ("Not Enforced", "DISABLED", "neutral")
            if key == "allowed_integrations":
                enabled = sum(1 for p in cfg.get("allowed_providers", []) if p.get("enabled"))
                return (f"{enabled} Active Providers", "MANAGED ALLOW-LIST", "neutral")
            if key == "default_interview":
                mins = int(cfg.get("duration_minutes", 30))
                return (f"{mins} mins default", "PLATFORM DEFAULT", "neutral")
            if key == "languages":
                count = len(cfg.get("supported_languages", []))
                return (f"{count} Languages Supported", "CONFIGURED CENTRALLY", "neutral")
            if key == "notifications":
                email = bool(cfg.get("email_notifications"))
                inapp = bool(cfg.get("in_app_notifications"))
                if email and inapp:
                    value = "Email & In-App"
                elif inapp:
                    value = "In-App only"
                else:
                    value = "Email only"
                return (value, "PLATFORM-WIDE", "neutral")
            return (str(cfg), "CONFIGURED", "neutral")

        defaults = []
        for row in six_rows:
            override = db.platform_settings.find_one({"key": row["key"]}) if db is not None else None
            cfg = override.get("config") if override and isinstance(override.get("config"), dict) else row["config"]
            value, badge, tone = _badge_tone_for(row["key"], cfg)
            defaults.append({
                "key": row["key"],
                "label": row["label"],
                "value": value,
                "badge": badge,
                "tone": tone,
                "note": row["note"],
                "category": row["category"],
                "config": cfg,
            })

        return jsonify({
            "success": True,
            "settings": defaults
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/settings/<setting_key>", methods=["POST", "PATCH"])
@require_super_admin
def super_admin_update_setting(setting_key):
    try:
        db = get_mongo_db()
        data = request.get_json() or {}
        config = data.get("config", {})
        reason = data.get("reason", f"Administrative setting update for {setting_key}")

        val = config.get("value") if isinstance(config, dict) else str(config)
        setting_doc = {
            "key": setting_key,
            "value": val,
            "config": config,
            "reason": reason,
            "updated_at": datetime.now(timezone.utc).isoformat()
        }
        if db is not None:
            db.platform_settings.update_one(
                {"key": setting_key},
                {"$set": setting_doc},
                upsert=True
            )
            chain_append(db.audit_logs, {
                "id": str(uuid.uuid4()),
                "actor_id": str((getattr(g, "user", None) or {}).get("id") or (getattr(g, "user", None) or {}).get("_id") or ""),
                "actor_email": str((getattr(g, "user", None) or {}).get("email") or ""),
                "actor_name": str((getattr(g, "user", None) or {}).get("full_name") or "Super Administrator"),
                "action": f"setting.update.{setting_key}",
                "entity_type": "platform_setting",
                "entity_id": setting_key,
                "detail": {"config": config, "reason": reason},
                "created_at": datetime.now(timezone.utc).isoformat()
            })

        return jsonify({
            "success": True,
            "message": f"Platform setting {setting_key} updated and audited successfully!",
            "setting": {
                "key": setting_key,
                "value": str(val),
                "config": config
            }
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


def _pkg_query(package_id: str):
    q = [{"id": package_id}, {"package_id": package_id}]
    try:
        if ObjectId.is_valid(package_id):
            q.append({"_id": ObjectId(package_id)})
    except Exception:
        pass
    return {"$or": q}


@super_admin_bp.route("/api/super-admin/packages", methods=["GET", "POST"])
@require_super_admin
def super_admin_packages():
    try:
        db = get_mongo_db()
        if request.method == "POST":
            data = request.get_json(silent=True, force=True) or {}
            pkg_id = f"pkg-{uuid.uuid4().hex[:8]}"
            price_val = float(data.get("price") or data.get("monthlyPrice") or 999)
            target_aud = str(data.get("target_audience") or "organization").lower().strip()
            raw_feats = data.get("features")
            features_val = (
                [str(f).strip() for f in raw_feats if str(f).strip()]
                if isinstance(raw_feats, list)
                else []
            )
            new_pkg = {
                "id": pkg_id,
                "package_id": pkg_id,
                "name": (data.get("name") or "Custom Package").strip(),
                "description": (data.get("description") or "").strip(),
                "target_audience": target_aud,
                "billing_period": str(data.get("billing_period") or "monthly").lower().strip(),
                "price": price_val,
                "monthlyPrice": price_val,
                "annualPrice": float(data.get("annualPrice") or (price_val * 10)),
                "price_nanousd": int(price_val * 1_000_000_000),
                "included_interviews": int(data.get("included_interviews") or data.get("interviewsIncluded") or 25),
                "interviewsIncluded": int(data.get("included_interviews") or data.get("interviewsIncluded") or 25),
                "included_recruiter_seats": int(data.get("included_recruiter_seats") or data.get("seatsIncluded") or 3),
                "seatsIncluded": int(data.get("included_recruiter_seats") or data.get("seatsIncluded") or 3),
                "included_candidate_seats": int(data.get("included_candidate_seats") or 50),
                "interview_duration_limit_minutes": int(data.get("interview_duration_limit_minutes") or 30),
                "notes": (data.get("notes") or "").strip(),
                "credits": int(float(data.get("credits") or 0)),
                "popular": bool(data.get("popular", False)),
                "features": features_val,
                "tier": data.get("tier") or ("pro" if target_aud == "individual" else "growth"),
                "version": 1,
                "status": "published",
                "active": True,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "published_at": datetime.now(timezone.utc).isoformat()
            }
            if db is not None:
                db.packages.insert_one(new_pkg)
            new_pkg.pop("_id", None)
            return jsonify({"success": True, "package": new_pkg}), 201

        packages = list(db.packages.find({}).sort("price", 1)) if db is not None else []
        if not packages:
            from core.db import CANONICAL_PACKAGES
            packages = [dict(p) for p in CANONICAL_PACKAGES]
            if db is not None:
                db.packages.insert_many([dict(p) for p in packages])

        clean_pkgs = []
        for p in packages:
            _id_str = str(p.get("_id")) if p.get("_id") else None
            p.pop("_id", None)
            canonical_id = str(p.get("package_id") or p.get("id") or _id_str or f"pkg-{uuid.uuid4().hex[:8]}")
            p["id"] = canonical_id
            p["package_id"] = canonical_id
            clean_pkgs.append(p)

        return jsonify({
            "success": True,
            "items": clean_pkgs,
            "packages": clean_pkgs,
            "total": len(clean_pkgs)
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/packages/<package_id>", methods=["PUT", "PATCH"])
@require_super_admin
def super_admin_package_edit(package_id):
    try:
        if not package_id or package_id == "undefined":
            return jsonify({"success": False, "error": "Invalid package identifier."}), 400
        db = get_mongo_db()
        data = request.get_json(silent=True, force=True) or {}
        if not data:
            return jsonify({"success": False, "error": "No update fields provided."}), 400

        update_fields = {}
        if "name" in data and str(data["name"]).strip():
            update_fields["name"] = str(data["name"]).strip()
        if "description" in data:
            update_fields["description"] = str(data["description"]).strip()
        if "target_audience" in data:
            update_fields["target_audience"] = str(data["target_audience"]).lower().strip()
        if "billing_period" in data:
            update_fields["billing_period"] = str(data["billing_period"]).lower().strip()
        if "price" in data or "monthlyPrice" in data:
            val = float(data.get("price") if data.get("price") is not None else data.get("monthlyPrice", 0))
            update_fields["price"] = val
            update_fields["monthlyPrice"] = val
            update_fields["annualPrice"] = float(data.get("annualPrice") or (val * 10))
            update_fields["price_nanousd"] = int(val * 1_000_000_000)
        if "included_interviews" in data or "interviewsIncluded" in data:
            num = int(data.get("included_interviews") or data.get("interviewsIncluded", 25))
            update_fields["included_interviews"] = num
            update_fields["interviewsIncluded"] = num
        if "included_recruiter_seats" in data or "seatsIncluded" in data:
            num = int(data.get("included_recruiter_seats") or data.get("seatsIncluded", 1))
            update_fields["included_recruiter_seats"] = num
            update_fields["seatsIncluded"] = num
        if "included_candidate_seats" in data:
            update_fields["included_candidate_seats"] = int(data["included_candidate_seats"])
        if "interview_duration_limit_minutes" in data:
            update_fields["interview_duration_limit_minutes"] = int(data["interview_duration_limit_minutes"])
        if "notes" in data:
            update_fields["notes"] = str(data["notes"]).strip()
        if "credits" in data:
            try:
                update_fields["credits"] = int(float(data.get("credits") or 0))
            except (TypeError, ValueError):
                update_fields["credits"] = 0
        if "popular" in data:
            update_fields["popular"] = bool(data.get("popular"))
        if "features" in data and isinstance(data.get("features"), list):
            update_fields["features"] = [str(f).strip() for f in data["features"] if str(f).strip()]
        if "status" in data:
            st = str(data["status"]).lower().strip()
            update_fields["status"] = st
            update_fields["active"] = (st == "published")

        update_fields["updated_at"] = datetime.now(timezone.utc).isoformat()

        if db is not None:
            # Increment version on edit
            existing = db.packages.find_one(_pkg_query(package_id))
            if existing:
                update_fields["version"] = int(existing.get("version", 1)) + 1
            db.packages.update_one(_pkg_query(package_id), {"$set": update_fields})
            updated = db.packages.find_one(_pkg_query(package_id))
            if updated:
                updated.pop("_id", None)
                return jsonify({"success": True, "package": updated, "message": "Package updated successfully."}), 200

        return jsonify({"success": True, "message": "Package updated successfully."}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/packages/<package_id>", methods=["DELETE"])
@require_super_admin
def super_admin_package_delete(package_id):
    try:
        if not package_id or package_id == "undefined":
            return jsonify({"success": False, "error": "Invalid package identifier."}), 400
        db = get_mongo_db()
        if db is not None:
            res = db.packages.delete_one(_pkg_query(package_id))
            if res.deleted_count > 0:
                return jsonify({"success": True, "message": "Package deleted successfully."}), 200
            else:
                return jsonify({"success": False, "error": "Package not found."}), 404
        return jsonify({"success": True, "message": "Package deleted successfully."}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/packages/<package_id>/publish", methods=["POST"])
@require_super_admin
def super_admin_package_publish(package_id):
    try:
        if not package_id or package_id == "undefined":
            return jsonify({"success": False, "error": "Invalid package identifier."}), 400
        db = get_mongo_db()
        if db is not None:
            db.packages.update_one(
                _pkg_query(package_id),
                {"$set": {"active": True, "status": "published", "published_at": datetime.now(timezone.utc).isoformat()}}
            )
        return jsonify({"success": True, "message": "Package published successfully."}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/packages/<package_id>/archive", methods=["POST"])
@require_super_admin
def super_admin_package_archive(package_id):
    try:
        if not package_id or package_id == "undefined":
            return jsonify({"success": False, "error": "Invalid package identifier."}), 400
        db = get_mongo_db()
        if db is not None:
            db.packages.update_one(
                _pkg_query(package_id),
                {"$set": {"active": False, "status": "archived", "archived_at": datetime.now(timezone.utc).isoformat()}}
            )
        return jsonify({"success": True, "message": "Package archived successfully."}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/packages", methods=["GET"])
@super_admin_bp.route("/api/v1/packages", methods=["GET"])
def get_public_packages():
    """Public endpoint to fetch active published packages for pricing cards and landing pages."""
    try:
        db = get_mongo_db()
        packages = []
        if db is not None:
            packages = list(db.packages.find({"$or": [{"active": True}, {"status": "published"}]}).sort("price", 1))
            if not packages:
                packages = list(db.packages.find({}).sort("price", 1))

        if not packages:
            from core.db import CANONICAL_PACKAGES
            packages = [dict(p) for p in CANONICAL_PACKAGES]

        clean = []
        for p in packages:
            p.pop("_id", None)
            clean.append(p)
        # Public, user-agnostic catalog: let browsers cache briefly and let
        # the CDN (Vercel edge / any reverse proxy) serve stale-while-revalidate.
        response = make_response(jsonify({
            "success": True,
            "packages": clean,
            "items": clean,
            "total": len(clean)
        }), 200)
        response.headers["Cache-Control"] = "public, max-age=60, s-maxage=300, stale-while-revalidate=600"
        return response
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


def _mask_api_key(key: str) -> str | None:
    clean = (key or "").strip()
    if not clean:
        return None
    if len(clean) <= 6:
        return "â€¢â€¢â€¢â€¢" + clean[-2:]
    return f"{clean[:4]}...{clean[-4:]}"


def _probe_ai_provider(kind: str, base_url: str, api_key: str, api_version: str | None = None) -> dict:
    clean_key = (api_key or "").strip()
    if not clean_key:
        return {"ok": False, "latencyMs": None, "error": "API key not configured"}

    import httpx

    base = (base_url or "").strip().rstrip("/")
    start = time.perf_counter()
    try:
        if kind == "google":
            ver = (api_version or "v1beta").strip("/")
            target = f"{base or 'https://generativelanguage.googleapis.com'}/{ver}/models?pageSize=1&key={clean_key}"
            resp = httpx.get(target, timeout=5.0)
        elif kind == "anthropic":
            target = f"{base or 'https://api.anthropic.com'}/v1/models"
            resp = httpx.get(target, headers={"x-api-key": clean_key, "anthropic-version": "2023-06-01"}, timeout=5.0)
        else:
            target = f"{base or 'https://api.openai.com/v1'}/models"
            resp = httpx.get(target, headers={"Authorization": f"Bearer {clean_key}"}, timeout=5.0)

        elapsed_ms = max(1, int((time.perf_counter() - start) * 1000))
        if 200 <= resp.status_code < 300:
            return {"ok": True, "latencyMs": elapsed_ms, "error": None}
        return {"ok": False, "latencyMs": elapsed_ms, "error": f"HTTP {resp.status_code}"}
    except Exception as exc:
        elapsed_ms = max(1, int((time.perf_counter() - start) * 1000))
        return {"ok": False, "latencyMs": elapsed_ms, "error": type(exc).__name__}


def _env_fallback_models(now_iso: str) -> list[dict]:
    models = []
    gemini_key = (os.environ.get("GEMINI_API_KEY") or "").strip()
    openai_key = (os.environ.get("OPENAI_API_KEY") or "").strip()
    openrouter_key = (os.environ.get("OPENROUTER_API_KEY") or "").strip()

    if gemini_key:
        models.append({
            "id": "env-gemini",
            "label": "Google Gemini (Env)",
            "kind": "google",
            "baseUrl": "https://generativelanguage.googleapis.com",
            "model": os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"),
            "apiVersion": "v1beta",
            "preset": "gemini",
            "enabled": True,
            "priority": 1,
            "hasKey": True,
            "keyFingerprint": _mask_api_key(gemini_key),
            "keyUpdatedAt": None,
            "lastTest": None,
            "createdAt": now_iso,
            "createdBy": "env",
            "updatedAt": now_iso,
            "updatedBy": "env",
        })
    if openai_key:
        models.append({
            "id": "env-openai",
            "label": "OpenAI (Env)",
            "kind": "openai",
            "baseUrl": "https://api.openai.com/v1",
            "model": os.environ.get("OPENAI_MODEL", "gpt-4o-mini"),
            "apiVersion": None,
            "preset": "openai",
            "enabled": True,
            "priority": len(models) + 1,
            "hasKey": True,
            "keyFingerprint": _mask_api_key(openai_key),
            "keyUpdatedAt": None,
            "lastTest": None,
            "createdAt": now_iso,
            "createdBy": "env",
            "updatedAt": now_iso,
            "updatedBy": "env",
        })
    if openrouter_key:
        models.append({
            "id": "env-openrouter",
            "label": "OpenRouter (Env)",
            "kind": "custom",
            "baseUrl": "https://openrouter.ai/api/v1",
            "model": os.environ.get("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
            "apiVersion": None,
            "preset": "openrouter",
            "enabled": True,
            "priority": len(models) + 1,
            "hasKey": True,
            "keyFingerprint": _mask_api_key(openrouter_key),
            "keyUpdatedAt": None,
            "lastTest": None,
            "createdAt": now_iso,
            "createdBy": "env",
            "updatedAt": now_iso,
            "updatedBy": "env",
        })
    return models


def _public_ai_model(doc: dict) -> dict:
    clean = dict(doc)
    clean.pop("_id", None)
    raw_key = clean.pop("api_key", None) or clean.pop("apiKey", None) or ""
    if raw_key:
        clean["hasKey"] = True
        clean["keyFingerprint"] = clean.get("keyFingerprint") or _mask_api_key(raw_key)
    else:
        clean["hasKey"] = bool(clean.get("hasKey", False))
        if not clean["hasKey"]:
            clean["keyFingerprint"] = None
    return clean


@super_admin_bp.route("/api/super-admin/ai-config", methods=["GET", "POST", "PUT"])
@require_super_admin
def super_admin_ai_config():
    try:
        db = get_mongo_db()
        now_iso = datetime.now(timezone.utc).isoformat()
        stored_docs = (
            list(db.ai_provider_models.find({}).sort("priority", 1))
            if db is not None
            else []
        )
        using_env = len(stored_docs) == 0
        models = (
            _env_fallback_models(now_iso)
            if using_env
            else [_public_ai_model(d) for d in stored_docs]
        )

        enabled_models = [m for m in models if m.get("enabled")]
        active_chain = [
            {
                "id": m["id"],
                "label": m.get("label", m.get("model")),
                "kind": m.get("kind", "google"),
                "model": m.get("model", ""),
                "source": "environment" if using_env else "registry",
                "configured": bool(m.get("hasKey")),
            }
            for m in enabled_models
        ]

        presets = [
            {"id": "gemini", "label": "Google AI Studio", "kind": "google", "base_url": "https://generativelanguage.googleapis.com", "model_hint": "gemini-2.5-flash"},
            {"id": "openai", "label": "OpenAI Platform", "kind": "openai", "base_url": "https://api.openai.com/v1", "model_hint": "gpt-4o-mini"},
            {"id": "openrouter", "label": "OpenRouter", "kind": "custom", "base_url": "https://openrouter.ai/api/v1", "model_hint": "openai/gpt-4o-mini"},
        ]

        return jsonify({
            "success": True,
            "configuration": {
                "maxEnabled": 5,
                "enabledCount": len(enabled_models),
                "registryEmpty": using_env,
                "usingEnvironmentFallback": using_env,
                "encryptionAvailable": True,
            },
            "models": models,
            "activeChain": active_chain,
            "presets": presets,
            "kinds": ["google", "openai", "anthropic", "custom"],
            "recentChanges": [],
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/ai-config/models", methods=["POST"])
@require_super_admin
def super_admin_ai_add_model():
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        data = request.get_json() or {}
        label = str(data.get("label", "")).strip()
        base_url = str(data.get("baseUrl", "")).strip()
        model = str(data.get("model", "")).strip()
        kind = str(data.get("kind", "google")).strip().lower()
        if not label or not base_url or not model:
            return jsonify({"success": False, "error": "label, baseUrl, and model are required"}), 400

        now_iso = datetime.now(timezone.utc).isoformat()
        api_key = str(data.get("apiKey") or "").strip()
        actor = (getattr(g, "user", None) or {}).get("email") or "super_admin"
        next_priority = db.ai_provider_models.count_documents({}) + 1
        entry = {
            "id": f"ai-{uuid.uuid4().hex[:10]}",
            "label": label,
            "kind": kind,
            "baseUrl": base_url,
            "model": model,
            "apiVersion": (data.get("apiVersion") or None),
            "preset": (data.get("preset") or None),
            "enabled": bool(data.get("enabled", True)),
            "priority": next_priority,
            "apiKey": api_key,
            "hasKey": bool(api_key),
            "keyFingerprint": _mask_api_key(api_key),
            "keyUpdatedAt": now_iso if api_key else None,
            "lastTest": None,
            "createdAt": now_iso,
            "createdBy": actor,
            "updatedAt": now_iso,
            "updatedBy": actor,
        }
        db.ai_provider_models.insert_one(entry)
        return jsonify({"success": True, "model": _public_ai_model(entry)}), 201
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/ai-config/models/<model_id>", methods=["PATCH", "DELETE"])
@require_super_admin
def super_admin_ai_modify_model(model_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        existing = db.ai_provider_models.find_one({"id": model_id})
        if not existing:
            return jsonify({"success": False, "error": "Model entry not found"}), 404

        if request.method == "DELETE":
            db.ai_provider_models.delete_one({"id": model_id})
            return jsonify({"success": True}), 200

        data = request.get_json() or {}
        now_iso = datetime.now(timezone.utc).isoformat()
        actor = (getattr(g, "user", None) or {}).get("email") or "super_admin"
        updates = {"updatedAt": now_iso, "updatedBy": actor}
        for field in ("label", "kind", "baseUrl", "model", "apiVersion", "preset", "enabled"):
            if field in data:
                updates[field] = data[field]
        if "apiKey" in data:
            new_key = str(data.get("apiKey") or "").strip()
            updates["apiKey"] = new_key
            updates["hasKey"] = bool(new_key)
            updates["keyFingerprint"] = _mask_api_key(new_key)
            updates["keyUpdatedAt"] = now_iso if new_key else None

        db.ai_provider_models.update_one({"id": model_id}, {"$set": updates})
        updated = db.ai_provider_models.find_one({"id": model_id}) or {}
        return jsonify({"success": True, "model": _public_ai_model(updated)}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/ai-config/models/<model_id>/test", methods=["POST"])
@require_super_admin
def super_admin_ai_test_model(model_id):
    try:
        db = get_mongo_db()
        now_iso = datetime.now(timezone.utc).isoformat()
        stored = db.ai_provider_models.find_one({"id": model_id}) if db is not None else None
        if stored:
            kind = stored.get("kind", "google")
            base_url = stored.get("baseUrl", "")
            model = stored.get("model", "")
            api_key = stored.get("apiKey") or stored.get("api_key") or ""
            api_version = stored.get("apiVersion")
        else:
            env_map = {
                "env-gemini": ("google", "https://generativelanguage.googleapis.com", os.environ.get("GEMINI_MODEL", "gemini-2.5-flash"), os.environ.get("GEMINI_API_KEY", ""), "v1beta"),
                "env-openai": ("openai", "https://api.openai.com/v1", os.environ.get("OPENAI_MODEL", "gpt-4o-mini"), os.environ.get("OPENAI_API_KEY", ""), None),
                "env-openrouter": ("custom", "https://openrouter.ai/api/v1", os.environ.get("OPENROUTER_MODEL", "openai/gpt-4o-mini"), os.environ.get("OPENROUTER_API_KEY", ""), None),
            }
            if model_id not in env_map:
                return jsonify({"success": False, "error": "Model entry not found"}), 404
            kind, base_url, model, api_key, api_version = env_map[model_id]

        probe = _probe_ai_provider(kind, base_url, api_key, api_version)
        result = {"ok": probe["ok"], "at": now_iso, "latencyMs": probe["latencyMs"], "model": model, "error": probe["error"]}
        if stored and db is not None:
            db.ai_provider_models.update_one({"id": model_id}, {"$set": {"lastTest": result}})
        return jsonify({"success": True, "result": result}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/ai-config/reorder", methods=["POST"])
@require_super_admin
def super_admin_ai_reorder():
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        order = (request.get_json() or {}).get("order") or []
        for idx, mid in enumerate(order, start=1):
            db.ai_provider_models.update_one({"id": mid}, {"$set": {"priority": idx}})
        return jsonify({"success": True}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/ai-config/reset", methods=["POST"])
@require_super_admin
def super_admin_ai_reset():
    try:
        db = get_mongo_db()
        if db is not None:
            db.ai_provider_models.delete_many({})
        return jsonify({"success": True}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/ai-config/test", methods=["POST"])
@require_super_admin
def super_admin_ai_test():
    try:
        data = request.get_json() or {}
        kind = str(data.get("kind", "google")).strip().lower()
        model = str(data.get("model", "")).strip()
        base_url = str(data.get("baseUrl", "")).strip()
        api_key = str(data.get("apiKey") or "").strip()
        if not api_key:
            key_env = {"google": "GEMINI_API_KEY", "openai": "OPENAI_API_KEY"}.get(kind, "OPENROUTER_API_KEY")
            api_key = (os.environ.get(key_env) or "").strip()

        probe = _probe_ai_provider(kind, base_url, api_key, data.get("apiVersion"))
        return jsonify({
            "success": True,
            "ok": probe["ok"],
            "latencyMs": probe["latencyMs"],
            "kind": kind,
            "model": model,
            "error": probe["error"],
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/entitlement-policy", methods=["GET", "POST", "PUT", "PATCH"])
@super_admin_bp.route("/api/super-admin/organization-entitlements", methods=["GET"])
@require_super_admin
def super_admin_entitlements():
    try:
        db = get_mongo_db()
        if request.method in ["POST", "PUT", "PATCH"]:
            data = request.get_json(silent=True, force=True) or {}
            update_data = {}
            if "is_free_quotas_enabled" in data:
                update_data["is_free_quotas_enabled"] = bool(data["is_free_quotas_enabled"])
            if "default_free_demo_count" in data:
                update_data["default_free_demo_count"] = max(0, int(data["default_free_demo_count"]))
            if "max_demo_duration_seconds" in data:
                update_data["max_demo_duration_seconds"] = max(60, int(data["max_demo_duration_seconds"]))
            if "promo_bonus_allowance" in data:
                update_data["promo_bonus_allowance"] = max(0, int(data["promo_bonus_allowance"]))
            if "eligible_role" in data:
                update_data["eligible_role"] = data["eligible_role"]
            # One-time signup welcome credits (free plan) â€” admin configurable
            if "signup_free_enabled" in data:
                update_data["signup_free_enabled"] = bool(data["signup_free_enabled"])
            if "signup_free_credits" in data:
                try:
                    update_data["signup_free_credits"] = max(0.0, float(data["signup_free_credits"]))
                except (TypeError, ValueError):
                    return jsonify({"success": False, "error": "signup_free_credits must be a number"}), 400
            if "signup_free_max_grants" in data:
                try:
                    update_data["signup_free_max_grants"] = max(1, int(data["signup_free_max_grants"]))
                except (TypeError, ValueError):
                    return jsonify({"success": False, "error": "signup_free_max_grants must be an integer"}), 400
            if "signup_free_target_role" in data:
                target = str(data["signup_free_target_role"]).strip().lower()
                if target not in ("all", "candidate", "recruiter"):
                    return jsonify({"success": False, "error": "signup_free_target_role must be one of: all, candidate, recruiter"}), 400
                update_data["signup_free_target_role"] = target

            update_data["updated_at"] = datetime.now(timezone.utc).isoformat()

            if db is not None:
                db.platform_settings.update_one(
                    {"key": "entitlement_policy"},
                    {"$set": update_data, "$inc": {"version": 1}},
                    upsert=True
                )
                doc = db.platform_settings.find_one({"key": "entitlement_policy"}) or update_data
            else:
                doc = update_data

            policy_resp = {
                "is_free_quotas_enabled": bool(doc.get("is_free_quotas_enabled", True)),
                "default_free_demo_count": int(doc.get("default_free_demo_count", 2)),
                "max_demo_duration_seconds": int(doc.get("max_demo_duration_seconds", 600)),
                "eligible_role": doc.get("eligible_role"),
                "eligible_interview_types": doc.get("eligible_interview_types", ["practice", "technical"]),
                "reset_policy": doc.get("reset_policy", "monthly"),
                "promo_bonus_allowance": int(doc.get("promo_bonus_allowance", 0)),
                "signup_free_enabled": bool(doc.get("signup_free_enabled", True)),
                "signup_free_credits": float(doc.get("signup_free_credits", 10.0) or 10.0),
                "signup_free_max_grants": int(doc.get("signup_free_max_grants", 1) or 1),
                "signup_free_target_role": str(doc.get("signup_free_target_role", "all") or "all").lower(),
                "version": int(doc.get("version", 1))
            }
            return jsonify({
                "success": True,
                "message": "Platform quota policy updated successfully.",
                "policy": policy_resp
            }), 200

        # GET request
        doc = db.platform_settings.find_one({"key": "entitlement_policy"}) if db is not None else None
        if not doc:
            doc = {
                "key": "entitlement_policy",
                "is_free_quotas_enabled": True,
                "default_free_demo_count": 2,
                "max_demo_duration_seconds": 600,
                "eligible_role": None,
                "eligible_interview_types": ["practice", "technical"],
                "reset_policy": "monthly",
                "promo_bonus_allowance": 0,
                "signup_free_enabled": True,
                "signup_free_credits": 10.0,
                "signup_free_max_grants": 1,
                "signup_free_target_role": "all",
                "version": 1,
                "created_at": datetime.now(timezone.utc).isoformat()
            }
            if db is not None:
                db.platform_settings.insert_one(doc)

        # Self-heal: legacy docs predate the signup-free fields â€” backfill defaults on read
        if doc and doc.get("signup_free_credits") is None:
            try:
                db.platform_settings.update_one(
                    {"key": "entitlement_policy"},
                    {"$set": {
                        "signup_free_enabled": True,
                        "signup_free_credits": 10.0,
                        "signup_free_max_grants": 1,
                        "signup_free_target_role": "all",
                    }},
                    upsert=True,
                )
                doc = db.platform_settings.find_one({"key": "entitlement_policy"}) or doc
            except Exception:
                pass

        policy_resp = {
            "is_free_quotas_enabled": bool(doc.get("is_free_quotas_enabled", True)),
            "default_free_demo_count": int(doc.get("default_free_demo_count", 2)),
            "max_demo_duration_seconds": int(doc.get("max_demo_duration_seconds", 600)),
            "eligible_role": doc.get("eligible_role"),
            "eligible_interview_types": doc.get("eligible_interview_types", ["practice", "technical"]),
            "reset_policy": doc.get("reset_policy", "monthly"),
            "promo_bonus_allowance": int(doc.get("promo_bonus_allowance", 0)),
            "signup_free_enabled": bool(doc.get("signup_free_enabled") if doc.get("signup_free_enabled") is not None else True),
            "signup_free_credits": float(doc.get("signup_free_credits") if doc.get("signup_free_credits") is not None else 10.0),
            "signup_free_max_grants": int(doc.get("signup_free_max_grants") if doc.get("signup_free_max_grants") is not None else 1),
            "signup_free_target_role": str(doc.get("signup_free_target_role") or "all").lower(),
            "version": int(doc.get("version", 1))
        }

        org_docs = list(db.organizations.find({})) if db is not None else []
        org_entitlements = []
        for o in org_docs:
            o_id = str(o.get("id") or o.get("_id"))
            override = (db.organization_quota_overrides.find_one({"org_id": o_id}) if db is not None else None) or {}
            org_entitlements.append({
                "org_id": o_id,
                "org_name": o.get("name", "Org"),
                "is_free_quotas_enabled": bool(override.get("is_free_quotas_enabled", True)),
                "free_demo_count_override": override.get("free_demo_count_override"),
                "max_demo_duration_seconds_override": override.get("max_demo_duration_seconds_override"),
                "eligible_role_override": override.get("eligible_role_override"),
                "eligible_interview_types_override": override.get("eligible_interview_types_override"),
                "promo_bonus_allowance": int(override.get("promo_bonus_allowance", 0))
            })

        return jsonify({
            "success": True,
            "policy": policy_resp,
            "orgs": org_entitlements
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


# ------------------------------------------------------------------------------
# SUPER ADMIN ENTERPRISE BILLING & LEDGER ENDPOINTS
# ------------------------------------------------------------------------------

@super_admin_bp.route("/api/super-admin/billing/overview", methods=["GET"])
@require_super_admin
def super_admin_billing_overview():
    try:
        db = get_mongo_db()
        accounts = list(db.billing_accounts.find({})) if db is not None else []
        total_paid = sum(float(a.get("paidCreditsUsd", 0) or 0) for a in accounts)
        total_promo = sum(float(a.get("promotionalCreditsUsd", 0) or 0) for a in accounts)
        total_consumed = sum(float(a.get("consumedCreditsUsd", 0) or 0) for a in accounts)
        available_bal = sum(float(a.get("availableBalanceUsd", 0) or 0) for a in accounts)
        outstanding_due = sum(float(a.get("outstandingDueUsd", 0) or 0) for a in accounts)

        shadow_events = list(db.platform_shadow_usage_events.find({})) if db is not None else []
        measured_provider_cost = sum(
            float(ev.get("cost_usd") or 0)
            for ev in shadow_events
            if ev.get("cost_usd") is not None
        )
        gross_margin_usd = total_consumed - measured_provider_cost if shadow_events else 0.0
        gross_margin_pct = (
            round((gross_margin_usd / total_consumed) * 100.0, 1)
            if total_consumed > 0 and shadow_events
            else None
        )

        overview = {
            "totalPaidRevenueUsd": round(total_paid, 2),
            "totalPromotionalCreditsUsd": round(total_promo, 2),
            "totalCustomerConsumptionUsd": round(total_consumed, 2),
            "totalProviderCostUsd": round(measured_provider_cost, 2),
            "totalProviderCostStatus": "reconciled" if shadow_events else "no_usage",
            "grossMarginUsd": round(gross_margin_usd, 2) if shadow_events else None,
            "grossMarginPercent": gross_margin_pct,
            "totalAvailableBalanceUsd": round(available_bal, 2),
            "totalOutstandingDueUsd": round(outstanding_due, 2),
            "activeAccountsCount": len(accounts),
            "lowBalanceAccountsCount": sum(1 for a in accounts if a.get("isLowBalance", False)),
        }

        services = {}
        for ev in shadow_events:
            cat = str(ev.get("service_category") or "other")
            bucket = services.setdefault(cat, {
                "serviceType": cat,
                "count": 0,
                "customerChargeNanoUsd": 0,
                "customerChargeUsd": 0.0,
                "providerCostNanoUsd": 0,
                "providerCostUsd": 0.0,
                "providerCostStatus": "reconciled",
                "marginNanoUsd": None,
                "marginUsd": None,
            })
            bucket["count"] += 1
            if ev.get("cost_usd") is not None:
                c_usd = float(ev.get("cost_usd") or 0)
                bucket["providerCostUsd"] = round(bucket["providerCostUsd"] + c_usd, 4)
                bucket["providerCostNanoUsd"] += int(c_usd * 1_000_000_000)

        policy_doc = db.platform_settings.find_one({"key": "entitlement_policy"}) if db is not None else None
        demo_allowance = int((policy_doc or {}).get("default_free_demo_count", 2))
        demo_max_mins = max(1, round(int((policy_doc or {}).get("max_demo_duration_seconds", 600)) / 60))

        demo_sessions = (
            list(db.interview_sessions.find({"$or": [{"isDemo": True}, {"is_demo": True}]}))
            if db is not None
            else []
        )
        demos_completed = sum(1 for s in demo_sessions if str(s.get("status", "")).lower() in ("completed", "evaluated"))
        demos_abandoned = sum(1 for s in demo_sessions if str(s.get("status", "")).lower() in ("abandoned", "cancelled", "terminated"))
        demo_durations = [float(s.get("duration_seconds") or s.get("durationSeconds") or 0) for s in demo_sessions if (s.get("duration_seconds") or s.get("durationSeconds"))]
        avg_demo_sec = round(sum(demo_durations) / len(demo_durations)) if demo_durations else 0
        paid_accounts = sum(1 for a in accounts if float(a.get("paidCreditsUsd", 0) or 0) > 0)
        trial_accounts = len(accounts)

        demo_analytics = {
            "totalRegisteredTrials": trial_accounts,
            "totalDemosStarted": len(demo_sessions),
            "totalDemosCompleted": demos_completed,
            "abandonedDemos": demos_abandoned,
            "conversionCount": paid_accounts,
            "conversionRatePercent": round((paid_accounts / trial_accounts) * 100.0, 1) if trial_accounts > 0 else 0.0,
            "totalTrialCostNanoUsd": 0,
            "totalTrialCostUsd": 0.0,
            "avgDemoDurationSeconds": avg_demo_sec,
            "avgDemoDurationMinutes": round(avg_demo_sec / 60.0, 1) if avg_demo_sec else 0.0,
            "demoAllowancePerAccount": demo_allowance,
            "demoMaxDurationMinutes": demo_max_mins,
        }

        cutoff_iso = (datetime.now(timezone.utc) - timedelta(days=14)).isoformat()
        ledger_docs = (
            list(db.billing_ledger.find({"createdAt": {"$gte": cutoff_iso}}).sort("createdAt", 1))
            if db is not None
            else []
        )
        daily_map = {}
        for tx in ledger_docs:
            day = str(tx.get("createdAt") or "")[:10]
            if not day:
                continue
            row = daily_map.setdefault(day, {"date": day, "rechargesUsd": 0.0, "debitsUsd": 0.0, "txCount": 0})
            amt = float(tx.get("amountUsd") or 0.0)
            etype = str(tx.get("entryType") or "")
            if etype in ("recharge", "promo_grant", "opening_balance") or amt > 0:
                row["rechargesUsd"] = round(row["rechargesUsd"] + abs(amt), 2)
            else:
                row["debitsUsd"] = round(row["debitsUsd"] + abs(amt), 2)
            row["txCount"] += 1
        trend = [daily_map[d] for d in sorted(daily_map.keys())]

        return jsonify({
            "success": True,
            "overview": overview,
            "services": services,
            "demoAnalytics": demo_analytics,
            "trend": trend,
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


def _normalize_billing_account(acc: dict) -> dict:
    if not acc:
        return {}

    avail_usd = float(
        acc.get("availableBalanceUsd")
        if acc.get("availableBalanceUsd") is not None
        else (float(acc.get("available_balance_nanousd", 0)) / 1_000_000_000.0)
    )
    paid_usd = float(
        acc.get("paidCreditsUsd")
        if acc.get("paidCreditsUsd") is not None
        else (float(acc.get("paid_credits_nanousd", 0)) / 1_000_000_000.0)
    )
    promo_usd = float(
        acc.get("promotionalCreditsUsd")
        if acc.get("promotionalCreditsUsd") is not None
        else (float(acc.get("promotional_credits_nanousd", 0)) / 1_000_000_000.0)
    )
    consumed_usd = float(
        acc.get("consumedCreditsUsd")
        if acc.get("consumedCreditsUsd") is not None
        else (float(acc.get("consumed_credits_nanousd", 0)) / 1_000_000_000.0)
    )

    org_id = acc.get("orgId") or acc.get("org_id")
    user_id = acc.get("userId") or acc.get("user_id")
    account_name = acc.get("accountName") or acc.get("account_name") or "Operating Account"
    account_type = acc.get("accountType") or acc.get("account_type") or ("user" if user_id else "enterprise")
    currency = acc.get("currency") or "INR"
    status = acc.get("status") or "active"
    tier = acc.get("tier") or ("candidate" if user_id else "starter")

    res = dict(acc)
    res.pop("_id", None)
    res.update({
        "id": str(acc.get("id") or acc.get("_id")),
        "orgId": str(org_id) if org_id else None,
        "org_id": str(org_id) if org_id else None,
        "userId": str(user_id) if user_id else None,
        "user_id": str(user_id) if user_id else None,
        "accountName": account_name,
        "account_name": account_name,
        "accountType": account_type,
        "account_type": account_type,
        "currency": currency,
        "availableBalanceUsd": round(avail_usd, 2),
        "availableBalanceFormatted": acc.get("availableBalanceFormatted") or f"â‚¹{avail_usd:,.2f}",
        "paidCreditsUsd": round(paid_usd, 2),
        "promotionalCreditsUsd": round(promo_usd, 2),
        "consumedCreditsUsd": round(consumed_usd, 2),
        "status": status,
        "tier": tier,
    })
    return res


def _get_or_create_user_billing_account(db, user_id: str) -> dict:
    if db is None or not user_id:
        return None

    clean_uid = str(user_id).strip()
    # 1. Check existing billing account
    acc = db.billing_accounts.find_one({"$or": [{"userId": clean_uid}, {"user_id": clean_uid}, {"id": f"acc-usr-{clean_uid[:12]}"}]})

    # 2. Check user record
    user = db.users.find_one({"$or": [{"_id": clean_uid}, {"id": clean_uid}]})
    if not user:
        try:
            user = db.users.find_one({"_id": ObjectId(clean_uid)})
        except Exception:
            pass

    user_name = (user.get("full_name") or user.get("name") or user.get("email") or "User") if user else "User"
    role_name = (user.get("role") or "candidate").lower() if user else "candidate"
    org_id = user.get("org_id") or user.get("orgId") if user else None
    now_iso = datetime.now(timezone.utc).isoformat()

    # 3. Check or create wallet (wallets start at 0 â€” free credits come ONLY from
    #    the admin-configured one-time signup welcome grant)
    wallet = db.wallets.find_one({"$or": [{"userId": clean_uid}, {"userId": user_id}]})
    if not wallet:
        init_credits = 0.0
        wallet = {
            "id": f"wallet-{clean_uid[:8]}",
            "accountName": f"{user_name}'s Primary Wallet",
            "accountType": role_name.upper(),
            "orgId": org_id,
            "userId": clean_uid,
            "currency": "INR",
            "ratePerMinuteCredits": 0.5,
            "baseFeeCredits": 0.0,
            "availableCredits": init_credits,
            "paidCredits": 0.0,
            "promotionalCredits": init_credits,
            "consumedCredits": 0.0,
            "reservedCredits": 0.0,
            "lowBalanceThresholdCredits": 5.0,
            "isLowBalance": init_credits <= 0,
            "chargingEnabled": True,
            "demoQuota": {
                "totalAllowed": 2 if role_name == "candidate" else 0,
                "completed": 0,
                "remaining": 2 if role_name == "candidate" else 0,
                "maxDurationSeconds": 600
            },
            "created_at": now_iso,
            "updated_at": now_iso
        }
        db.wallets.insert_one(wallet)

    current_bal = float(wallet.get("availableCredits", 0.0))
    paid_cr = float(wallet.get("paidCredits", 0.0))
    promo_cr = float(wallet.get("promotionalCredits", 0.0))
    consumed_cr = float(wallet.get("consumedCredits", 0.0))

    if not acc:
        acc_id = f"acc-usr-{clean_uid[:12]}"
        acc = {
            "id": acc_id,
            "orgId": str(org_id) if org_id else None,
            "org_id": str(org_id) if org_id else None,
            "userId": clean_uid,
            "user_id": clean_uid,
            "accountName": f"{user_name} ({role_name.capitalize()})",
            "account_name": f"{user_name} ({role_name.capitalize()})",
            "accountType": "user",
            "account_type": "user",
            "currency": "INR",
            "openingBalanceNanoUsd": 0,
            "paidCreditsNanoUsd": int(paid_cr * 1_000_000_000),
            "paidCreditsUsd": paid_cr,
            "promotionalCreditsNanoUsd": int(promo_cr * 1_000_000_000),
            "promotionalCreditsUsd": promo_cr,
            "consumedCreditsNanoUsd": int(consumed_cr * 1_000_000_000),
            "consumedCreditsUsd": consumed_cr,
            "providerCostNanoUsd": 0,
            "providerCostUsd": 0.0,
            "grossMarginNanoUsd": 0,
            "grossMarginUsd": 0.0,
            "reservedCreditsNanoUsd": 0,
            "refundedCreditsNanoUsd": 0,
            "adjustmentsNanoUsd": 0,
            "availableBalanceNanoUsd": int(current_bal * 1_000_000_000),
            "availableBalanceUsd": current_bal,
            "availableBalanceFormatted": f"â‚¹{current_bal:,.2f}",
            "outstandingDueNanoUsd": 0,
            "outstandingDueUsd": 0.0,
            "creditLimitNanoUsd": 0,
            "lowBalanceThresholdNanoUsd": 5_000_000_000,
            "isLowBalance": current_bal <= 0,
            "autoRecharge": {"enabled": False},
            "status": "active",
            "tier": role_name,
            "billingEmail": user.get("email") if user else None,
            "createdAt": now_iso,
            "updatedAt": now_iso,
            "created_at": now_iso,
            "updated_at": now_iso
        }
        db.billing_accounts.insert_one(acc)
    else:
        # Keep balance and user linking in sync with wallet
        update_set = {
            "userId": clean_uid,
            "user_id": clean_uid,
            "availableBalanceUsd": current_bal,
            "availableBalanceFormatted": f"â‚¹{current_bal:,.2f}",
            "paidCreditsUsd": paid_cr,
            "promotionalCreditsUsd": promo_cr,
            "consumedCreditsUsd": consumed_cr,
            "tier": role_name,
            "updatedAt": now_iso,
            "updated_at": now_iso
        }
        if not acc.get("accountName"):
            update_set["accountName"] = f"{user_name} ({role_name.capitalize()})"
        db.billing_accounts.update_one({"_id": acc["_id"]}, {"$set": update_set})
        acc.update(update_set)

    return _normalize_billing_account(acc)


@super_admin_bp.route("/api/super-admin/billing/accounts", methods=["GET"])
@require_super_admin
def super_admin_billing_accounts():
    try:
        db = get_mongo_db()
        user_id = request.args.get("user_id") or request.args.get("userId")

        if user_id:
            user_acc = _get_or_create_user_billing_account(db, user_id)
            if user_acc:
                return jsonify({
                    "success": True,
                    "accounts": [user_acc],
                    "account": user_acc
                }), 200

        accounts = list(db.billing_accounts.find({})) if db is not None else []
        clean_accounts = [_normalize_billing_account(a) for a in accounts]

        return jsonify({
            "success": True,
            "accounts": clean_accounts
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/accounts/user/<user_id>", methods=["GET"])
@require_super_admin
def super_admin_billing_user_account(user_id):
    try:
        db = get_mongo_db()
        acc = _get_or_create_user_billing_account(db, user_id)
        if not acc:
            return jsonify({"success": False, "error": f"User {user_id} not found"}), 404
        return jsonify({"success": True, "account": acc, "accounts": [acc]}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/accounts/<account_id>/recharge", methods=["POST"])
@require_super_admin
def super_admin_billing_recharge(account_id):
    try:
        db = get_mongo_db()
        data = request.get_json() or {}
        amount = float(data.get("amount", 0))
        ref = data.get("paymentReference", f"TX-{uuid.uuid4().hex[:6].upper()}")
        notes = data.get("notes", "Super Admin manual recharge")

        if amount <= 0:
            return jsonify({"success": False, "error": "Recharge amount must be positive"}), 400

        acc = None
        if db is not None:
            acc = db.billing_accounts.find_one({"$or": [{"id": account_id}, {"_id": account_id}]})
            if not acc and account_id.startswith("acc-usr-"):
                cand_uid = account_id.replace("acc-usr-", "")
                acc = _get_or_create_user_billing_account(db, cand_uid)
            elif not acc:
                u_check = db.users.find_one({"$or": [{"_id": account_id}, {"id": account_id}]})
                if u_check:
                    acc = _get_or_create_user_billing_account(db, account_id)

        user_id = str(acc.get("userId") or acc.get("user_id") or "") if acc else ""
        org_id = str(acc.get("orgId") or acc.get("org_id") or "") if acc else ""
        now_iso = datetime.now(timezone.utc).isoformat()

        curr_bal = float(acc.get("availableBalanceUsd") if acc and acc.get("availableBalanceUsd") is not None else (float(acc.get("available_balance_nanousd", 0)) / 1_000_000_000.0) if acc else 0.0)
        new_bal = max(0.0, curr_bal + amount)
        amount_nano = int(amount * 1_000_000_000)
        new_bal_nano = int(new_bal * 1_000_000_000)

        tx = {
            "id": f"tx-{uuid.uuid4().hex[:8]}",
            "txRef": ref,
            "accountId": account_id,
            "orgId": org_id or None,
            "userId": user_id or None,
            "sessionId": None,
            "entryType": "recharge_paid",
            "amountNanoUsd": amount_nano,
            "amountUsd": amount,
            "amountFormatted": f"â‚¹{amount:,.2f}",
            "balanceAfterNanoUsd": new_bal_nano,
            "balanceAfterUsd": new_bal,
            "providerCostNanoUsd": None,
            "providerCostUsd": None,
            "currency": "INR",
            "serviceType": None,
            "reference": ref,
            "reason": notes,
            "createdBy": "super_admin",
            "status": "settled",
            "createdAt": now_iso
        }

        if db is not None:
            db.billing_accounts.update_one(
                {"$or": [{"id": account_id}, {"_id": account_id}]},
                {
                    "$inc": {
                        "paidCreditsUsd": amount,
                        "paid_credits_nanousd": amount_nano,
                        "paidCreditsNanoUsd": amount_nano,
                        "availableBalanceUsd": amount,
                        "available_balance_nanousd": amount_nano,
                        "availableBalanceNanoUsd": amount_nano,
                    },
                    "$set": {
                        "updatedAt": now_iso,
                        "updated_at": now_iso,
                        "availableBalanceFormatted": f"â‚¹{new_bal:,.2f}",
                        "isLowBalance": False
                    }
                },
                upsert=True
            )
            if user_id:
                db.wallets.update_one(
                    {"userId": user_id},
                    {
                        "$inc": {
                            "availableCredits": amount,
                            "paidCredits": amount
                        },
                        "$set": {
                            "updated_at": now_iso,
                            "isLowBalance": False
                        }
                    },
                    upsert=True
                )
                db.wallet_transactions.insert_one({
                    "id": f"tx-admin-rech-{uuid.uuid4().hex[:8]}",
                    "userId": user_id,
                    "txRef": ref,
                    "entryType": "recharge_paid",
                    "category": "IN",
                    "title": "Paid Recharge Recorded by Super Admin",
                    "amountCredits": amount,
                    "amountInr": amount,
                    "paymentId": ref,
                    "reason": notes,
                    "status": "COMPLETED",
                    "createdAt": now_iso
                })
            db.billing_ledger.insert_one(tx)

        tx.pop("_id", None)
        return jsonify({
            "success": True,
            "message": f"Successfully recharged â‚¹{amount:,.2f} to account {account_id}.",
            "transaction": tx
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/accounts/<account_id>/grant", methods=["POST"])
@require_super_admin
def super_admin_billing_grant(account_id):
    try:
        db = get_mongo_db()
        data = request.get_json() or {}
        amount = float(data.get("amount", 0))
        notes = data.get("notes", "Super Admin promotional grant")

        if amount <= 0:
            return jsonify({"success": False, "error": "Grant amount must be positive"}), 400

        acc = None
        if db is not None:
            acc = db.billing_accounts.find_one({"$or": [{"id": account_id}, {"_id": account_id}]})
            if not acc and account_id.startswith("acc-usr-"):
                cand_uid = account_id.replace("acc-usr-", "")
                acc = _get_or_create_user_billing_account(db, cand_uid)
            elif not acc:
                u_check = db.users.find_one({"$or": [{"_id": account_id}, {"id": account_id}]})
                if u_check:
                    acc = _get_or_create_user_billing_account(db, account_id)

        user_id = str(acc.get("userId") or acc.get("user_id") or "") if acc else ""
        org_id = str(acc.get("orgId") or acc.get("org_id") or "") if acc else ""
        now_iso = datetime.now(timezone.utc).isoformat()

        curr_bal = float(acc.get("availableBalanceUsd") if acc and acc.get("availableBalanceUsd") is not None else (float(acc.get("available_balance_nanousd", 0)) / 1_000_000_000.0) if acc else 0.0)
        new_bal = max(0.0, curr_bal + amount)
        amount_nano = int(amount * 1_000_000_000)
        new_bal_nano = int(new_bal * 1_000_000_000)

        tx = {
            "id": f"grant-{uuid.uuid4().hex[:8]}",
            "txRef": f"GRANT-{uuid.uuid4().hex[:6].upper()}",
            "accountId": account_id,
            "orgId": org_id or None,
            "userId": user_id or None,
            "sessionId": None,
            "entryType": "credit_grant",
            "amountNanoUsd": amount_nano,
            "amountUsd": amount,
            "amountFormatted": f"â‚¹{amount:,.2f}",
            "balanceAfterNanoUsd": new_bal_nano,
            "balanceAfterUsd": new_bal,
            "providerCostNanoUsd": None,
            "providerCostUsd": None,
            "currency": "INR",
            "serviceType": None,
            "reference": "PROMO_GRANT",
            "reason": notes,
            "createdBy": "super_admin",
            "status": "settled",
            "createdAt": now_iso
        }

        if db is not None:
            db.billing_accounts.update_one(
                {"$or": [{"id": account_id}, {"_id": account_id}]},
                {
                    "$inc": {
                        "promotionalCreditsUsd": amount,
                        "promotional_credits_nanousd": amount_nano,
                        "promotionalCreditsNanoUsd": amount_nano,
                        "availableBalanceUsd": amount,
                        "available_balance_nanousd": amount_nano,
                        "availableBalanceNanoUsd": amount_nano,
                    },
                    "$set": {
                        "updatedAt": now_iso,
                        "updated_at": now_iso,
                        "availableBalanceFormatted": f"â‚¹{new_bal:,.2f}",
                        "isLowBalance": False
                    }
                },
                upsert=True
            )
            if user_id:
                db.wallets.update_one(
                    {"userId": user_id},
                    {
                        "$inc": {
                            "availableCredits": amount,
                            "promotionalCredits": amount
                        },
                        "$set": {
                            "updated_at": now_iso,
                            "isLowBalance": False
                        }
                    },
                    upsert=True
                )
                db.wallet_transactions.insert_one({
                    "id": f"tx-admin-grant-{uuid.uuid4().hex[:8]}",
                    "userId": user_id,
                    "txRef": f"GRANT-{uuid.uuid4().hex[:6].upper()}",
                    "entryType": "credit_grant",
                    "category": "IN",
                    "title": "Promotional Credits Granted by Super Admin",
                    "amountCredits": amount,
                    "amountInr": amount,
                    "paymentId": "PROMO_GRANT",
                    "reason": notes,
                    "status": "COMPLETED",
                    "createdAt": now_iso
                })
            db.billing_ledger.insert_one(tx)

        tx.pop("_id", None)
        return jsonify({
            "success": True,
            "message": f"Successfully granted â‚¹{amount:,.2f} in promotional credits.",
            "transaction": tx
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/ledger", methods=["GET"])
@require_super_admin
def super_admin_billing_ledger():
    try:
        db = get_mongo_db()
        entry_type = request.args.get("entry_type", "all").strip().lower()
        account_id = request.args.get("account_id", "all").strip()
        service_type = request.args.get("service_type", "all").strip().lower()
        limit = int(request.args.get("limit", 100))

        query = {}
        if entry_type != "all":
            query["entryType"] = entry_type
        if account_id != "all":
            query["accountId"] = account_id
        if service_type != "all":
            query["serviceType"] = service_type

        entries = list(db.billing_ledger.find(query).sort("createdAt", -1).limit(limit)) if db is not None else []
        clean_entries = []
        for e in entries:
            e.pop("_id", None)
            clean_entries.append(e)

        return jsonify({
            "success": True,
            "entries": clean_entries,
            "transactions": clean_entries,
            "total": len(clean_entries)
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/invoices", methods=["GET", "POST"])
@require_super_admin
def super_admin_billing_invoices():
    try:
        db = get_mongo_db()
        if request.method == "POST":
            if db is None:
                return jsonify({"success": False, "error": "Database unavailable"}), 503
            data = request.get_json() or {}
            org_id = str(data.get("orgId") or "").strip()
            total = float(data.get("total") or 0)
            if not org_id or total <= 0:
                return jsonify({"success": False, "error": "orgId and positive total are required"}), 400
            now = datetime.now(timezone.utc)
            due_days = max(1, int(data.get("dueDays") or 30))
            inv_id = f"inv-{uuid.uuid4().hex[:10]}"
            doc = {
                "id": inv_id,
                "invoiceNumber": f"INV-{now.strftime('%Y-%m')}-{uuid.uuid4().hex[:5].upper()}",
                "accountId": f"acc-{org_id}",
                "orgId": org_id,
                "totalUsd": round(total, 2),
                "amountDueUsd": round(total, 2),
                "amountPaidUsd": 0.0,
                "status": "issued",
                "dueDate": (now + timedelta(days=due_days)).isoformat(),
                "createdAt": now.isoformat(),
                "lineItems": [{
                    "description": str(data.get("description") or "Enterprise AI Screening Platform Invoice"),
                    "quantity": 1,
                    "unitPriceUsd": round(total, 2),
                    "totalUsd": round(total, 2),
                    "serviceType": "subscription",
                }],
            }
            db.billing_invoices.insert_one(doc)
            doc.pop("_id", None)
            return jsonify({"success": True, "message": "Invoice created successfully.", "invoice": doc}), 201

        docs = list(db.billing_invoices.find({}).sort("createdAt", -1)) if db is not None else []
        for d in docs:
            d.pop("_id", None)
        return jsonify({"success": True, "invoices": docs}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/invoices/<invoice_id>/pay", methods=["POST"])
@require_super_admin
def super_admin_billing_pay_invoice(invoice_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        inv = db.billing_invoices.find_one({"id": invoice_id})
        if not inv:
            return jsonify({"success": False, "error": "Invoice not found"}), 404
        data = request.get_json() or {}
        now_iso = datetime.now(timezone.utc).isoformat()
        total = float(inv.get("totalUsd") or 0)
        db.billing_invoices.update_one(
            {"id": invoice_id},
            {"$set": {
                "status": "paid",
                "amountDueUsd": 0.0,
                "amountPaidUsd": total,
                "paymentReference": str(data.get("paymentReference") or "").strip(),
                "paidAt": now_iso,
            }},
        )
        return jsonify({"success": True, "message": "Invoice marked as paid."}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/rate-cards", methods=["GET"])
@require_super_admin
def super_admin_billing_rate_cards():
    try:
        db = get_mongo_db()
        docs = list(db.billing_rate_cards.find({})) if db is not None else []
        for d in docs:
            d.pop("_id", None)
        return jsonify({"success": True, "rateCards": docs}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/rate-cards/<card_id>", methods=["PATCH"])
@require_super_admin
def super_admin_billing_update_rate_card(card_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        existing = db.billing_rate_cards.find_one({"id": card_id})
        if not existing:
            return jsonify({"success": False, "error": "Rate card not found"}), 404
        rates = (request.get_json() or {}).get("rates")
        if not isinstance(rates, dict):
            return jsonify({"success": False, "error": "rates object is required"}), 400
        db.billing_rate_cards.update_one(
            {"id": card_id},
            {"$set": {"rates": rates, "updatedAt": datetime.now(timezone.utc).isoformat()}, "$inc": {"version": 1}},
        )
        return jsonify({"success": True, "message": "Rate card updated."}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/billing/pricing-policy", methods=["GET", "PATCH"])
@require_super_admin
def super_admin_billing_pricing_policy():
    try:
        from core.wallet import CANONICAL_WALLET_RATE

        db = get_mongo_db()
        default_policy = {
            "rate_per_minute_credits": float(CANONICAL_WALLET_RATE["creditsPerMinute"]),
            "alternative_rate_credits": float(CANONICAL_WALLET_RATE["creditsPerMinute"]),
            "base_fee_credits": 0.0,
            "alternative_base_fee_credits": 0.0,
            "charging_enabled": True,
            "billing_mode": "per_minute_metered",
            "reserve_minutes": 15,
            "minimum_billable_seconds": 60,
            "rounding_policy": "ceil_to_minute",
            "usd_to_inr_rate": 83.0,
            "version": 1,
            "updated_at": None,
            "updated_by": "system",
        }
        if request.method == "PATCH":
            if db is None:
                return jsonify({"success": False, "error": "Database unavailable"}), 503
            updates = request.get_json() or {}
            updates["updated_at"] = datetime.now(timezone.utc).isoformat()
            updates["updated_by"] = (getattr(g, "user", None) or {}).get("email") or "super_admin"
            db.platform_settings.update_one(
                {"key": "billing_pricing_policy"},
                {"$set": updates, "$inc": {"version": 1}},
                upsert=True,
            )

        stored = db.platform_settings.find_one({"key": "billing_pricing_policy"}) if db is not None else None
        if stored:
            stored.pop("_id", None)
            stored.pop("key", None)
            policy = {**default_policy, **stored}
        else:
            policy = default_policy

        return jsonify({
            "success": True,
            "message": "Pricing policy updated." if request.method == "PATCH" else None,
            "pricingPolicy": policy,
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


# =====================================================================
# SUPER ADMIN COMPANY CAREERS & PUBLIC OPENINGS MANAGEMENT
# =====================================================================

def _career_query(job_id):
    queries = [{"id": str(job_id)}, {"job_id": str(job_id)}]
    try:
        queries.append({"_id": ObjectId(str(job_id))})
    except Exception:
        pass
    return {"$or": queries}


# No hardcoded or auto-seeded openings: the careers collection is managed
# exclusively from the /super-admin/careers panel. If it is empty, the public
# page shows an honest "no current openings" state.


@super_admin_bp.route("/api/careers/openings", methods=["GET"])
def public_career_openings():
    """Public endpoint to fetch published jobs for the /career landing page."""
    try:
        db = get_mongo_db()
        raw = list(db.company_careers.find({"status": "published"})) if db is not None else []

        clean_jobs = []
        for j in raw:
            j["id"] = str(j.get("id") or j.get("job_id") or j.get("_id", ""))
            j.pop("_id", None)
            clean_jobs.append(j)

        return jsonify({"success": True, "jobs": clean_jobs}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e), "jobs": []}), 200


@super_admin_bp.route("/api/careers/apply", methods=["POST"])
def public_career_apply():
    """Public endpoint for candidates to apply to a Progeni Atlas company opening."""
    try:
        db = get_mongo_db()
        data = request.get_json() or {}
        name = str(data.get("name") or data.get("applicantName") or "").strip()
        email = str(data.get("email") or data.get("applicantEmail") or "").strip()
        job_id = str(data.get("jobId") or data.get("job_id") or "").strip()
        job_title = str(data.get("jobTitle") or data.get("job_title") or "").strip()
        linkedin = str(data.get("linkedIn") or data.get("applicantLinkedIn") or "").strip()
        note = str(data.get("note") or data.get("applicantNote") or "").strip()

        if not name or not email:
            return jsonify({"success": False, "error": "Name and email are required."}), 400

        application_doc = {
            "id": f"app-{uuid.uuid4().hex[:8]}",
            "jobId": job_id,
            "jobTitle": job_title,
            "applicantName": name,
            "applicantEmail": email,
            "applicantLinkedIn": linkedin,
            "applicantNote": note,
            "status": "new",
            "appliedAt": datetime.now(timezone.utc).isoformat()
        }

        if db is not None:
            db.career_applications.insert_one(application_doc)
            # Increment application count on the job
            if job_id:
                db.company_careers.update_one(
                    _career_query(job_id),
                    {"$inc": {"application_count": 1}}
                )

        return jsonify({"success": True, "message": "Application submitted successfully."}), 201
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/careers", methods=["GET", "POST"])
@require_super_admin
def super_admin_careers():
    """List or create internal company job openings for Progeni Atlas."""
    try:
        db = get_mongo_db()
        if request.method == "GET":
            raw = list(db.company_careers.find({}).sort("created_at", -1)) if db is not None else []

            clean_jobs = []
            published_count = 0
            draft_count = 0

            # Count applications per job
            app_counts = {}
            if db is not None:
                for a in db.career_applications.find({}):
                    jid = str(a.get("jobId", ""))
                    if jid:
                        app_counts[jid] = app_counts.get(jid, 0) + 1

            for j in raw:
                job_id = str(j.get("id") or j.get("job_id") or j.get("_id", ""))
                j["id"] = job_id
                j.pop("_id", None)
                j["application_count"] = app_counts.get(job_id, j.get("application_count", 0))
                status = j.get("status", "published")
                if status == "published":
                    published_count += 1
                else:
                    draft_count += 1
                clean_jobs.append(j)

            total_applications = sum(app_counts.values()) if db is not None else 0

            return jsonify({
                "success": True,
                "careers": clean_jobs,
                "total": len(clean_jobs),
                "publishedCount": published_count,
                "draftCount": draft_count,
                "totalApplications": total_applications
            }), 200

        # POST: Create a new opening
        data = request.get_json() or {}
        title = str(data.get("title", "")).strip()
        dept = str(data.get("dept", "Engineering")).strip()
        location = str(data.get("location", "Remote (Global)")).strip()
        job_type = str(data.get("type", "Full-time")).strip()
        experience = str(data.get("experience", "Senior (3+ yrs)")).strip()
        description = str(data.get("description", "")).strip()
        requirements = str(data.get("requirements", "")).strip()
        status = str(data.get("status", "published")).strip().lower()

        if not title:
            return jsonify({"success": False, "error": "Job title is required."}), 400

        job_id = f"job-{uuid.uuid4().hex[:6]}"
        now = datetime.now(timezone.utc).isoformat()
        new_job = {
            "id": job_id,
            "job_id": job_id,
            "title": title,
            "dept": dept,
            "location": location,
            "type": job_type,
            "experience": experience,
            "description": description,
            "requirements": requirements,
            "status": status,
            "application_count": 0,
            "created_at": now,
            "updated_at": now
        }

        if db is not None:
            db.company_careers.insert_one(new_job)
            new_job.pop("_id", None)

        return jsonify({"success": True, "career": new_job}), 201
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/careers/<job_id>", methods=["GET", "PUT", "PATCH", "DELETE"])
@require_super_admin
def super_admin_career_item(job_id):
    """Retrieve, update, publish/archive, or delete an internal company job opening."""
    try:
        db = get_mongo_db()
        q = _career_query(job_id)

        if request.method == "DELETE":
            if db is not None:
                res = db.company_careers.delete_one(q)
                if res.deleted_count == 0:
                    return jsonify({"success": False, "error": "Job opening not found."}), 404
            return jsonify({"success": True, "message": "Job opening deleted successfully."}), 200

        if request.method == "GET":
            if db is not None:
                job = db.company_careers.find_one(q)
                if not job:
                    return jsonify({"success": False, "error": "Job opening not found."}), 404
                job["id"] = str(job.get("id") or job.get("job_id") or job.get("_id", ""))
                job.pop("_id", None)
                return jsonify({"success": True, "career": job}), 200
            return jsonify({"success": False, "error": "Database unavailable."}), 500

        # PUT / PATCH: Update fields
        data = request.get_json() or {}
        updates = {"updated_at": datetime.now(timezone.utc).isoformat()}
        allowed = ["title", "dept", "location", "type", "experience", "description", "requirements", "status"]
        for field in allowed:
            if field in data:
                updates[field] = data[field]

        if db is not None:
            res = db.company_careers.update_one(q, {"$set": updates})
            job = db.company_careers.find_one(q)
            if not job:
                return jsonify({"success": False, "error": "Job opening not found."}), 404
            job["id"] = str(job.get("id") or job.get("job_id") or job.get("_id", ""))
            job.pop("_id", None)
            return jsonify({"success": True, "career": job}), 200

        return jsonify({"success": True, "career": {**data, "id": job_id}}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/careers/<job_id>/applications", methods=["GET"])
@require_super_admin
def super_admin_career_applications(job_id):
    """Fetch all candidate applications received for a specific company opening."""
    try:
        db = get_mongo_db()
        applications = []
        if db is not None:
            raw = list(db.career_applications.find({"jobId": job_id}).sort("appliedAt", -1))
            for a in raw:
                a["id"] = str(a.get("id") or a.get("_id", ""))
                a.pop("_id", None)
                applications.append(a)

        return jsonify({"success": True, "applications": applications, "count": len(applications)}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


# =====================================================================
# PROVIDER SPEND & UNIT ECONOMICS (LLM cost accounting)
# =====================================================================


def _percentile(sorted_vals: list[float], pct: float):
    """Linear-interpolation percentile; deterministic, no numpy. Returns None on empty."""
    if not sorted_vals:
        return None
    k = (len(sorted_vals) - 1) * float(pct)
    f = int(k)
    c = min(f + 1, len(sorted_vals) - 1)
    if f == c:
        return sorted_vals[f]
    d = k - f
    return sorted_vals[f] * (1 - d) + sorted_vals[c] * d


def _latency_block(items):
    """p50/p95/avg of shadow-event provider attempt durations (ms)."""
    durs = []
    for e in items:
        v = e.get("duration_ms")
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if f >= 0:
            durs.append(f)
    durs.sort()
    if not durs:
        return {"samples": 0, "p50": None, "p95": None, "avg": None, "min": None, "max": None}
    avg = sum(durs) / len(durs)
    return {
        "samples": len(durs),
        "p50": round(_percentile(durs, 0.50), 1),
        "p95": round(_percentile(durs, 0.95), 1),
        "avg": round(avg, 1),
        "min": round(durs[0], 1),
        "max": round(durs[-1], 1),
    }

@super_admin_bp.route("/api/super-admin/cost-overview", methods=["GET"])
@require_super_admin
def super_admin_cost_overview():
    """Honest, metered view of provider spend from platform_shadow_usage_events."""
    try:
        import calendar
        db = get_mongo_db()
        now = datetime.now(timezone.utc)
        month_start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        today_start = now.replace(hour=0, minute=0, second=0, microsecond=0)

        events = []
        if db is not None:
            events = list(db.platform_shadow_usage_events.find({}, {"_id": 0}).limit(20000))

        def _ts(e):
            v = e.get("created_at")
            if isinstance(v, str):
                try:
                    ts = datetime.fromisoformat(v.replace("Z", "+00:00"))
                except ValueError:
                    return None
            elif isinstance(v, datetime):
                ts = v
            else:
                return None
            # Legacy events may carry naive datetimes â€” normalize to tz-aware UTC
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=timezone.utc)
            return ts

        month_events = [e for e in events if (lambda ts: ts is not None and ts >= month_start)(_ts(e))]
        today_events = [e for e in events if (lambda ts: ts is not None and ts >= today_start)(_ts(e))]
        attempts_total = len(events)

        def _num(v):
            try:
                f = float(v) if v is not None else 0.0
                return f if f == f else 0.0
            except (TypeError, ValueError):
                return 0.0

        def summarize(items):
            usd = sum(_num(e.get("provider_cost_amount")) for e in items)
            inr = sum(_num(e.get("provider_cost_inr")) for e in items)
            tokens_in = sum(int(_num((e.get("measured_usage") or {}).get("input_tokens"))) for e in items)
            tokens_out = sum(int(_num((e.get("measured_usage") or {}).get("output_tokens"))) for e in items)
            attempts = len(items)

            status_counts = {}
            for e in items:
                key = str(e.get("cost_status") or "unknown")
                status_counts[key] = status_counts.get(key, 0) + 1

            ok = sum(1 for e in items if str(e.get("status")) == "success")

            by_service = {}
            for e in items:
                s = str(e.get("service_category") or "unknown")
                svc = by_service.setdefault(s, {"attempts": 0, "usd": 0.0, "inr": 0.0, "tokens_in": 0, "tokens_out": 0})
                svc["attempts"] += 1
                svc["usd"] += _num(e.get("provider_cost_amount"))
                svc["inr"] += _num(e.get("provider_cost_inr"))
                u = e.get("measured_usage") or {}
                svc["tokens_in"] += int(_num(u.get("input_tokens")))
                svc["tokens_out"] += int(_num(u.get("output_tokens")))

            by_model = {}
            for e in items:
                key = f"{str(e.get('provider') or 'unknown')}/{str(e.get('model') or 'unknown')}"
                m = by_model.setdefault(key, {
                    "provider": str(e.get("provider") or "unknown"),
                    "model": str(e.get("model") or "unknown"),
                    "attempts": 0,
                    "usd": 0.0,
                    "inr": 0.0,
                    "tokens_in": 0,
                    "tokens_out": 0,
                })
                m["attempts"] += 1
                m["usd"] += _num(e.get("provider_cost_amount"))
                m["inr"] += _num(e.get("provider_cost_inr"))
                u = e.get("measured_usage") or {}
                m["tokens_in"] += int(_num(u.get("input_tokens")))
                m["tokens_out"] += int(_num(u.get("output_tokens")))

            by_operation = {}
            for e in items:
                op = str(e.get("operation") or "llm_chat")
                o = by_operation.setdefault(op, {"attempts": 0, "usd": 0.0, "inr": 0.0})
                o["attempts"] += 1
                o["usd"] += _num(e.get("provider_cost_amount"))
                o["inr"] += _num(e.get("provider_cost_inr"))

            for svc in by_service.values():
                svc["usd"] = round(svc["usd"], 6)
                svc["inr"] = round(svc["inr"], 6)
            for m in by_model.values():
                m["usd"] = round(m["usd"], 6)
                m["inr"] = round(m["inr"], 6)
            for o in by_operation.values():
                o["usd"] = round(o["usd"], 6)
                o["inr"] = round(o["inr"], 6)

            return {
                "attempts": attempts,
                "successful": ok,
                "failed": attempts - ok,
                "usd": round(usd, 6),
                "inr": round(inr, 6),
                "tokens_in": tokens_in,
                "tokens_out": tokens_out,
                "status_counts": status_counts,
                "by_service": by_service,
                "by_model": list(by_model.values()),
                "by_operation": by_operation,
            }

        month_summary = summarize(month_events)
        today_summary = summarize(today_events)
        latency_all = _latency_block(events)
        latency_month = _latency_block(month_events)
        latency_today = _latency_block(today_events)

        daily = {}
        for e in events:
            ts = _ts(e)
            if not ts:
                continue
            day = ts.date().isoformat()
            daily[day] = daily.get(day, 0.0) + _num(e.get("provider_cost_inr"))
        series = [{"date": d, "count": round(v, 2)} for d, v in sorted(daily.items())][-14:]

        completed_month = 0
        completed_total = 0
        if db is not None:
            try:
                completed_month = db.interview_sessions.count_documents({
                    "status": {"$in": ["completed", "evaluated"]},
                    "created_at": {"$gte": month_start},
                })
                completed_total = db.interview_sessions.count_documents({
                    "status": {"$in": ["completed", "evaluated"]},
                })
            except Exception:
                pass
        completed_month = completed_month or 0
        completed_total = completed_total or 0

        cost_per_completed = (month_summary["inr"] / completed_month) if completed_month else None

        day_of_month = now.day
        days_in_month = calendar.monthrange(now.year, now.month)[1]
        elapsed = max(day_of_month, 1)
        run_rate_inr = (month_summary["inr"] / elapsed) * days_in_month if month_summary["inr"] > 0 else 0.0

        pricing = []
        if db is not None:
            for p in db.platform_llm_pricing.find({"active": True}, {"_id": 0}).sort("id", 1):
                pricing.append({
                    "id": p.get("id"),
                    "call_type": p.get("call_type"),
                    "provider_kind": p.get("provider_kind"),
                    "match_type": p.get("match_type"),
                    "model_pattern": p.get("model_pattern"),
                    "rates": p.get("rates", {}),
                    "seed_source": p.get("seed_source"),
                    "version": int(p.get("version") or 1),
                })

        return jsonify({
            "success": True,
            "currency": "INR",
            "fx_rate_usd_to_inr": 83.0,
            "generated_at": now.isoformat(),
            "attempts_total": attempts_total,
            "today": today_summary,
            "month": month_summary,
            "completed_interviews_month": completed_month,
            "completed_interviews_total": completed_total,
            "cost_per_completed_interview_inr": round(cost_per_completed, 4) if cost_per_completed is not None else None,
            "run_rate_month_inr": round(run_rate_inr, 2),
            "latency_ms": {
                "all_time": latency_all,
                "month": latency_month,
                "today": latency_today,
            },
            "series": series,
            "pricing": pricing,
        }), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500


@super_admin_bp.route("/api/super-admin/pricing/<pricing_id>", methods=["PATCH", "PUT"])
@require_super_admin
def super_admin_update_pricing(pricing_id):
    """Adjust a rate-card entry (admin pricing governance)."""
    try:
        user = getattr(g, "user", None) or {}
        actor_email = str(user.get("email") or "").strip().lower() or "super_admin"
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503

        doc = db.platform_llm_pricing.find_one({"id": pricing_id})
        if not doc:
            return jsonify({"success": False, "error": "Pricing entry not found."}), 404

        data = request.get_json(silent=True) or {}
        rates = dict(doc.get("rates") or {})
        changed = {}
        for key in ("input_per_1m_tokens", "output_per_1m_tokens", "cached_input_per_1m_tokens"):
            if key in data:
                try:
                    val = float(data[key])
                    if val < 0:
                        return jsonify({"success": False, "error": f"{key} cannot be negative"}), 400
                    rates[key] = val
                    changed[key] = val
                except (TypeError, ValueError):
                    return jsonify({"success": False, "error": f"{key} must be a number"}), 400

        if not changed:
            return jsonify({"success": False, "error": "No rate fields supplied."}), 400

        if data.get("active") is not None:
            active = bool(data.get("active"))
        else:
            active = bool(doc.get("active", True))

        now = datetime.now(timezone.utc).isoformat()
        db.platform_llm_pricing.update_one(
            {"id": pricing_id},
            {"$set": {
                "rates": rates,
                "active": active,
                "version": int(doc.get("version") or 1) + 1,
                "updated_at": now,
                "updated_by": actor_email,
            }},
        )
        try:
            chain_append(db.audit_logs, {
                "id": str(uuid.uuid4()),
                "actor_id": str(user.get("id") or user.get("_id") or actor_email),
                "actor_email": actor_email,
                "actor_name": str(user.get("full_name") or "Super Administrator"),
                "action": f"pricing.update.{pricing_id}",
                "entity_type": "llm_pricing",
                "entity_id": pricing_id,
                "detail": {"changed": changed, "active": active},
                "created_at": now,
            })
        except Exception:
            pass
        return jsonify({"success": True, "id": pricing_id, "rates": rates, "active": active, "version": int(doc.get("version") or 1) + 1}), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500
def _aptitude_admin_template(template: dict) -> dict:
    """Admin view of a test blueprint: structure and policy only, no secrets."""
    return {
        "id": template.get("id"),
        "title": template.get("title"),
        "subtitle": template.get("subtitle"),
        "description": template.get("description"),
        "durationMinutes": int(template.get("durationMinutes") or 0),
        "totalQuestions": int(template.get("totalQuestions") or 0),
        "sections": [
            {
                "name": section.get("name"),
                "questionCount": int(section.get("questionCount") or 0),
                "suggestedMinutes": section.get("suggestedMinutes", section.get("timeMinutes", 0)),
            }
            for section in (template.get("sections") or [])
        ],
        "negativeMarking": bool(template.get("negativeMarking", False)),
        "proctoringStrictness": template.get("proctoringStrictness"),
        "exposureCapPerUser": int(template.get("exposureCapPerUser") or 3),
        "violationLimits": template.get("violationLimits") or {},
        "benchmarkScore": float(template.get("benchmarkScore", 60.0)),
        "cutoffScore": float(template.get("cutoffScore", 60.0)),
        "blueprintTags": list(template.get("blueprintTags") or []),
        "version": int(template.get("version") or 1),
        "difficultyMix": template.get("difficultyMix") or {},
        "anchorItems": list(template.get("anchorItems") or []),
    }


@super_admin_bp.route("/api/super-admin/aptitude/overview", methods=["GET"])
@require_super_admin
def super_admin_aptitude_overview():
    """Aptitude control plane: KPIs, templates, sectional accuracy, integrity
    posture and the latest candidate attempts."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503

        try:
            days = max(1, min(int(request.args.get("days", 14)), 90))
        except (TypeError, ValueError):
            days = 14
        template_filter = str(request.args.get("templateId") or "").strip()

        from app.aptitude.bank import STANDARD_TEST_TEMPLATES

        projection = {
            "_id": 0,
            "sessionId": 1, "candidateId": 1, "candidateName": 1,
            "templateId": 1, "templateTitle": 1, "status": 1,
            "startedAt": 1, "completedAt": 1, "terminatedReason": 1,
            "durationMinutes": 1,
            "scorecard.overallScore": 1, "scorecard.accuracyPercent": 1,
            "scorecard.percentile": 1, "scorecard.trustScore": 1,
            "scorecard.integrityVerdict": 1, "scorecard.sectionBreakdown": 1,
            "scorecard.attempted": 1, "scorecard.correct": 1,
            "telemetry.tabSwitchCount": 1, "telemetry.fullscreenExitCount": 1,
            "telemetry.devtoolsOpenedCount": 1, "telemetry.copyPasteAttempts": 1,
        }
        sessions = list(
            db.aptitude_sessions.find(
                {"templateId": template_filter} if template_filter else {},
                projection,
            )
        )

        status_counts: dict = {}
        template_stats: dict = {}
        section_stats: dict = {}
        verdict_counts: dict = {}
        violation_totals = {"tabSwitch": 0, "fullscreenExit": 0, "devtools": 0, "copyPaste": 0}
        breach_counts = {"tabSwitch": 0, "fullscreenExit": 0, "devtools": 0}
        scores, accuracies, percentiles, trust_scores = [], [], [], []
        candidate_ids = set()

        for session in sessions:
            status = str(session.get("status") or "in_progress").lower()
            status_counts[status] = status_counts.get(status, 0) + 1
            scorecard = session.get("scorecard") or {}

            template_key = str(session.get("templateId") or "unknown")
            tstat = template_stats.setdefault(template_key, {
                "templateId": template_key,
                "title": session.get("templateTitle") or "Aptitude Assessment",
                "attempts": 0, "completed": 0,
                "scoreSum": 0.0, "accuracySum": 0.0, "scored": 0,
            })
            tstat["attempts"] += 1

            if status == "completed" and scorecard:
                tstat["completed"] += 1
                tstat["scoreSum"] += float(scorecard.get("overallScore") or 0)
                tstat["accuracySum"] += float(scorecard.get("accuracyPercent") or 0)
                tstat["scored"] += 1
                scores.append(float(scorecard.get("overallScore") or 0))
                accuracies.append(float(scorecard.get("accuracyPercent") or 0))
                if scorecard.get("percentile") is not None:
                    percentiles.append(float(scorecard.get("percentile")))
                if scorecard.get("trustScore") is not None:
                    trust_scores.append(float(scorecard.get("trustScore")))
                verdict = str(scorecard.get("integrityVerdict") or "clean").lower()
                verdict_counts[verdict] = verdict_counts.get(verdict, 0) + 1
                for section_name, section in (scorecard.get("sectionBreakdown") or {}).items():
                    agg = section_stats.setdefault(section_name, {
                        "section": section_name, "total": 0, "attempted": 0,
                        "correct": 0, "timeSpent": 0.0,
                    })
                    agg["total"] += int(section.get("total") or 0)
                    agg["attempted"] += int(section.get("attempted") or 0)
                    agg["correct"] += int(section.get("correct") or 0)
                    agg["timeSpent"] += float(section.get("timeSpent") or 0)

            telemetry = session.get("telemetry") or {}
            violation_totals["tabSwitch"] += int(telemetry.get("tabSwitchCount") or 0)
            violation_totals["fullscreenExit"] += int(telemetry.get("fullscreenExitCount") or 0)
            violation_totals["devtools"] += int(telemetry.get("devtoolsOpenedCount") or 0)
            violation_totals["copyPaste"] += int(telemetry.get("copyPasteAttempts") or 0)
            if status == "terminated":
                reason = str(session.get("terminatedReason") or "").lower()
                if "tab switch" in reason:
                    breach_counts["tabSwitch"] += 1
                if "fullscreen" in reason:
                    breach_counts["fullscreenExit"] += 1
                if "devtools" in reason:
                    breach_counts["devtools"] += 1

            candidate_id = str(session.get("candidateId") or "")
            if candidate_id:
                candidate_ids.add(candidate_id)

        # Candidate identity for the recent-attempts table (never passwords).
        user_map: dict = {}
        if candidate_ids:
            try:
                for user in db.users.find(
                    {"id": {"$in": list(candidate_ids)}},
                    {"_id": 0, "id": 1, "email": 1, "full_name": 1, "name": 1},
                ):
                    user_map[str(user.get("id"))] = {
                        "email": user.get("email"),
                        "name": user.get("full_name") or user.get("name"),
                    }
            except Exception:
                user_map = {}

        recent_attempts = []
        for session in sorted(sessions, key=lambda row: str(row.get("startedAt") or ""), reverse=True)[:25]:
            scorecard = session.get("scorecard") or {}
            candidate_id = str(session.get("candidateId") or "")
            identity = user_map.get(candidate_id) or {}
            recent_attempts.append({
                "sessionId": session.get("sessionId"),
                "candidateId": candidate_id or None,
                "candidateName": session.get("candidateName") or identity.get("name") or "Candidate",
                "candidateEmail": identity.get("email"),
                "templateId": session.get("templateId"),
                "templateTitle": session.get("templateTitle") or "Aptitude Assessment",
                "status": str(session.get("status") or "in_progress").lower(),
                "overallScore": scorecard.get("overallScore"),
                "accuracyPercent": scorecard.get("accuracyPercent"),
                "percentile": scorecard.get("percentile"),
                "trustScore": scorecard.get("trustScore"),
                "integrityVerdict": scorecard.get("integrityVerdict"),
                "attempted": scorecard.get("attempted"),
                "correct": scorecard.get("correct"),
                "startedAt": session.get("startedAt"),
                "completedAt": session.get("completedAt"),
                "durationMinutes": session.get("durationMinutes"),
                "terminatedReason": session.get("terminatedReason"),
            })

        daily = []
        now = datetime.now(timezone.utc)
        for offset in range(days - 1, -1, -1):
            day = (now - timedelta(days=offset)).strftime("%Y-%m-%d")
            started = sum(1 for s in sessions if str(s.get("startedAt") or "").startswith(day))
            completed = sum(
                1 for s in sessions
                if str(s.get("status") or "").lower() == "completed"
                and str(s.get("completedAt") or s.get("startedAt") or "").startswith(day)
            )
            daily.append({"date": day, "started": started, "completed": completed})

        # Industry-style derived metrics: pass rate vs cut-off, drop-out rate,
        # attempt duration, window trend and the score distribution.
        benchmark_default = 60.0
        pass_count = sum(1 for score in scores if score >= benchmark_default)
        pass_rate = round(pass_count / len(scores) * 100, 1) if scores else None
        attempts_so_far = len(sessions)
        drop_out_rate = (
            round(100 - (status_counts.get("completed", 0) / attempts_so_far * 100), 1)
            if attempts_so_far else None
        )

        duration_minutes = []
        for session in sessions:
            if str(session.get("status") or "").lower() != "completed":
                continue
            try:
                start = datetime.fromisoformat(str(session.get("startedAt")).replace("Z", "+00:00"))
                end = datetime.fromisoformat(str(session.get("completedAt")).replace("Z", "+00:00"))
                minutes = (end - start).total_seconds() / 60.0
                if 0 < minutes < 24 * 60:
                    duration_minutes.append(minutes)
            except (TypeError, ValueError):
                continue
        avg_duration = round(sum(duration_minutes) / len(duration_minutes), 1) if duration_minutes else None

        buckets = [f"{i * 10}-{i * 10 + 10}" for i in range(10)]
        bucket_counts = {bucket: 0 for bucket in buckets}
        for score in scores:
            bucket_counts[buckets[min(9, max(0, int(score // 10)))]] += 1
        score_distribution = [{"bucket": bucket, "count": bucket_counts[bucket]} for bucket in buckets]

        current_start = (now - timedelta(days=days)).isoformat()
        previous_start = (now - timedelta(days=days * 2)).isoformat()
        started_current = sum(1 for s in sessions if str(s.get("startedAt") or "") >= current_start)
        started_previous = sum(
            1 for s in sessions
            if previous_start <= str(s.get("startedAt") or "") < current_start
        )

        def _delta(current: int, previous: int):
            if previous <= 0:
                return None
            return round((current - previous) / previous * 100, 1)

        trends = {
            "windowStarted": started_current,
            "previousWindowStarted": started_previous,
            "attemptsDeltaPct": _delta(started_current, started_previous),
        }

        events = []
        try:
            events = [
                {"name": e.get("_id"), "count": e.get("count", 0)}
                for e in db.aptitude_events.aggregate([
                    {"$group": {"_id": "$name", "count": {"$sum": 1}}},
                    {"$sort": {"count": -1}},
                    {"$limit": 10},
                ])
            ]
        except Exception:
            pass

        attempts = len(sessions)
        completed_total = status_counts.get("completed", 0)
        section_rows = sorted(
            (
                {
                    "section": value["section"],
                    "total": value["total"],
                    "attempted": value["attempted"],
                    "correct": value["correct"],
                    "accuracy": round(value["correct"] / value["attempted"] * 100, 1) if value["attempted"] else 0.0,
                    "avgSeconds": round(value["timeSpent"] / value["attempted"], 1) if value["attempted"] else 0.0,
                }
                for value in section_stats.values()
            ),
            key=lambda row: row["section"],
        )

        return jsonify({
            "success": True,
            "days": days,
            "templateId": template_filter or None,
            "generatedAt": datetime.now(timezone.utc).isoformat(),
            "templates": [_aptitude_admin_template(t) for t in STANDARD_TEST_TEMPLATES],
            "kpis": {
                "attempts": attempts,
                "completed": completed_total,
                "inProgress": status_counts.get("in_progress", 0),
                "terminated": status_counts.get("terminated", 0),
                "uniqueCandidates": len(candidate_ids),
                "completionRate": round(completed_total / attempts * 100, 1) if attempts else 0.0,
                "avgScore": round(sum(scores) / len(scores), 1) if scores else None,
                "avgAccuracy": round(sum(accuracies) / len(accuracies), 1) if accuracies else None,
                "avgPercentile": round(sum(percentiles) / len(percentiles), 1) if percentiles else None,
                "avgTrustScore": round(sum(trust_scores) / len(trust_scores), 1) if trust_scores else None,
                "passRate": pass_rate,
                "dropOutRate": drop_out_rate,
                "avgDurationMinutes": avg_duration,
            },
            "statusBreakdown": [{"status": k, "count": v} for k, v in sorted(status_counts.items())],
            "templateBreakdown": [
                {
                    "templateId": v["templateId"],
                    "title": v["title"],
                    "attempts": v["attempts"],
                    "completed": v["completed"],
                    "avgScore": round(v["scoreSum"] / v["scored"], 1) if v["scored"] else None,
                    "avgAccuracy": round(v["accuracySum"] / v["scored"], 1) if v["scored"] else None,
                }
                for v in template_stats.values()
            ],
            "sectionPerformance": section_rows,
            "integrity": {
                "verdicts": [{"verdict": k, "count": v} for k, v in sorted(verdict_counts.items())],
                "violations": violation_totals,
                "breaches": breach_counts,
            },
            "events": events,
            "daily": daily,
            "scoreDistribution": score_distribution,
            "trends": trends,
            "recentAttempts": recent_attempts,
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/aptitude/questions", methods=["GET"])
@require_super_admin
def super_admin_aptitude_questions():
    """Browse every aptitude item: static seed, verified LLM bank and parameterized families."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503

        section = str(request.args.get("section") or "").strip()
        difficulty = str(request.args.get("difficulty") or "").strip().lower()
        source = str(request.args.get("source") or "all").strip().lower()
        status_filter = str(request.args.get("status") or "all").strip().lower()
        search = str(request.args.get("q") or "").strip().lower()
        try:
            page = max(1, int(request.args.get("page", 1)))
        except (TypeError, ValueError):
            page = 1
        try:
            limit = max(1, min(int(request.args.get("limit", 20)), 100))
        except (TypeError, ValueError):
            limit = 20

        from app.aptitude.bank import APTITUDE_QUESTIONS_CATALOG
        from app.aptitude.families import FAMILIES

        rows: list[dict] = []

        if source in ("all", "static"):
            for q in APTITUDE_QUESTIONS_CATALOG:
                options = [str(o) for o in (q.get("options") or [])]
                ci = q.get("correctIndex")
                rows.append({
                    "id": q.get("id"),
                    "source": "static",
                    "section": q.get("section"),
                    "topic": q.get("topic"),
                    "difficulty": q.get("difficulty"),
                    "prompt": q.get("prompt"),
                    "options": options,
                    "correctIndex": ci,
                    "correctAnswer": options[ci] if isinstance(ci, int) and 0 <= ci < len(options) else "",
                    "shortSolution": "",
                    "detailedSolution": q.get("explanation", ""),
                    "explanation": q.get("explanation", ""),
                    "formula": q.get("formula", ""),
                    "timeRecommendedSeconds": q.get("timeRecommendedSeconds"),
                    "tags": [],
                })

        if source in ("all", "generated") and db is not None:
            query: dict = {}
            if section:
                query["section"] = {"$regex": f"^{re.escape(section)}$", "$options": "i"}
            if difficulty:
                query["difficulty"] = difficulty
            for q in db.aptitude_generated_bank.find(query, {"_id": 0}):
                options = [str(o) for o in (q.get("options") or [])]
                ci = q.get("correctIndex")
                rows.append({
                    "id": q.get("id"),
                    "source": "generated",
                    "section": q.get("section"),
                    "topic": q.get("topic"),
                    "difficulty": q.get("difficulty"),
                    "prompt": q.get("prompt"),
                    "options": options,
                    "correctIndex": ci,
                    "correctAnswer": q.get("correctAnswer") or (options[ci] if isinstance(ci, int) and 0 <= ci < len(options) else ""),
                    "shortSolution": q.get("shortSolution", ""),
                    "detailedSolution": q.get("detailedSolution") or q.get("explanation", ""),
                    "explanation": q.get("explanation", ""),
                    "formula": q.get("formula", ""),
                    "timeRecommendedSeconds": q.get("timeRecommendedSeconds"),
                    "tags": q.get("tags") or [],
                    "createdAt": q.get("createdAt").isoformat() if hasattr(q.get("createdAt"), "isoformat") else q.get("createdAt"),
                })

        if source in ("all", "families"):
            for family in FAMILIES:
                rows.append({
                    "id": family.get("id"),
                    "source": "family",
                    "section": family.get("section"),
                    "topic": family.get("topic"),
                    "difficulty": family.get("difficulty"),
                    "prompt": "",
                    "options": [],
                    "correctIndex": None,
                    "correctAnswer": "",
                    "shortSolution": "",
                    "detailedSolution": "Parameterized family: a fresh item is generated at runtime from randomized parameters and validated before delivery.",
                    "explanation": "",
                    "formula": "",
                    "tags": family.get("tags") or [],
                })

        if section:
            rows = [r for r in rows if str(r.get("section") or "").lower() == section.lower()]

        # Lifecycle status (active / review / retired) from the governance store.
        from app.aptitude.bank import ITEM_STATUS_COLLECTION
        status_map: dict = {}
        if db is not None:
            try:
                for row in db[ITEM_STATUS_COLLECTION].find(
                    {}, {"_id": 0, "itemId": 1, "status": 1, "reason": 1}
                ):
                    status_map[str(row.get("itemId"))] = row
            except Exception:
                status_map = {}
        for row in rows:
            meta = status_map.get(str(row.get("id"))) or {}
            row["status"] = meta.get("status") or "active"
            row["statusReason"] = meta.get("reason")
        if status_filter != "all":
            rows = [r for r in rows if str(r.get("status")) == status_filter]

        if search:
            rows = [
                r for r in rows
                if search in " ".join(
                    str(r.get(k) or "") for k in ("id", "prompt", "topic", "section", "correctAnswer")
                ).lower()
            ]

        counts = {
            "static": len(APTITUDE_QUESTIONS_CATALOG),
            "generated": 0,
            "families": len(FAMILIES),
        }
        try:
            counts["generated"] = db.aptitude_generated_bank.count_documents({})
        except Exception:
            counts["generated"] = 0
        counts["all"] = counts["static"] + counts["generated"] + counts["families"]

        total = len(rows)
        start = (page - 1) * limit
        page_rows = rows[start:start + limit]

        # Inline psychometrics + real exposure for each item on this page.
        from app.aptitude.analytics import STATS_COLLECTION as ITEM_STATS_COLLECTION
        page_ids = [str(r.get("id")) for r in page_rows if r.get("source") in ("static", "generated")]
        stats_map: dict = {}
        if page_ids and db is not None:
            try:
                for stat in db[ITEM_STATS_COLLECTION].find(
                    {"itemId": {"$in": page_ids}},
                    {"_id": 0, "itemId": 1, "attempts": 1, "pValue": 1,
                     "discrimination": 1, "irtDifficulty": 1, "flag": 1},
                ):
                    stats_map[str(stat.get("itemId"))] = stat
            except Exception:
                stats_map = {}

        for row in page_rows:
            stat = stats_map.get(str(row.get("id"))) or {}
            row["attempts"] = stat.get("attempts")
            row["pValue"] = stat.get("pValue")
            row["discrimination"] = stat.get("discrimination")
            row["irtDifficulty"] = stat.get("irtDifficulty")
            row["flag"] = stat.get("flag")
            row["timesServed"] = 0
            if row.get("source") in ("static", "generated") and db is not None:
                item_id = row.get("id")
                try:
                    from_ledger = db.aptitude_question_usage.count_documents({"itemId": item_id})
                    from_papers = db.aptitude_sessions.count_documents({"questions.id": item_id})
                    row["timesServed"] = max(from_ledger, from_papers)
                except Exception:
                    row["timesServed"] = 0

        return jsonify({
            "success": True,
            "counts": counts,
            "total": total,
            "page": page,
            "limit": limit,
            "items": page_rows,
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/aptitude/questions/<path:item_id>", methods=["GET"])
@require_super_admin
def super_admin_aptitude_question_detail(item_id):
    """Full detail for one aptitude item: static seed, generated bank or family."""
    try:
        db = get_mongo_db()
        from app.aptitude.bank import APTITUDE_QUESTIONS_CATALOG
        from app.aptitude.families import FAMILIES

        lifecycle: dict = {"status": "active", "statusReason": None}
        if db is not None:
            try:
                meta = db["aptitude_item_status"].find_one(
                    {"itemId": item_id}, {"_id": 0, "status": 1, "reason": 1}
                ) or {}
                lifecycle = {"status": meta.get("status") or "active", "statusReason": meta.get("reason")}
            except Exception:
                pass

        for q in APTITUDE_QUESTIONS_CATALOG:
            if str(q.get("id")) == item_id:
                options = [str(o) for o in (q.get("options") or [])]
                ci = q.get("correctIndex")
                return jsonify({"success": True, "item": {
                    **lifecycle,
                    "id": q.get("id"),
                    "source": "static",
                    "section": q.get("section"),
                    "topic": q.get("topic"),
                    "difficulty": q.get("difficulty"),
                    "prompt": q.get("prompt"),
                    "options": options,
                    "correctIndex": ci,
                    "correctAnswer": options[ci] if isinstance(ci, int) and 0 <= ci < len(options) else "",
                    "shortSolution": "",
                    "detailedSolution": q.get("explanation", ""),
                    "explanation": q.get("explanation", ""),
                    "formula": q.get("formula", ""),
                    "timeRecommendedSeconds": q.get("timeRecommendedSeconds"),
                    "tags": [],
                }}), 200

        if db is not None:
            q = db.aptitude_generated_bank.find_one({"id": item_id}, {"_id": 0})
            if q:
                options = [str(o) for o in (q.get("options") or [])]
                ci = q.get("correctIndex")
                return jsonify({"success": True, "item": {
                    **lifecycle,
                    "id": q.get("id"),
                    "source": "generated",
                    "section": q.get("section"),
                    "topic": q.get("topic"),
                    "difficulty": q.get("difficulty"),
                    "prompt": q.get("prompt"),
                    "options": options,
                    "correctIndex": ci,
                    "correctAnswer": q.get("correctAnswer") or (options[ci] if isinstance(ci, int) and 0 <= ci < len(options) else ""),
                    "shortSolution": q.get("shortSolution", ""),
                    "detailedSolution": q.get("detailedSolution") or q.get("explanation", ""),
                    "explanation": q.get("explanation", ""),
                    "formula": q.get("formula", ""),
                    "timeRecommendedSeconds": q.get("timeRecommendedSeconds"),
                    "tags": q.get("tags") or [],
                    "createdAt": q.get("createdAt").isoformat() if hasattr(q.get("createdAt"), "isoformat") else q.get("createdAt"),
                }}), 200

        for family in FAMILIES:
            if str(family.get("id")) == item_id:
                return jsonify({"success": True, "item": {
                    **lifecycle,
                    "id": family.get("id"),
                    "source": "family",
                    "section": family.get("section"),
                    "topic": family.get("topic"),
                    "difficulty": family.get("difficulty"),
                    "prompt": "",
                    "options": [],
                    "correctIndex": None,
                    "correctAnswer": "",
                    "shortSolution": "",
                    "detailedSolution": "Parameterized family: a fresh item is generated at runtime from randomized parameters and validated before delivery.",
                    "explanation": "",
                    "formula": "",
                    "tags": family.get("tags") or [],
                }}), 200

        return jsonify({"success": False, "error": "Question not found"}), 404
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/aptitude/questions/<path:item_id>/status", methods=["PATCH"])
@require_super_admin
def super_admin_aptitude_question_status(item_id):
    """Set an item's lifecycle status (active / review / retired). Audited."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        from app.aptitude.bank import ITEM_STATUS_COLLECTION, ITEM_STATUSES

        data = request.get_json(silent=True) or {}
        status = str(data.get("status") or "").strip().lower()
        reason = str(data.get("reason") or "").strip()
        if status not in ITEM_STATUSES:
            return jsonify({"success": False, "error": "status must be active, review or retired"}), 400
        if status == "retired" and len(reason) < 10:
            return jsonify({"success": False, "error": "A reason of at least 10 characters is required to retire an item"}), 400

        now = datetime.now(timezone.utc)
        try:
            actor_email = str((getattr(g, "user", None) or {}).get("email") or "admin@progeni.live")
        except Exception:
            actor_email = "admin@progeni.live"

        db[ITEM_STATUS_COLLECTION].update_one(
            {"itemId": item_id},
            {"$set": {
                "itemId": item_id,
                "status": status,
                "reason": reason or None,
                "updatedBy": actor_email,
                "updatedAt": now,
            }},
            upsert=True,
        )
        try:
            chain_append(db.audit_logs, {
                "id": str(uuid.uuid4()),
                "actor_id": actor_email,
                "actor_email": actor_email,
                "actor_name": "Super Administrator",
                "action": "aptitude.item_status",
                "entity_type": "aptitude_item",
                "entity_id": item_id,
                "detail": {"status": status, "reason": reason or None},
                "created_at": now,
            })
        except Exception:
            pass
        return jsonify({"success": True, "itemId": item_id, "status": status}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/aptitude/item-stats", methods=["GET"])
@require_super_admin
def super_admin_aptitude_item_stats():
    """Classical test-theory metrics per item: exposure, difficulty, discrimination and flags."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503

        from app.aptitude.analytics import STATS_COLLECTION, SETTINGS_KEY

        flag = str(request.args.get("flag") or "all").strip().lower()
        section = str(request.args.get("section") or "").strip()
        sort = str(request.args.get("sort") or "flag").strip().lower()
        try:
            page = max(1, int(request.args.get("page", 1)))
        except (TypeError, ValueError):
            page = 1
        try:
            limit = max(1, min(int(request.args.get("limit", 20)), 100))
        except (TypeError, ValueError):
            limit = 20

        query: dict = {}
        if flag and flag != "all":
            query["flag"] = None if flag == "clean" else flag
        if section:
            query["section"] = {"$regex": f"^{re.escape(section)}$", "$options": "i"}

        sort_map = {
            "flag": [("flag", 1), ("discrimination", 1)],
            "discrimination": [("discrimination", 1)],
            "served": [("served", -1)],
            "pValue": [("pValue", 1)],
            "attempts": [("attempts", -1)],
        }

        summary = None
        try:
            summary = db.platform_settings.find_one({"key": SETTINGS_KEY}, {"_id": 0})
        except Exception:
            summary = None

        items = []
        for row in (
            db[STATS_COLLECTION]
            .find(query, {"_id": 0})
            .sort(sort_map.get(sort, sort_map["flag"]))
            .skip((page - 1) * limit)
            .limit(limit)
        ):
            if hasattr(row.get("updatedAt"), "isoformat"):
                row["updatedAt"] = row["updatedAt"].isoformat()
            items.append(row)

        distributions: dict = {"exposure": [], "pValue": [], "discrimination": []}
        try:
            stat_rows = list(db[STATS_COLLECTION].find(
                {},
                {"_id": 0, "served": 1, "attempts": 1, "pValue": 1, "discrimination": 1},
            ))
            exposure_bands = [("0", 0, 0), ("1-2", 1, 2), ("3-5", 3, 5), ("6-10", 6, 10), ("11+", 11, 10**9)]
            distributions["exposure"] = [
                {"band": label, "count": sum(1 for r in stat_rows if low <= int(r.get("served") or 0) <= high)}
                for label, low, high in exposure_bands
            ]
            p_bands = [("0-20", 0, 20), ("20-40", 20, 40), ("40-60", 40, 60), ("60-80", 60, 80), ("80-100", 80, 100.1)]
            scored = [r for r in stat_rows if int(r.get("attempts") or 0) >= 5 and r.get("pValue") is not None]
            distributions["pValue"] = [
                {"band": label, "count": sum(1 for r in scored if low <= float(r["pValue"]) * 100 < high)}
                for label, low, high in p_bands
            ]
            with_disc = [r for r in stat_rows if r.get("discrimination") is not None]
            disc_bands = [("<0", -10**9, 0), ("0-0.15", 0, 0.15), ("0.15-0.3", 0.15, 0.3), ("0.3-0.5", 0.3, 0.5), ("0.5+", 0.5, 10**9)]
            distributions["discrimination"] = [
                {"band": label, "count": sum(1 for r in with_disc if low <= float(r["discrimination"]) < high)}
                for label, low, high in disc_bands
            ]
        except Exception:
            pass

        return jsonify({
            "success": True,
            "summary": summary,
            "counts": {
                "total": db[STATS_COLLECTION].count_documents({}),
                "calibrated": db[STATS_COLLECTION].count_documents({"discrimination": {"$ne": None}}),
                "flagged": db[STATS_COLLECTION].count_documents({"flag": {"$nin": [None, "low_exposure"]}}),
                "lowExposure": db[STATS_COLLECTION].count_documents({"flag": "low_exposure"}),
            },
            "distributions": distributions,
            "total": db[STATS_COLLECTION].count_documents(query),
            "page": page,
            "limit": limit,
            "items": items,
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/aptitude/item-stats/recompute", methods=["POST"])
@require_super_admin
def super_admin_aptitude_item_stats_recompute():
    """Rebuild item statistics from completed attempts (no LLM spend)."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503

        from app.aptitude.analytics import compute_item_stats, SETTINGS_KEY

        summary = compute_item_stats(db)
        try:
            actor_email = str((getattr(g, "user", None) or {}).get("email") or "admin@progeni.live")
            chain_append(db.audit_logs, {
                "id": str(uuid.uuid4()),
                "actor_id": actor_email,
                "actor_email": actor_email,
                "actor_name": "Super Administrator",
                "action": "aptitude.item_stats_recompute",
                "entity_type": "aptitude_item_stats",
                "entity_id": SETTINGS_KEY,
                "detail": {k: summary.get(k) for k in ("sessionsProcessed", "items", "flagged", "lowExposure", "avgDiscrimination")},
                "created_at": datetime.now(timezone.utc),
            })
        except Exception:
            pass
        return jsonify({"success": True, **summary}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/aptitude/llm-health", methods=["GET"])
@require_super_admin
def super_admin_aptitude_llm_health():
    """Generation-pipeline provider availability (metadata only, no secrets)."""
    try:
        from app.services.llm_service import check_provider_health
        return jsonify({"success": True, **check_provider_health()}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/aptitude/bank-stats", methods=["GET"])
@require_super_admin
def super_admin_aptitude_bank_stats():
    """Question-bank health: totals, families, usage ledger, daily-job status."""
    try:
        from app.aptitude.generator import bank_stats
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        return jsonify({"success": True, "bank": bank_stats(db)}), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500


@super_admin_bp.route("/api/super-admin/aptitude/generate-now", methods=["POST"])
@require_super_admin
def super_admin_aptitude_generate_now():
    """Admin-triggered batch generation (same as the scheduled auto job, but on demand)."""
    try:
        data = request.get_json(silent=True) or {}
        if data.get("confirm_spend") is not True:
            return jsonify({"success": False, "error": "confirm_spend=true is required (each batch consumes LLM tokens)."}), 400
        try:
            count = max(1, min(int(data.get("count") or 50), 50))
        except (TypeError, ValueError):
            count = 50
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503

        from app.aptitude.generator import generate_items, current_daily_slot_ist, SETTINGS_KEY
        result = generate_items(db, count)

        now_utc = datetime.now(timezone.utc)
        ist_today = (now_utc + timedelta(hours=5, minutes=30)).date().isoformat()
        current_slot = current_daily_slot_ist()
        try:
            if result.get("accepted", 0) > 0:
                db.platform_settings.update_one(
                    {"key": SETTINGS_KEY},
                    {"$set": {"lastRunDate": ist_today, "lastClaimDate": ist_today,
                               "lastRunSlot": current_slot, "lastClaimSlot": current_slot,
                               "lastResult": {**result, "at": result.get("at")},
                               "lastFailureDate": None}},
                    upsert=True,
                )
            try:
                actor_email = str((getattr(g, "user", None) or {}).get("email") or "admin@progeni.live")
            except Exception:
                actor_email = "admin@progeni.live"
            chain_append(db.audit_logs, {
                "id": str(uuid.uuid4()),
                "actor_id": actor_email,
                "actor_email": actor_email,
                "actor_name": "Super Administrator",
                "action": "aptitude.generate_now",
                "entity_type": "aptitude_bank",
                "entity_id": SETTINGS_KEY,
                "detail": {k: result.get(k) for k in ("accepted", "rejected", "deduped", "bankTotal", "status")},
                "created_at": now_utc,
            })
        except Exception:
            pass

        return jsonify({"success": True, **result}), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500


# =====================================================================
# TRANSCRIPT DOUBLE-RATING (ICC calibration pipeline)
# Two independent human ratings per completed interview, for Phase-2
# scoring calibration (Pearson/ICC vs the LLM). Stored on the session
# document itself: rating_pass_a / rating_pass_b / rater_id.
# =====================================================================

_RATING_PASS_FIELDS = ("rating_pass_a", "rating_pass_b")


def _rating_pass_ok(value):
    if not isinstance(value, dict):
        return False
    if len(value) > 40:  # sanity cap: a rubric pass is small
        return False
    try:
        import json
        json.dumps(value)
    except (TypeError, ValueError):
        return False
    return True


@super_admin_bp.route("/api/super-admin/transcript-ratings/<session_id>", methods=["POST"])
@require_super_admin
def super_admin_transcript_rating_submit(session_id):
    """Store one rater's pass on a completed session.

    Body: { rating_pass_a?: {...}, rating_pass_b?: {...}, rater_id?: str, notes?: str }
    Either or both passes may be supplied; each is validated and stored
    verbatim. Existing passes are overwritten only when re-supplied.
    """
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503

        data = request.get_json(silent=True) or {}
        updates = {}
        if "rating_pass_a" in data:
            if not _rating_pass_ok(data.get("rating_pass_a")):
                return jsonify({"success": False, "error": "rating_pass_a must be a compact JSON object (scoring rubric pass)."}), 400
            updates["rating_pass_a"] = data["rating_pass_a"]
        if "rating_pass_b" in data:
            if not _rating_pass_ok(data.get("rating_pass_b")):
                return jsonify({"success": False, "error": "rating_pass_b must be a compact JSON object (scoring rubric pass)."}), 400
            updates["rating_pass_b"] = data["rating_pass_b"]
        if not updates:
            return jsonify({"success": False, "error": "Supply rating_pass_a and/or rating_pass_b."}), 400

        rater = str(data.get("rater_id") or (getattr(g, "user", {}) or {}).get("email") or "").strip()
        if rater:
            updates["rater_id"] = rater
        notes = str(data.get("notes") or "").strip()
        if notes:
            updates["rating_notes"] = notes[:2000]
        now = datetime.now(timezone.utc)
        updates["rated_at"] = now.isoformat()
        updates["rated_by"] = str((getattr(g, "user", {}) or {}).get("email") or "").strip()
        updates["updated_at"] = now.isoformat()

        query = {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]}
        res = db.interview_sessions.update_one(query, {"$set": updates})
        if res.matched_count == 0:
            return jsonify({"success": False, "error": "Session not found."}), 404

        try:
            chain_append(db.audit_logs, {
                "action": "transcript_rating.submit",
                "user_id": str((getattr(g, "user", {}) or {}).get("id") or ""),
                "user_email": str((getattr(g, "user", {}) or {}).get("email") or ""),
                "entity_type": "interview_session",
                "entity_id": str(session_id),
                "detail": {"passes": [k for k in updates if k.startswith("rating")]},
                "created_at": now,
            })
        except Exception:
            pass

        session = db.interview_sessions.find_one(query, {"_id": 0})
        return jsonify({"success": True, "session_id": session_id, "stored": sorted(k for k in updates if k.startswith("rating")), "session": session}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/transcript-ratings/status", methods=["GET"])
@require_super_admin
def super_admin_transcript_rating_status():
    """Progress toward the calibration target for ICC scoring."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        q = {"status": {"$in": ["completed", "evaluated"]}}
        total = db.interview_sessions.count_documents(q)
        pass_a = db.interview_sessions.count_documents({**q, "rating_pass_a": {"$exists": True}})
        pass_b = db.interview_sessions.count_documents({**q, "rating_pass_b": {"$exists": True}})
        both = db.interview_sessions.count_documents({**q, "rating_pass_a": {"$exists": True}, "rating_pass_b": {"$exists": True}})
        target = 30
        return jsonify({
            "success": True,
            "completed_sessions": total,
            "rated_pass_a": pass_a,
            "rated_pass_b": pass_b,
            "dual_rated": both,
            "target_dual_rated": target,
            "remaining": max(0, target - both),
            "ready_for_icc": both >= target,
        }), 200
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500


@super_admin_bp.route("/api/super-admin/transcript-ratings/export.csv", methods=["GET"])
@require_super_admin
def super_admin_transcript_rating_export():
    """CSV of completed sessions for double-rater calibration.

    Columns: session id, scorecard fields, per-turn scores, rater passes,
    metered cost (from platform_shadow_usage_events grouped by session_id).
    """
    try:
        import csv
        import io
        import json
        from flask import Response

        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503

        sessions = list(
            db.interview_sessions.find(
                {"status": {"$in": ["completed", "evaluated"]}},
                {"_id": 0},
            ).sort("created_at", -1).limit(5000)
        )

        # Metered cost per session (single aggregation, avoids N+1).
        session_ids = [str(s.get("id") or s.get("session_id") or "") for s in sessions]
        metered = {}
        if session_ids:
            for row in db.platform_shadow_usage_events.aggregate([
                {"$match": {"session_id": {"$in": session_ids}}},
                {"$group": {
                    "_id": "$session_id",
                    "usd": {"$sum": "$provider_cost_amount"},
                    "inr": {"$sum": "$provider_cost_inr"},
                    "tokens_in": {"$sum": "$measured_usage.input_tokens"},
                    "tokens_out": {"$sum": "$measured_usage.output_tokens"},
                    "attempts": {"$sum": 1},
                }},
            ]):
                metered[str(row.get("_id") or "")] = row

        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow([
            "session_id", "created_at", "candidate_email", "job_title",
            "status", "answered_turns", "recommendation", "overall_score",
            "rating_pass_a", "rating_pass_b", "rater_id",
            "metered_usd", "metered_inr", "tokens_in", "tokens_out", "llm_attempts",
        ])

        def _safe_cell(value):
            # RFC 4180 doesn't protect against spreadsheet formula injection.
            # A cell beginning with =, +, -, @, tab or CR would be evaluated by
            # Excel/LibreOffice when the recruiter opens the file.
            s = str(value)
            if s[:1] in ("=", "+", "-", "@", "\t", "\r"):
                return "'" + s
            return s
        for s in sessions:
            sid = str(s.get("id") or s.get("session_id") or "")
            m = metered.get(sid) or {}
            w.writerow([
                _safe_cell(sid),
                _safe_cell(s.get("created_at") or ""),
                _safe_cell(s.get("candidate_email") or s.get("candidateEmail") or ""),
                _safe_cell(s.get("job_title") or s.get("role_title") or ""),
                _safe_cell(s.get("status") or ""),
                _safe_cell(s.get("answered_turns") or ""),
                _safe_cell(s.get("recommendation") or (s.get("scorecard") or {}).get("recommendation") or ""),
                _safe_cell(s.get("overall_score") or (s.get("scorecard") or {}).get("overall_score") or ""),
                _safe_cell(json.dumps(s.get("rating_pass_a"), ensure_ascii=False) if s.get("rating_pass_a") else ""),
                _safe_cell(json.dumps(s.get("rating_pass_b"), ensure_ascii=False) if s.get("rating_pass_b") else ""),
                _safe_cell(s.get("rater_id") or ""),
                round(float(m.get("usd") or 0.0), 6),
                round(float(m.get("inr") or 0.0), 6),
                int(m.get("tokens_in") or 0),
                int(m.get("tokens_out") or 0),
                int(m.get("attempts") or 0),
            ])
        try:
            chain_append(db.audit_logs, {
                "action": "transcript_rating.export_csv",
                "user_id": str((getattr(g, "user", {}) or {}).get("id") or ""),
                "user_email": str((getattr(g, "user", {}) or {}).get("email") or ""),
                "entity_type": "interview_sessions",
                "entity_id": "export",
                "detail": {"rows": len(sessions), "metered": bool(metered)},
                "created_at": datetime.now(timezone.utc),
            })
        except Exception:
            pass

        body = buf.getvalue().encode("utf-8-sig")
        filename = f"progeni_transcript_ratings_{datetime.now(timezone.utc).strftime('%Y-%m-%d')}.csv"
        return Response(
            body,
            mimetype="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{filename}"'},
        )
    except Exception:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500



# =====================================================================
# CALIBRATION & EVIDENCE DOSSIER (Phase 5)
# =====================================================================

@super_admin_bp.route("/api/super-admin/calibration", methods=["GET"])
@require_super_admin
def super_admin_calibration():
    """Inter-rater calibration report between the two human rating passes."""
    try:
        from core.calibration import compute_calibration
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        sessions = list(db.interview_sessions.find(
            {"status": {"$in": ["completed", "evaluated"]},
             "rating_pass_a": {"$exists": True},
             "rating_pass_b": {"$exists": True}},
            {"_id": 0, "id": 1, "session_id": 1,
             "rating_pass_a": 1, "rating_pass_b": 1, "rating_notes": 1},
        ).limit(5000))
        report = compute_calibration(sessions)
        return jsonify({"success": True, "report": report}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/dossiers/<session_id>/evidence", methods=["GET"])
@require_super_admin
def super_admin_dossier_evidence(session_id):
    """Evidence-linked dossier: scorecard -> verbatim turn quotes + timestamps.

    Deterministic, explainable mapping â€” zero LLM cost:
      * systemArchitecture  <= highest depth turn
      * problemSolving      <= highest correctness turn
      * communication       <= highest relevance turn
      * turns keep REAL /answer-recorded timestamps (never fabricated idx*180).
    """
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        session = db.interview_sessions.find_one(
            {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]},
            {"_id": 0},
        )
        if not session:
            return jsonify({"success": False, "error": "Session not found"}), 404

        turns = []
        for h in (session.get("history") or []):
            turns.append({
                "turn_index": h.get("turn_index"),
                "stage": h.get("stage"),
                "question": h.get("question"),
                "answer": h.get("answer"),
                "timestamp": h.get("timestamp"),
                "scores": h.get("scores"),
                "action_decision": h.get("action_decision"),
                "missing_concepts": h.get("missing_concepts"),
            })

        scorecard = session.get("scorecard") or {}

        def _quote_for(dim, key, used_turns):
            ranked = []
            for t in turns:
                s = t.get("scores") or {}
                v = s.get(key)
                try:
                    fv = float(v)
                except (TypeError, ValueError):
                    continue
                ranked.append((fv, t))
            ranked.sort(key=lambda pair: pair[0], reverse=True)
            pick = None
            for _fv, t in ranked:
                ti = t.get("turn_index")
                if ti not in used_turns:
                    pick = t
                    used_turns.add(ti)
                    break
            if pick is None and ranked:
                pick = ranked[0][1]
            if pick is None:
                pick = turns[0] if turns else {}
            anchor = None
            for _fv, t in ranked:
                if t is pick:
                    anchor = _fv
                    break
            quote = (pick or {}).get("answer") or ""
            return {
                "competency": dim,
                "quote": quote[:400],
                "quote_turn_index": (pick or {}).get("turn_index"),
                "quote_timestamp": (pick or {}).get("timestamp"),
                "anchor": anchor,
            }

        _used = set()
        evidence = [
            _quote_for("systemArchitecture", "depth", _used),
            _quote_for("problemSolving", "correctness", _used),
            _quote_for("communication", "relevance", _used),
        ]
        return jsonify({
            "success": True,
            "session_id": session_id,
            "recommendation": session.get("recommendation") or scorecard.get("recommendation"),
            "overall_score": session.get("overall_score") or scorecard.get("overall_score"),
            "model_used": scorecard.get("model_used") or "unknown",
            "evidence": evidence,
            "turns": turns,
            "scorecard": scorecard,
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


# =====================================================================
# PHASE 6 â€” COMPLIANCE INDUSTRIALIZATION
# Retention enforcement Â· data-deletion requests Â· audit-chain verifier
# LL144 / bias-audit extract Â· AEDT 10-business-day notice preview
# =====================================================================


@super_admin_bp.route("/api/super-admin/data-governance/retention/run", methods=["POST"])
@require_super_admin
def super_admin_retention_run():
    """Run retention policies. dry_run defaults to True â€” pass {"dry_run": false} to enforce."""
    try:
        data = request.get_json(silent=True) or {}
        dry_run = bool(data.get("dry_run", True))
        from core.retention import run_retention
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        report = run_retention(db, dry_run=dry_run, actor_email=str((getattr(g, "user", {}) or {}).get("email") or "system"))
        try:
            chain_append(db.audit_logs, {
                "action": "retention.run",
                "user_id": str((getattr(g, "user", {}) or {}).get("id") or ""),
                "user_email": str((getattr(g, "user", {}) or {}).get("email") or ""),
                "entity_type": "data_governance",
                "entity_id": "retention",
                "detail": {"dry_run": dry_run, "actions": report.get("actions")},
                "created_at": datetime.now(timezone.utc),
            })
        except Exception:
            pass
        return jsonify({"success": True, "report": report}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/audit-logs/verify-chain", methods=["GET"])
@require_super_admin
def super_admin_audit_chain_verify():
    """Run the hash-chain verifier over all chained audit events."""
    try:
        from core.audit_chain import verify_chain
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        docs = list(db.audit_logs.find(
            {"auditHash": {"$exists": True}},
            {"_id": 0, "seq": 1, "auditHash": 1, "prev_hash": 1, "action": 1,
             "user_id": 1, "user_email": 1, "entity_type": 1, "entity_id": 1,
             "detail": 1, "created_at": 1},
        ).limit(20000))
        report = verify_chain(docs)
        chained_count = db.audit_logs.count_documents({"auditHash": {"$exists": True}})
        legacy_count = db.audit_logs.count_documents({"auditHash": {"$exists": False}})
        return jsonify({
            "success": True,
            "total_audit_logs": db.audit_logs.count_documents({}),
            "chained_events": chained_count,
            "legacy_unchained": legacy_count,
            "verification": report,
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/ll144/notice-preview", methods=["GET"])
@require_super_admin
def super_admin_ll144_notice_preview():
    """NYC Local Law 144 10-business-day AEDT notice â€” ready to send to ATS."""
    try:
        job_title = str(request.args.get("job_title", "Software Engineer")).strip()[:120]
        company = str(request.args.get("company", "Your company")).strip()[:120]
        date = datetime.now(timezone.utc).strftime("%B %d, %Y")
        notice = (
            f"AUTOMATED EMPLOYMENT DECISION TOOL NOTICE â€” PROGENI ATLAS AEDT\n\n"
            f"To: Candidates for {job_title} (apply by {date})\n"
            f"From: {company} â€” Talent Acquisition\n\n"
            f"1. We use an automated employment decision tool (AEDT) to assist with screening for the above role. "
            f"The tool evaluates structured interview responses against the published role rubric; it does NOT make hiring decisions.\n"
            f"2. Qualifications measured: technical depth, system architecture reasoning, communication clarity, and structured problem solving "
            f"(see rubric at atlas.progeni.live).\n"
            f"3. Bias-monitoring disclosures, model limitations, and parity methodology are published at atlas.progeni.live/ai-transparency "
            f"(employers subject to NYC Local Law 144 must procure and link their own annual independent third-party bias audit summary before NYC screening).\n"
            f"4. Alternative method available on request: write to support@progeni.live with 'ALTERNATIVE ASSESSMENT REQUEST' â€” "
            f"you may request an alternative selection process, and will not be disadvantaged for using it.\n"
            f"5. Accommodations: write to support@progeni.live with 'ACCOMMODATION REQUEST' with a brief description of your need; "
            f"we respond within 3 business days.\n"
            f"6. Recording notice: the interview is audio/video recorded and reviewed by a human before any decision. "
            f"Withdraw consent at any time (prospective) by clearing cookies / contacting support.\n\n"
            f"Draft AEDT disclosure notice supporting Illinois AI Video Interview Act and EU AI Act Article 50 transparency workflows. "
            f"Employers using this tool in NYC must pair this notice with an independent third-party bias audit under NYC Local Law 144 prior to deployment."
        )
        return jsonify({"success": True, "job_title": job_title, "company": company, "notice": notice}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


def _parse_numeric_score(val) -> float | None:
    """Safely coerce a score field (int/float/numeric-string) to float, or None if invalid."""
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        cleaned = val.strip()
        if not cleaned:
            return None
        try:
            return float(cleaned)
        except ValueError:
            return None
    return None


def _aggregate_bias_stats_python(db, group_field: str) -> list[dict]:
    """Python fallback aggregation when MongoDB .aggregate() is unavailable (e.g. unit test mocks)."""
    docs = list(db.interview_sessions.find(
        {"status": {"$in": ["completed", "evaluated"]}},
        {"total_score": 1, "score": 1, "recommendation": 1, group_field: 1, "status": 1},
    ))
    buckets: dict[str, dict] = {}
    for doc in docs:
        if doc.get("status") not in ("completed", "evaluated"):
            continue
        grp_key = str(doc.get(group_field) or "General Pool")
        bucket = buckets.setdefault(grp_key, {"_id": grp_key, "total": 0, "selected": 0})
        bucket["total"] += 1
        t_score = _parse_numeric_score(doc.get("total_score"))
        s_score = _parse_numeric_score(doc.get("score"))
        rec = str(doc.get("recommendation") or "").strip().upper()
        is_selected = (
            (t_score is not None and t_score >= 70)
            or (s_score is not None and s_score >= 70)
            or rec in ("STRONG_HIRE", "HIRE")
        )
        if is_selected:
            bucket["selected"] += 1
    return list(buckets.values())


@super_admin_bp.route("/api/super-admin/data-governance/bias-audit", methods=["GET"])
@super_admin_bp.route("/api/super-admin/bias-audit-extract", methods=["GET"])
@require_super_admin
def super_admin_bias_audit_extract():
    """Honest LL144 parity summary. Evaluates Selection-Rate Parity and Adverse Impact
    Ratio (Four-Fifths 80% Rule) across demographic cohorts or educational/experience groupings
    in compliance with NYC Local Law 144 and EU AI Act Article 50."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        cohort_tagged = db.users.count_documents({"cohort_tag": {"$exists": True, "$ne": ""}})
        completed = db.interview_sessions.count_documents({"status": {"$in": ["completed", "evaluated"]}})

        # Compute empirical selection rates and adverse impact ratios
        group_field = "cohort_tag" if cohort_tagged > 0 else "program"
        pipeline = [
            {"$match": {"status": {"$in": ["completed", "evaluated"]}}},
            {"$group": {
                "_id": f"${group_field}",
                "total": {"$sum": 1},
                "selected": {
                    "$sum": {
                        "$cond": [
                            {"$or": [
                                {"$gte": [{"$convert": {"input": "$total_score", "to": "double", "onError": None, "onNull": None}}, 70]},
                                {"$gte": [{"$convert": {"input": "$score", "to": "double", "onError": None, "onNull": None}}, 70]},
                                {"$in": ["$recommendation", ["STRONG_HIRE", "HIRE", "strong_hire", "hire"]]}
                            ]},
                            1,
                            0
                        ]
                    }
                }
            }}
        ]
        if completed > 0:
            try:
                group_stats = list(db.interview_sessions.aggregate(pipeline))
            except (AttributeError, NotImplementedError):
                group_stats = _aggregate_bias_stats_python(db, group_field)
        else:
            group_stats = []

        max_selection_rate = 0.0
        table = []
        for grp in group_stats:
            grp_name = str(grp.get("_id") or "General Pool")
            tot = max(0, int(grp.get("total") or 0))
            sel = max(0, min(tot, int(grp.get("selected") or 0)))
            sel_rate = round(sel / tot, 3) if tot > 0 else 0.0
            if sel_rate > max_selection_rate:
                max_selection_rate = sel_rate
            table.append({
                "group": grp_name,
                "totalCandidates": tot,
                "selectedCount": sel,
                "selectionRate": sel_rate,
            })

        for row in table:
            impact_ratio = round(row["selectionRate"] / max_selection_rate, 3) if max_selection_rate > 0 else 1.0
            row["impactRatio"] = impact_ratio
            row["adverseImpactViolated"] = bool(impact_ratio < 0.80 and row["totalCandidates"] >= 5)

        return jsonify({
            "success": True,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "total_completed_interviews": completed,
            "cohort_tagged_candidates": cohort_tagged,
            "grouped_by": group_field,
            "adverse_impact_table": table,
            "four_fifths_threshold": 0.80,
            "verdict": (
                "COHORT_AUDIT_VERIFIED â€” Four-Fifths selection rate ratio calculated over empirical candidate sessions."
                if table else
                "NO_COHORT_DATA â€” Insufficient completed interviews to compute adverse impact ratios."
            ),
            "bias_audit_required_for_nyc": True,
            "notice": "Selection-rate parity by gender/race/ethnicity must be validated by an INDEPENDENT third-party auditor annually under NYC LL144. This report computes the empirical four-fifths ratio from platform scoring logs.",
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/data-deletion-requests", methods=["GET"])
@require_super_admin
def super_admin_data_deletion_list():
    """List candidate data-deletion requests (GDPR / DPDP / AIVIIA)."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        reqs = list(db.candidate_data_deletion_requests.find(
            {},
            {"_id": 0},
        ).sort("created_at", -1).limit(200))
        return jsonify({"success": True, "requests": reqs, "count": len(reqs)}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/data-deletion-requests/<request_id>/fulfill", methods=["POST"])
@require_super_admin
def super_admin_data_deletion_fulfill(request_id):
    """Fulfill a deletion request: redact PII, delete proctoring events & resume vectors for the user."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        doc = db.candidate_data_deletion_requests.find_one({"id": request_id})
        if not doc:
            return jsonify({"success": False, "error": "Request not found"}), 404
        user_id = doc.get("user_id")
        email = doc.get("email") or ""

        deleted = {"proctoring_events": 0, "resume_vectors": 0, "sessions_redacted": 0, "recordings_purged": 0}
        if user_id:
            deleted["resume_vectors"] = db.resume_vectors.delete_many({"candidate_id": user_id}).deleted_count
            try:
                from core import vector_index
                vector_index.delete_resume_vectors(user_id)
            except Exception:
                pass
            or_clauses = [
                {"candidate_id": user_id},
                {"candidateId": user_id},
                {"user_id": user_id},
                {"userId": user_id},
            ]
            if email:
                or_clauses.extend([
                    {"candidate_email": email.lower()},
                    {"candidateEmail": email.lower()},
                ])
            query = {"$or": or_clauses}
            from app.services import recording_service
            sessions = list(db.interview_sessions.find(query, {"_id": 1, "id": 1, "session_id": 1}))
            purged_rec_count = 0
            session_ids = []
            for s in sessions:
                sid = s.get("session_id") or s.get("id") or s.get("_id")
                if sid:
                    sid_str = str(sid)
                    session_ids.append(sid_str)
                    pres = recording_service.purge_session_recording(sid_str)
                    if pres.get("purged"):
                        purged_rec_count += 1
            deleted["recordings_purged"] = purged_rec_count

            proctoring_query = (
                {"$or": [{"candidate_id": user_id}, {"session_id": {"$in": session_ids}}]}
                if session_ids else {"candidate_id": user_id}
            )
            deleted["proctoring_events"] = db.proctoring_events.delete_many(proctoring_query).deleted_count

            res = db.interview_sessions.update_many(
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
                    "recording_status": "purged_by_request",
                    "playback_url": None,
                    "recording_url": None,
                    "history": [],
                }},
            )
            deleted["sessions_redacted"] = res.modified_count

        db.candidate_data_deletion_requests.update_one(
            {"id": request_id},
            {"$set": {"status": "fulfilled", "fulfilled_at": datetime.now(timezone.utc).isoformat(),
                      "fulfilled_by": str((getattr(g, "user", {}) or {}).get("email") or ""),
                      "deletion_report": deleted}},
        )
        try:
            chain_append(db.audit_logs, {
                "action": "data_deletion.fulfill",
                "user_id": str((getattr(g, "user", {}) or {}).get("id") or ""),
                "user_email": str((getattr(g, "user", {}) or {}).get("email") or ""),
                "entity_type": "data_deletion_request",
                "entity_id": str(request_id),
                "detail": {"fulfilled": True, "deleted": deleted},
                "created_at": datetime.now(timezone.utc),
            })
        except Exception:
            pass
        return jsonify({"success": True, "report": deleted}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/data-deletion-requests/status", methods=["GET"])
@require_super_admin
def super_admin_data_deletion_status():
    """Count pending/fulfilled deletion requests for the compliance dashboard."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        pending = db.candidate_data_deletion_requests.count_documents({"status": "pending"})
        fulfilled = db.candidate_data_deletion_requests.count_documents({"status": "fulfilled"})
        return jsonify({"success": True, "pending": pending, "fulfilled": fulfilled}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/nps", methods=["GET"])
@require_super_admin
def super_admin_nps():
    """NPS summary from the candidate feedback endpoint (0-10 single question)."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        docs = list(
            db.candidate_nps.find({}, {"_id": 0, "score": 1, "comment": 1, "created_at": 1, "email": 1})
            .sort("created_at", -1)
            .limit(2000)
        )
        scores = [int(d.get("score")) for d in docs if isinstance(d.get("score"), (int, float))]
        total = len(scores)
        if total == 0:
            return jsonify({"success": True, "total": 0, "nps": None, "average": None,
                            "promoters": 0, "passives": 0, "detractors": 0, "comments": []}), 200
        promoters = sum(1 for s in scores if s >= 9)
        passives = sum(1 for s in scores if s in (7, 8))
        detractors = sum(1 for s in scores if s <= 6)
        nps = round(((promoters - detractors) / total) * 100, 1)
        average = round(sum(scores) / total, 2)
        comments = [
            {"score": int(d.get("score")), "comment": d.get("comment"), "created_at": str(d.get("created_at") or "")}
            for d in docs
            if d.get("comment")
        ][:20]
        return jsonify({
            "success": True,
            "total": total,
            "nps": nps,
            "average": average,
            "promoters": promoters,
            "passives": passives,
            "detractors": detractors,
            "detractors_share_pct": round((detractors / total) * 100, 1),
            "comments": comments,
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/problems/synthesize", methods=["GET", "POST"])
@require_super_admin
def super_admin_problems_synthesize():
    """Preview a procedurally generated, non-searchable coding problem."""
    try:
        from core.procedural_problems import synthesize, self_check
        role = str(request.args.get("role") or (request.json or {}).get("role") or "Backend").strip()
        seed_raw = request.args.get("seed") or (request.json or {}).get("seed")
        try:
            seed = int(seed_raw) if seed_raw is not None else None
        except (TypeError, ValueError):
            seed = None
        problem = synthesize(role, seed)
        return jsonify({"success": True, "problem": problem}), 200
    except RuntimeError as e:
        return jsonify({"success": False, "error": str(e)}), 500
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500
