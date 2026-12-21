from __future__ import annotations

import os
import uuid
import re
import secrets
import time
import traceback
from datetime import datetime, timezone, timedelta

import pymongo
from bson import ObjectId
from flask import request, jsonify, g, make_response

from core.http_utils import generic_500
from core.db import get_mongo_db, check_mongo_connection, check_qdrant_connection
from core.audit_chain import chain_append
from core.admin_utils import active_super_admin_count, audit_admin, match_id, match_user
from core.approvals import require_approval
from core.impersonation import create_impersonation_code
from core.permissions import (
    ALL_PERMISSIONS, registry_payload, role_permissions_snapshot, invalidate_role_cache,
    user_overrides, effective_permissions,
)
from core.security import (
    _authenticate_request, resolve_user, require_auth, require_super_admin, require_support_reason,
    hash_password, generate_otp_code, hash_otp,
    send_otp_email_smtp, OTP_TTL_SEC,
)
from core.catalog import (
    _catalog_rows, _catalog_collection, _normalize_catalog_payload,
    _catalog_string_list, _catalog_id, _ensure_catalog_seeded,
    DRILL_CATALOG_COLLECTION, SKILL_CATALOG_COLLECTION, DRILL_CATALOG,
)
from routes.super_admin.blueprint import super_admin_bp
from routes.super_admin.billing import _normalize_billing_account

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
        org_docs: list[dict] = []
        total_orgs = 0
        candidates_count = 0
        recruiters_count = 0
        total_interviews = 0
        completed_interviews = 0
        cand_by_org: dict[str, int] = {}
        sess_by_org: dict[str, dict[str, int]] = {}

        if db is not None:
            org_facets = list(db.organizations.aggregate([
                {"$facet": {
                    "items": [
                        {"$project": {"_id": 1, "id": 1, "name": 1}},
                        {"$limit": 500},
                    ],
                    "count": [{"$count": "total"}],
                }}
            ]))
            if org_facets:
                facet = org_facets[0] or {}
                org_docs = list(facet.get("items") or [])
                cnt_list = facet.get("count") or []
                total_orgs = int((cnt_list[0] or {}).get("total") or len(org_docs)) if cnt_list else len(org_docs)

            user_facets = list(db.users.aggregate([
                {"$project": {"org_id": {"$ifNull": ["$org_id", ""]}, "role": {"$toLower": {"$ifNull": ["$role", ""]}}}},
                {"$facet": {
                    "totals": [
                        {"$group": {"_id": "$role", "count": {"$sum": 1}}},
                    ],
                    "by_org_candidates": [
                        {"$match": {"role": "candidate", "org_id": {"$ne": ""}}},
                        {"$group": {"_id": "$org_id", "count": {"$sum": 1}}},
                    ],
                }},
            ]))
            if user_facets:
                uf = user_facets[0] or {}
                for row in uf.get("totals") or []:
                    role = str(row.get("_id") or "")
                    cnt = int(row.get("count") or 0)
                    if role == "candidate":
                        candidates_count += cnt
                    elif role in ("recruiter", "hr"):
                        recruiters_count += cnt
                for row in uf.get("by_org_candidates") or []:
                    oid = str(row.get("_id") or "")
                    if oid:
                        cand_by_org[oid] = int(row.get("count") or 0)

            sess_facets = list(db.interview_sessions.aggregate([
                {"$project": {"org_id": {"$ifNull": ["$org_id", ""]}, "status": {"$toLower": {"$ifNull": ["$status", ""]}}}},
                {"$facet": {
                    "totals": [
                        {"$group": {
                            "_id": None,
                            "total": {"$sum": 1},
                            "completed": {"$sum": {"$cond": [{"$in": ["$status", ["completed", "evaluated"]]}, 1, 0]}},
                        }},
                    ],
                    "by_org": [
                        {"$match": {"org_id": {"$ne": ""}}},
                        {"$group": {
                            "_id": "$org_id",
                            "total": {"$sum": 1},
                            "completed": {"$sum": {"$cond": [{"$in": ["$status", ["completed", "evaluated"]]}, 1, 0]}},
                        }},
                    ],
                }},
            ]))
            if sess_facets:
                sf = sess_facets[0] or {}
                tot_rows = sf.get("totals") or []
                if tot_rows:
                    total_interviews = int((tot_rows[0] or {}).get("total") or 0)
                    completed_interviews = int((tot_rows[0] or {}).get("completed") or 0)
                for row in sf.get("by_org") or []:
                    oid = str(row.get("_id") or "")
                    if oid:
                        sess_by_org[oid] = {
                            "total": int(row.get("total") or 0),
                            "completed": int(row.get("completed") or 0),
                        }

        org_items = []
        for org in org_docs:
            org_id = str(org.get("id") or org.get("_id"))
            sb = sess_by_org.get(org_id) or {"total": 0, "completed": 0}
            org_items.append({
                "id": org_id,
                "name": org.get("name", "Unnamed Org"),
                "candidates": cand_by_org.get(org_id, 0),
                "interviews": sb["total"],
                "completed": sb["completed"],
                "completionRate": round((sb["completed"] / sb["total"] * 100), 1) if sb["total"] else 0,
            })

        mongo_health = check_mongo_connection()
        db_ok = mongo_health.get("status") in ("connected", "ok", "disabled")
        return jsonify({
            "success": True,
            "stats": {
                "organizations": total_orgs,
                "candidates": candidates_count,
                "interviews": total_interviews,
                "completedInterviews": completed_interviews,
                "recruiters": recruiters_count,
            },
            "organizations": org_items,
            "platformHealth": {
                "database": "operational" if db_ok else "degraded",
                "api": "operational",
            },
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
        # Provider integrations (Redis, agent runtime, email, WhatsApp, LLM,
        # STT, TTS, sandbox) - presence only, never secret values.
        try:
            from core.provider_health import collect_provider_health

            services.extend(collect_provider_health())
        except Exception:  # noqa: BLE001
            traceback.print_exc()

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

        # GET — query/paginate in MongoDB and aggregate counts only for returned orgs
        q = request.args.get("q", "").strip().lower()
        status_filter = request.args.get("status", "all").strip().lower()
        limit = max(1, min(200, int(request.args.get("limit", 50))))

        org_filter: dict = {}
        if status_filter != "all":
            org_filter["status"] = {"$regex": f"^{re.escape(status_filter)}$", "$options": "i"}
        if q:
            org_filter["name"] = {"$regex": re.escape(q), "$options": "i"}

        total_orgs = db.organizations.count_documents(org_filter) if db is not None else 0
        org_docs = list(db.organizations.find(org_filter).limit(limit)) if db is not None else []
        if not org_docs and not org_filter and db is not None and total_orgs == 0:
            default_org = {
                "id": "org-progeni-atlas-hq",
                "name": "Progeni Atlas Enterprise HQ",
                "slug": "progeni-atlas-hq",
                "tier": "enterprise",
                "status": "active",
                "company_size": "500+",
                "billing_email": "billing@progeni.atlas",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "updated_at": datetime.now(timezone.utc).isoformat(),
            }
            db.organizations.insert_one(default_org)
            org_docs = [default_org]
            total_orgs = 1

        org_ids = [str(o.get("id") or o.get("_id")) for o in org_docs]
        cand_counts: dict[str, int] = {}
        sess_counts: dict[str, int] = {}
        if db is not None and org_ids:
            for row in db.users.aggregate([
                {"$match": {"org_id": {"$in": org_ids}}},
                {"$group": {"_id": "$org_id", "count": {"$sum": 1}}},
            ]):
                cand_counts[str(row.get("_id"))] = int(row.get("count") or 0)
            for row in db.interview_sessions.aggregate([
                {"$match": {"org_id": {"$in": org_ids}}},
                {"$group": {"_id": "$org_id", "count": {"$sum": 1}}},
            ]):
                sess_counts[str(row.get("_id"))] = int(row.get("count") or 0)

        items = []
        for org in org_docs:
            org_id = str(org.get("id") or org.get("_id"))
            org_status = str(org.get("status", "active")).lower()
            org_name = org.get("name", "Unnamed")
            items.append({
                "id": org_id,
                "name": org_name,
                "slug": org.get("slug") or org_name.lower().replace(" ", "-"),
                "tier": str(org.get("tier", "growth")).title(),
                "status": org_status,
                "companySize": org.get("company_size") or "50-200",
                "billingEmail": org.get("billing_email") or "",
                "candidateCount": cand_counts.get(org_id, 0),
                "interviewCount": sess_counts.get(org_id, 0),
                "createdAt": org.get("created_at") or datetime.now(timezone.utc).isoformat(),
            })

        return jsonify({
            "success": True,
            "items": items,
            "total": total_orgs,
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/organizations/<org_id>", methods=["GET"])
@require_super_admin
def super_admin_organization_detail(org_id):
    try:
        db = get_mongo_db()
        org = db.organizations.find_one(match_id(org_id)) if db is not None else None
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
        user_proj = {"_id": 1, "id": 1, "email": 1, "full_name": 1, "name": 1, "role": 1, "status": 1, "created_at": 1}
        sess_proj = {"_id": 1, "id": 1, "candidate_name": 1, "candidate_email": 1, "job_title": 1, "role_title": 1, "status": 1, "total_score": 1, "created_at": 1}
        job_proj = {"_id": 1, "id": 1, "title": 1, "role_title": 1, "department": 1, "status": 1, "created_at": 1}
        user_docs = list(db.users.find({"org_id": actual_org_id}, user_proj).limit(500)) if db is not None else []
        session_docs = list(db.interview_sessions.find({"org_id": actual_org_id}, sess_proj).sort("created_at", -1).limit(500)) if db is not None else []
        job_docs = list(db.recruiter_jobs.find({"$or": [{"org_id": actual_org_id}, {"company_name": org.get("name")}]}, job_proj).limit(200)) if db is not None else []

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


ORG_EDITABLE_FIELDS = {
    "name": "name",
    "slug": "slug",
    "tier": "tier",
    "billingEmail": "billing_email",
    "billing_email": "billing_email",
    "companySize": "company_size",
    "company_size": "company_size",
    "website": "website",
}


@super_admin_bp.route("/api/super-admin/organizations/<org_id>", methods=["PATCH", "DELETE"])
@require_super_admin
@require_approval("organization.modify")
def super_admin_modify_organization(org_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        org = db.organizations.find_one(match_id(org_id))
        if not org:
            return jsonify({"success": False, "error": "Organization not found"}), 404

        if request.method == "DELETE":
            org_ref = str(org.get("id") or org.get("_id"))
            has_users = db.users.count_documents({"$or": [{"org_id": org_ref}, {"orgId": org_ref}]}) > 0
            has_sessions = db.interview_sessions.count_documents({"$or": [{"org_id": org_ref}, {"orgId": org_ref}]}) > 0
            if has_users or has_sessions:
                return jsonify({
                    "success": False,
                    "error": "Organization still has users or interviews. Suspend/archive it instead of deleting.",
                }), 409
            db.organizations.delete_one({"_id": org["_id"]})
            audit_admin(db, "organization.deleted", "organization", org_ref, {"name": org.get("name")})
            return jsonify({"success": True, "message": "Organization deleted."}), 200

        data = request.get_json() or {}
        updates = {}
        for key, value in data.items():
            field = ORG_EDITABLE_FIELDS.get(key)
            if field is not None and value is not None:
                updates[field] = str(value).strip()
        if not updates:
            return jsonify({"success": False, "error": f"No editable fields supplied. Allowed: {sorted(set(ORG_EDITABLE_FIELDS))}"}), 400
        if "name" in updates and not updates["name"]:
            return jsonify({"success": False, "error": "Organization name cannot be empty"}), 400

        updates["updated_at"] = datetime.now(timezone.utc).isoformat()
        db.organizations.update_one({"_id": org["_id"]}, {"$set": updates})
        audit_admin(db, "organization.updated", "organization", str(org.get("id") or org.get("_id")), {"fields": sorted(k for k in updates if k != "updated_at")})
        return jsonify({"success": True, "message": "Organization updated.", "updates": {k: v for k, v in updates.items() if k != "updated_at"}}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


ORG_STATUSES = {"active", "suspended", "archived"}


@super_admin_bp.route("/api/super-admin/organizations/<org_id>/status", methods=["PATCH"])
@require_super_admin
def super_admin_update_org_status(org_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        data = request.get_json() or {}
        new_status = str(data.get("status", "")).strip().lower()
        if new_status not in ORG_STATUSES:
            return jsonify({"success": False, "error": f"Invalid status. Allowed: {sorted(ORG_STATUSES)}"}), 400
        result = db.organizations.update_one(
            match_id(org_id),
            {"$set": {"status": new_status, "updated_at": datetime.now(timezone.utc).isoformat()}}
        )
        if result.matched_count == 0:
            return jsonify({"success": False, "error": "Organization not found"}), 404
        audit_admin(db, f"organization.{new_status}", "organization", org_id, {"status": new_status}, org_id=org_id)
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
                    match_id(org_id),
                    {"$set": update_fields}
                )
                audit_admin(db, "organization.free_quota_updated", "organization", org_id, {"override": data}, org_id=org_id)
            return jsonify({"success": True, "message": "Organization free quota override updated successfully"}), 200

        org = db.organizations.find_one(match_id(org_id)) if db is not None else {}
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
        limit = max(1, min(1000, int(request.args.get("limit", 500))))
        role_filter = request.args.get("role", "all").strip().lower()
        search = (request.args.get("search") or request.args.get("q") or "").strip().lower()

        user_query: dict = {}
        if role_filter != "all":
            user_query["role"] = {"$regex": f"^{re.escape(role_filter)}$", "$options": "i"}
        if search:
            user_query["$or"] = [
                {"email": {"$regex": re.escape(search), "$options": "i"}},
                {"full_name": {"$regex": re.escape(search), "$options": "i"}},
                {"name": {"$regex": re.escape(search), "$options": "i"}},
            ]
        user_proj = {"_id": 1, "id": 1, "email": 1, "full_name": 1, "name": 1, "role": 1, "status": 1, "org_id": 1, "created_at": 1}
        user_docs = list(db.users.find(user_query, user_proj).limit(limit)) if db is not None else []
        total_matching = db.users.count_documents(user_query) if db is not None else 0
        org_ids = {str(u.get("org_id")) for u in user_docs if u.get("org_id")}
        org_docs = (
            {
                str(o.get("id") or o.get("_id")): o.get("name")
                for o in db.organizations.find({"$or": [{"id": {"$in": list(org_ids)}}, {"_id": {"$in": list(org_ids)}}]}, {"_id": 1, "id": 1, "name": 1})
            }
            if db is not None and org_ids
            else {}
        )

        users_list = []
        for u in user_docs:
            uid = str(u.get("id") or u.get("_id"))
            role = str(u.get("role", "candidate")).lower()
            email = u.get("email", "")
            name = u.get("full_name") or u.get("name") or "User"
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
            "users": users_list,
            "items": users_list,
            "total": total_matching
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


ASSIGNABLE_ROLES = {"candidate", "recruiter", "super_admin", "admin", "org_admin", "hr", "employer", "hiring_manager"}
USER_STATUSES = {"active", "suspended", "disabled", "inactive"}


@super_admin_bp.route("/api/super-admin/users/<user_id>/role", methods=["PATCH"])
@require_super_admin
@require_approval("user.role_change")
def super_admin_update_user_role(user_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        data = request.get_json() or {}
        new_role = str(data.get("role", "")).strip().lower()
        if new_role not in ASSIGNABLE_ROLES:
            return jsonify({"success": False, "error": f"Invalid role. Allowed: {sorted(ASSIGNABLE_ROLES)}"}), 400

        target = db.users.find_one(match_user(user_id))
        if not target:
            return jsonify({"success": False, "error": "User not found"}), 404

        actor = getattr(g, "user", None) or {}
        target_id = str(target.get("id") or target.get("_id"))
        actor_id = str(actor.get("id") or actor.get("_id") or "")
        if target_id and target_id == actor_id:
            return jsonify({"success": False, "error": "You cannot change your own role"}), 400

        old_role = str(target.get("role", "")).lower()
        if old_role == "super_admin" and new_role != "super_admin":
            if active_super_admin_count(db, exclude_user_ids={target_id}) == 0:
                return jsonify({"success": False, "error": "Cannot demote the last active super admin (platform lockout)"}), 409

        db.users.update_one(
            {"_id": target["_id"]},
            {"$set": {"role": new_role, "updated_at": datetime.now(timezone.utc).isoformat()}}
        )
        audit_admin(db, "user.role_changed", "user", target_id, {"from": old_role, "to": new_role})
        return jsonify({"success": True, "role": new_role}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/users/<user_id>/status", methods=["PATCH"])
@require_super_admin
@require_approval("user.status_change")
def super_admin_update_user_status(user_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        data = request.get_json() or {}
        new_status = str(data.get("status", "")).strip().lower()
        if new_status not in USER_STATUSES:
            return jsonify({"success": False, "error": f"Invalid status. Allowed: {sorted(USER_STATUSES)}"}), 400

        target = db.users.find_one(match_user(user_id))
        if not target:
            return jsonify({"success": False, "error": "User not found"}), 404

        actor = getattr(g, "user", None) or {}
        target_id = str(target.get("id") or target.get("_id"))
        actor_id = str(actor.get("id") or actor.get("_id") or "")
        if target_id and target_id == actor_id:
            return jsonify({"success": False, "error": "You cannot change your own account status"}), 400

        old_status = str(target.get("status", "")).lower()
        if old_status in ("active", "1", "true") and new_status != "active":
            if str(target.get("role", "")).lower() == "super_admin" and active_super_admin_count(db, exclude_user_ids={target_id}) == 0:
                return jsonify({"success": False, "error": "Cannot suspend the last active super admin (platform lockout)"}), 409

        db.users.update_one(
            {"_id": target["_id"]},
            {"$set": {"status": new_status, "updated_at": datetime.now(timezone.utc).isoformat()}}
        )
        audit_admin(db, "user.status_changed", "user", target_id, {"from": old_status, "to": new_status})
        return jsonify({"success": True, "status": new_status}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


def _revoke_user_sessions(db, target: dict) -> int:
    """Invalidate every access JWT and refresh token for a user."""
    target_id = str(target.get("id") or target.get("_id"))
    new_version = int(target.get("token_version") or 1) + 1
    db.users.update_one(
        {"_id": target["_id"]},
        {"$set": {"token_version": new_version, "updated_at": datetime.now(timezone.utc).isoformat()}},
    )
    db.refresh_tokens.delete_many({"user_id": {"$in": [target_id, str(target.get("_id"))]}})
    return new_version


def _send_password_reset_otp(db, email: str) -> tuple[bool, str | None]:
    """Issue the same OTP the self-service forgot-password flow uses."""
    otp_code = generate_otp_code()
    now = datetime.now(timezone.utc)
    db.email_otps.delete_many({"email": email, "purpose": "FORGOT_PASSWORD"})
    db.email_otps.insert_one({
        "id": str(uuid.uuid4()),
        "email": email,
        "otp_hash": hash_otp(otp_code),
        "purpose": "FORGOT_PASSWORD",
        "expires_at": now + timedelta(seconds=OTP_TTL_SEC),
        "attempts_count": 0,
        "created_at": now,
    })
    return send_otp_email_smtp(email, otp_code, "FORGOT_PASSWORD")


@super_admin_bp.route("/api/super-admin/users", methods=["POST"])
@require_super_admin
def super_admin_create_user():
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        data = request.get_json() or {}
        email = str(data.get("email") or "").strip().lower()
        full_name = str(data.get("fullName") or data.get("full_name") or "").strip()
        role = str(data.get("role") or "candidate").strip().lower()
        org_id = str(data.get("orgId") or data.get("org_id") or "").strip() or None

        if not email or "@" not in email:
            return jsonify({"success": False, "error": "A valid email is required"}), 400
        if not full_name:
            return jsonify({"success": False, "error": "fullName is required"}), 400
        if role not in ASSIGNABLE_ROLES:
            return jsonify({"success": False, "error": f"Invalid role. Allowed: {sorted(ASSIGNABLE_ROLES)}"}), 400
        if db.users.find_one({"email": email}):
            return jsonify({"success": False, "error": "A user with this email already exists"}), 409

        now_iso = datetime.now(timezone.utc).isoformat()
        user_doc = {
            "id": str(uuid.uuid4()),
            "email": email,
            "full_name": full_name,
            "role": role,
            "status": "active",
            "org_id": org_id,
            # The console never sets or reveals passwords: the account starts
            # with an unusable random credential and the owner gets the
            # standard reset OTP by email.
            "password_hash": hash_password(secrets.token_urlsafe(32)),
            "is_email_verified": True,
            "token_version": 1,
            "created_at": now_iso,
            "updated_at": now_iso,
        }
        db.users.insert_one(user_doc)
        email_sent, email_err = _send_password_reset_otp(db, email)
        audit_admin(db, "user.created", "user", user_doc["id"], {"email": email, "role": role, "orgId": org_id, "resetEmailSent": bool(email_sent)})
        return jsonify({
            "success": True,
            "message": f"User {email} created." + (" Password setup email sent." if email_sent else " Password setup email could NOT be sent."),
            "user": {"id": user_doc["id"], "email": email, "fullName": full_name, "role": role, "status": "active", "orgId": org_id},
            "resetEmailSent": bool(email_sent),
            "resetEmailError": None if email_sent else (email_err or "email transport not configured"),
        }), 201
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/users/<user_id>/send-password-reset", methods=["POST"])
@require_super_admin
def super_admin_send_password_reset(user_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        target = db.users.find_one(match_user(user_id))
        if not target:
            return jsonify({"success": False, "error": "User not found"}), 404
        email = str(target.get("email") or "").strip().lower()
        if not email:
            return jsonify({"success": False, "error": "User has no email address"}), 400

        email_sent, email_err = _send_password_reset_otp(db, email)
        target_id = str(target.get("id") or target.get("_id"))
        audit_admin(db, "user.password_reset_requested", "user", target_id, {"emailSent": bool(email_sent)})
        if not email_sent:
            return jsonify({"success": False, "error": f"Reset email could not be sent: {email_err or 'email transport not configured'}"}), 502
        return jsonify({"success": True, "message": f"Password reset code sent to {email}."}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/users/<user_id>/revoke-sessions", methods=["POST"])
@require_super_admin
def super_admin_revoke_user_sessions(user_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        target = db.users.find_one(match_user(user_id))
        if not target:
            return jsonify({"success": False, "error": "User not found"}), 404
        new_version = _revoke_user_sessions(db, target)
        target_id = str(target.get("id") or target.get("_id"))
        audit_admin(db, "user.sessions_revoked", "user", target_id, {"tokenVersion": new_version})
        return jsonify({"success": True, "message": "All sessions revoked.", "tokenVersion": new_version}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/users/<user_id>", methods=["DELETE"])
@require_super_admin
@require_approval("user.delete")
def super_admin_delete_user(user_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        target = db.users.find_one(match_user(user_id))
        if not target:
            return jsonify({"success": False, "error": "User not found"}), 404

        actor = getattr(g, "user", None) or {}
        target_id = str(target.get("id") or target.get("_id"))
        if target_id and target_id == str(actor.get("id") or actor.get("_id") or ""):
            return jsonify({"success": False, "error": "You cannot delete your own account"}), 400
        if str(target.get("role", "")).lower() == "super_admin" and active_super_admin_count(db, exclude_user_ids={target_id}) == 0:
            return jsonify({"success": False, "error": "Cannot delete the last active super admin (platform lockout)"}), 409

        new_version = _revoke_user_sessions(db, target)
        db.users.update_one(
            {"_id": target["_id"]},
            {"$set": {"status": "deleted", "deleted_at": datetime.now(timezone.utc).isoformat()}},
        )
        audit_admin(db, "user.deleted", "user", target_id, {"email": target.get("email"), "tokenVersion": new_version})
        return jsonify({"success": True, "message": "User account deleted and sessions revoked."}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/users/<user_id>/permissions", methods=["GET", "PUT"])
@require_super_admin
@require_approval("user.permissions_change")
def super_admin_user_permissions(user_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        target = db.users.find_one(match_user(user_id))
        if not target:
            return jsonify({"success": False, "error": "User not found"}), 404
        target_id = str(target.get("id") or target.get("_id"))

        if request.method == "GET":
            overrides = user_overrides(db, target)
            return jsonify({
                "success": True,
                "user": {"id": target_id, "email": target.get("email"), "role": str(target.get("role") or "").lower()},
                "registry": registry_payload(),
                "effective": sorted(effective_permissions(db, target)),
                "grants": sorted(overrides["grants"]),
                "denies": sorted(overrides["denies"]),
            }), 200

        data = request.get_json() or {}
        grants = {str(p) for p in (data.get("grants") or [])}
        denies = {str(p) for p in (data.get("denies") or [])}
        invalid = (grants | denies) - ALL_PERMISSIONS
        if invalid:
            return jsonify({"success": False, "error": f"Unknown permissions: {sorted(invalid)}"}), 400
        overlap = grants & denies
        if overlap:
            return jsonify({"success": False, "error": f"Permissions cannot be both granted and denied: {sorted(overlap)}"}), 400

        actor = getattr(g, "user", None) or {}
        actor_id = str(actor.get("id") or actor.get("_id") or "")
        if target_id == actor_id:
            return jsonify({"success": False, "error": "You cannot change your own permissions"}), 400
        if denies and str(target.get("role", "")).lower() == "super_admin":
            if active_super_admin_count(db, exclude_user_ids={target_id}) == 0:
                return jsonify({"success": False, "error": "Cannot restrict the last active super admin"}), 409

        db.user_permission_overrides.update_one(
            {"user_id": target_id},
            {"$set": {
                "user_id": target_id,
                "grants": sorted(grants),
                "denies": sorted(denies),
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "updated_by": actor_id,
            }},
            upsert=True,
        )
        invalidate_role_cache()
        audit_admin(db, "user.permissions_changed", "user", target_id, {"grants": sorted(grants), "denies": sorted(denies)})
        return jsonify({
            "success": True,
            "message": "Permission overrides saved.",
            "grants": sorted(grants),
            "denies": sorted(denies),
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


EDITABLE_ROLES = {"admin", "org_admin", "hr", "recruiter", "candidate", "employer", "hiring_manager"}


@super_admin_bp.route("/api/super-admin/role-permissions", methods=["GET"])
@require_super_admin
def super_admin_role_permissions_list():
    try:
        db = get_mongo_db()
        return jsonify({
            "success": True,
            "roles": role_permissions_snapshot(db),
            "registry": registry_payload(),
            "editableRoles": sorted(EDITABLE_ROLES),
            "note": "super_admin always holds the full registry and cannot be edited.",
        }), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/role-permissions/<role>", methods=["PUT"])
@require_super_admin
@require_approval("role.permissions_change")
def super_admin_role_permissions_update(role):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        role = str(role or "").strip().lower()
        if role not in EDITABLE_ROLES:
            return jsonify({"success": False, "error": f"Role is not editable. Allowed: {sorted(EDITABLE_ROLES)}"}), 400

        data = request.get_json() or {}
        perms = {str(p) for p in (data.get("permissions") or [])}
        invalid = perms - ALL_PERMISSIONS
        if invalid:
            return jsonify({"success": False, "error": f"Unknown permissions: {sorted(invalid)}"}), 400

        actor = getattr(g, "user", None) or {}
        db.role_permissions.update_one(
            {"role": role},
            {"$set": {
                "role": role,
                "permissions": sorted(perms),
                "updated_at": datetime.now(timezone.utc).isoformat(),
                "updated_by": str(actor.get("id") or actor.get("_id") or ""),
            }},
            upsert=True,
        )
        invalidate_role_cache()
        audit_admin(db, "role.permissions_changed", "role", role, {"permissions": sorted(perms)})
        return jsonify({"success": True, "message": f"Permissions saved for role {role}.", "permissions": sorted(perms)}), 200
    except Exception as e:
        return jsonify({"success": False, "error": generic_500(e)}), 500


@super_admin_bp.route("/api/super-admin/users/<user_id>/impersonate", methods=["POST"])
@require_super_admin
@require_support_reason
def super_admin_start_impersonation(user_id):
    """Mint a one-time, read-only impersonation link for support sessions."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        target = db.users.find_one(match_user(user_id))
        if not target:
            return jsonify({"success": False, "error": "User not found"}), 404
        if str(target.get("role", "")).lower() == "super_admin":
            return jsonify({"success": False, "error": "Super admin accounts cannot be impersonated"}), 403
        if str(target.get("status", "")).lower() not in ("active", "1", "true"):
            return jsonify({"success": False, "error": "Target account is not active"}), 400

        actor = getattr(g, "user", None) or {}
        code = create_impersonation_code(db, actor, target)
        base = (
            os.environ.get("USERS_APP_URL")
            or os.environ.get("NEXT_PUBLIC_USERS_APP_URL")
            or "http://localhost:3000"
        ).rstrip("/")
        audit_admin(db, "impersonation.code_issued", "user", str(target.get("id") or target.get("_id")), {
            "target_email": target.get("email"),
        })
        return jsonify({
            "success": True,
            "url": f"{base}/auth/impersonate?code={code}",
            "expiresInSec": 120,
            "message": f"Read-only impersonation link for {target.get('email')} created.",
        }), 200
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
            match_user(user_id),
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
                    match_user(user_id),
                    {"$set": update_fields}
                )
            return jsonify({"success": True, "message": "User free quota override saved"}), 200

        u = db.users.find_one(match_user(user_id)) if db is not None else {}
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
            s = db.interview_sessions.find_one(match_id(target_id, "id", "_id", "session_id")) if db is not None else None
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
        limit = max(1, min(200, int(request.args.get("limit", 50))))
        page = max(1, int(request.args.get("page", 1)))
        start_idx = (page - 1) * limit

        completed_count = 0
        in_progress_count = 0
        scheduled_count = 0
        cancelled_count = 0
        total_all = 0
        total_filtered = 0
        sessions = []

        if db is not None:
            for row in db.interview_sessions.aggregate([
                {"$group": {"_id": {"$toLower": {"$ifNull": ["$status", "scheduled"]}}, "count": {"$sum": 1}}}
            ]):
                st = str(row.get("_id") or "scheduled")
                cnt = int(row.get("count") or 0)
                total_all += cnt
                if st in ("completed", "evaluated"):
                    completed_count += cnt
                elif st in ("in_progress", "live"):
                    in_progress_count += cnt
                elif st in ("cancelled", "abandoned"):
                    cancelled_count += cnt
                else:
                    scheduled_count += cnt

            query_filter: dict = {}
            if status_filter != "all":
                query_filter["status"] = {"$regex": f"^{re.escape(status_filter)}$", "$options": "i"}
            if q:
                rx = {"$regex": re.escape(q), "$options": "i"}
                query_filter["$or"] = [
                    {"job_title": rx},
                    {"role_title": rx},
                    {"target_position": rx},
                    {"candidate_name": rx},
                    {"candidate_email": rx},
                ]

            total_filtered = db.interview_sessions.count_documents(query_filter)
            projection = {
                "id": 1, "org_id": 1, "candidate_id": 1, "candidate_name": 1, "candidate_email": 1,
                "recruiter_id": 1, "status": 1, "session_type": 1, "mode": 1, "duration_minutes": 1,
                "job_title": 1, "role_title": 1, "target_position": 1, "company_name": 1,
                "total_score": 1, "final_recommendation": 1, "proctoring_violations": 1,
                "created_at": 1, "started_at": 1, "ended_at": 1, "finished_at": 1,
            }
            sessions = list(
                db.interview_sessions.find(query_filter, projection)
                .sort("created_at", -1)
                .skip(start_idx)
                .limit(limit)
            )

        items = []
        for s in sessions:
            st = str(s.get("status", "scheduled")).lower()
            role_t = s.get("job_title") or s.get("role_title") or s.get("target_position") or "Software Engineer"
            c_name = s.get("candidate_name") or s.get("candidate_email") or "Candidate"
            sid = str(s.get("id") or s.get("_id"))
            violations = s.get("proctoring_violations", [])
            v_count = len(violations) if isinstance(violations, list) else 0
            sc_doc = s.get("scorecard") if isinstance(s.get("scorecard"), dict) else {}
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
                "needsHumanReview": bool(sc_doc.get("needs_human_review")),
                "reviewReasons": [str(r) for r in (sc_doc.get("review_reasons") or [])],
                "createdAt": s.get("created_at") or datetime.now(timezone.utc).isoformat(),
                "startedAt": s.get("started_at"),
                "endedAt": s.get("ended_at") or s.get("finished_at"),
            })

        return jsonify({
            "success": True,
            "items": items,
            "total": total_filtered,
            "page": page,
            "limit": limit,
            "stats": {
                "total": total_all,
                "in_progress": in_progress_count,
                "completed": completed_count,
                "scheduled": scheduled_count,
                "cancelled_or_abandoned": cancelled_count,
            },
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


INTERVIEW_OVERRIDE_STATUSES = {"cancelled", "canceled", "abandoned", "completed", "expired", "terminated"}


@super_admin_bp.route("/api/super-admin/interviews/<session_id>/status", methods=["PATCH", "POST"])
@require_super_admin
def super_admin_interview_status(session_id):
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        data = request.get_json() or {}
        new_status = str(data.get("status", "")).strip().lower()
        reason = str(data.get("reason") or "").strip()
        if new_status not in INTERVIEW_OVERRIDE_STATUSES:
            return jsonify({"success": False, "error": f"Invalid status. Allowed: {sorted(INTERVIEW_OVERRIDE_STATUSES)}"}), 400
        if len(reason) < 10:
            return jsonify({"success": False, "error": "A reason of at least 10 characters is required"}), 400

        result = db.interview_sessions.update_one(
            match_id(session_id, "id", "_id", "session_id"),
            {"$set": {"status": new_status, "status_reason": reason, "updated_at": datetime.now(timezone.utc).isoformat()}}
        )
        if result.matched_count == 0:
            return jsonify({"success": False, "error": "Interview session not found"}), 404

        audit_admin(db, f"interview.{new_status}", "interview_session", session_id, {"status": new_status, "reason": reason})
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
            "permissionRegistry": registry_payload(),
            "rolePermissions": role_permissions_snapshot(get_mongo_db()),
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

        total_sessions = 0
        completed = 0
        status_counts: dict[str, int] = {}
        role_counts: dict[str, int] = {}
        total_users = 0
        top_orgs = []
        daily = []

        if db is not None:
            for row in db.interview_sessions.aggregate([
                {"$group": {"_id": {"$toLower": {"$ifNull": ["$status", "scheduled"]}}, "count": {"$sum": 1}}}
            ]):
                st_raw = str(row.get("_id") or "scheduled")
                cnt = int(row.get("count") or 0)
                total_sessions += cnt
                if st_raw in ("completed", "evaluated"):
                    completed += cnt
                st_title = st_raw.title()
                status_counts[st_title] = status_counts.get(st_title, 0) + cnt

            for row in db.users.aggregate([
                {"$group": {"_id": {"$toLower": {"$ifNull": ["$role", "candidate"]}}, "count": {"$sum": 1}}}
            ]):
                r_title = str(row.get("_id") or "candidate").title()
                cnt = int(row.get("count") or 0)
                total_users += cnt
                role_counts[r_title] = role_counts.get(r_title, 0) + cnt

            orgs = list(db.organizations.find({}, {"id": 1, "name": 1}).limit(5))
            org_ids = [str(o.get("id") or o.get("_id")) for o in orgs]
            org_stats: dict[str, dict[str, int]] = {}
            if org_ids:
                for row in db.interview_sessions.aggregate([
                    {"$match": {"org_id": {"$in": org_ids}}},
                    {"$group": {
                        "_id": {"org_id": "$org_id", "status": {"$toLower": {"$ifNull": ["$status", ""]}}},
                        "count": {"$sum": 1},
                    }},
                ]):
                    oid = str((row.get("_id") or {}).get("org_id") or "")
                    st = str((row.get("_id") or {}).get("status") or "")
                    cnt = int(row.get("count") or 0)
                    b = org_stats.setdefault(oid, {"interviews": 0, "completed": 0})
                    b["interviews"] += cnt
                    if st in ("completed", "evaluated"):
                        b["completed"] += cnt
            for o in orgs:
                oid = str(o.get("id") or o.get("_id"))
                b = org_stats.get(oid) or {"interviews": 0, "completed": 0}
                top_orgs.append({"orgId": oid, "name": o.get("name", "Organization"), **b})

            now = datetime.now(timezone.utc)
            window_days = min(days, 14)
            start_day = (now - timedelta(days=window_days)).replace(hour=0, minute=0, second=0, microsecond=0)
            day_map: dict[str, int] = {}
            for row in db.interview_sessions.aggregate([
                {"$match": {"created_at": {"$gte": start_day.isoformat()}}},
                {"$project": {"day": {"$substrBytes": [{"$ifNull": ["$created_at", ""]}, 0, 10]}}},
                {"$group": {"_id": "$day", "count": {"$sum": 1}}},
            ]):
                day_map[str(row.get("_id") or "")] = int(row.get("count") or 0)
            for i in range(window_days, -1, -1):
                day_str = (now - timedelta(days=i)).strftime("%Y-%m-%d")
                daily.append({"date": day_str, "count": day_map.get(day_str, 0)})

        aptitude = {"sessions": 0, "completed": 0, "avgAccuracy": None, "avgScore": None, "events": []}
        try:
            if db is not None:
                apt_agg = list(db.aptitude_sessions.aggregate([
                    {"$group": {
                        "_id": {"$toLower": {"$ifNull": ["$status", "in_progress"]}},
                        "count": {"$sum": 1},
                        "avgScore": {"$avg": "$scorecard.overallScore"},
                        "avgAcc": {"$avg": "$scorecard.accuracyPercent"},
                    }}
                ]))
                apt_total = sum(int(r.get("count") or 0) for r in apt_agg)
                comp_row = next((r for r in apt_agg if r.get("_id") == "completed"), None)
                apt_comp = int(comp_row.get("count") or 0) if comp_row else 0
                aptitude = {
                    "sessions": apt_total,
                    "completed": apt_comp,
                    "avgScore": round(float(comp_row["avgScore"]), 1) if comp_row and comp_row.get("avgScore") is not None else None,
                    "avgAccuracy": round(float(comp_row["avgAcc"]), 1) if comp_row and comp_row.get("avgAcc") is not None else None,
                    "events": [
                        {"name": e.get("_id"), "count": e.get("count", 0)}
                        for e in db.aptitude_events.aggregate([
                            {"$group": {"_id": "$name", "count": {"$sum": 1}}},
                            {"$sort": {"count": -1}},
                        ])
                    ],
                }
        except Exception:
            pass

        ai_eval_count = 0
        if db is not None:
            try:
                ai_eval_count = int(db.platform_shadow_usage_events.count_documents({"service_category": "llm", "ok": True}))
            except Exception:
                ai_eval_count = 0
            if ai_eval_count == 0:
                ai_eval_count = int(db.interview_sessions.count_documents({
                    "$or": [{"scorecard": {"$exists": True, "$ne": None}}, {"evaluation_complete": True}]
                }))

        return jsonify({
            "success": True,
            "days": days,
            "totals": {
                "interviews": total_sessions,
                "completed": completed,
                "aiEvaluations": ai_eval_count,
                "users": total_users,
            },
            "aptitude": aptitude,
            "statusBreakdown": [{"status": k, "count": v} for k, v in status_counts.items()],
            "roleBreakdown": [{"role": k, "count": v} for k, v in role_counts.items()],
            "daily": daily,
            "topOrganizations": top_orgs,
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


@super_admin_bp.route("/api/super-admin/settings", methods=["GET"])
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
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        data = request.get_json() or {}
        config = data.get("config", {})
        if not isinstance(config, dict):
            return jsonify({"success": False, "error": "config must be an object"}), 400
        reason = str(data.get("reason") or "").strip()
        if len(reason) < 10:
            return jsonify({"success": False, "error": "A reason of at least 10 characters is required"}), 400

        known_keys = {"maintenance_mode", "rate_limits", "allowed_integrations", "default_interview", "languages", "notifications"}
        if setting_key not in known_keys:
            return jsonify({"success": False, "error": f"Unknown setting key. Allowed: {sorted(known_keys)}"}), 400

        val = config.get("value")
        setting_doc = {
            "key": setting_key,
            "value": val,
            "config": config,
            "reason": reason,
            "updated_at": datetime.now(timezone.utc).isoformat()
        }
        db.platform_settings.update_one(
            {"key": setting_key},
            {"$set": setting_doc},
            upsert=True
        )
        audit_admin(db, f"setting.update.{setting_key}", "platform_setting", setting_key, {"config": config, "reason": reason})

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


