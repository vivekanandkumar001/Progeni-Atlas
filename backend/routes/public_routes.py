"""
Progeni Atlas — Public Catalog & Careers Blueprint
==================================================
Unauthenticated public endpoints (package pricing catalog & company careers),
cleanly separated from `super_admin_bp`.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from bson import ObjectId
from flask import Blueprint, jsonify, make_response, request

from core.db import get_mongo_db
from core.http_utils import generic_500
from core.packages import CANONICAL_PACKAGES

public_bp = Blueprint("public_bp", __name__)


def _career_query(job_id: str) -> dict:
    queries: list[dict] = [{"id": str(job_id)}, {"job_id": str(job_id)}]
    try:
        queries.append({"_id": ObjectId(str(job_id))})
    except Exception:
        pass
    return {"$or": queries}


@public_bp.route("/api/packages", methods=["GET"])
@public_bp.route("/api/v1/packages", methods=["GET"])
def get_public_packages():
    """Public endpoint to fetch active published packages for pricing cards."""
    try:
        db = get_mongo_db()
        packages = []
        if db is not None:
            packages = list(
                db.packages.find({"$or": [{"active": True}, {"status": "published"}]}).sort(
                    "price", 1
                )
            )
            if not packages:
                packages = list(db.packages.find({}).sort("price", 1))

        if not packages:
            packages = [dict(p) for p in CANONICAL_PACKAGES]

        clean = []
        for p in packages:
            p.pop("_id", None)
            clean.append(p)
        response = make_response(
            jsonify({"success": True, "packages": clean, "items": clean, "total": len(clean)}),
            200,
        )
        response.headers["Cache-Control"] = (
            "public, max-age=60, s-maxage=300, stale-while-revalidate=600"
        )
        return response
    except Exception as exc:
        return jsonify({"success": False, "error": generic_500(exc)}), 500


@public_bp.route("/api/careers/openings", methods=["GET"])
def public_career_openings():
    """Public endpoint to fetch published jobs for the /career page."""
    try:
        db = get_mongo_db()
        raw = list(db.company_careers.find({"status": "published"})) if db is not None else []
        clean_jobs = []
        for j in raw:
            j["id"] = str(j.get("id") or j.get("job_id") or j.get("_id", ""))
            j.pop("_id", None)
            clean_jobs.append(j)
        return jsonify({"success": True, "jobs": clean_jobs}), 200
    except Exception as exc:
        return jsonify({"success": False, "error": generic_500(exc), "jobs": []}), 200


@public_bp.route("/api/careers/apply", methods=["POST"])
def public_career_apply():
    """Public endpoint for candidates to apply to a Progeni Atlas opening."""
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
            "appliedAt": datetime.now(timezone.utc).isoformat(),
        }
        if db is not None:
            db.career_applications.insert_one(application_doc)
            if job_id:
                db.company_careers.update_one(
                    _career_query(job_id),
                    {"$inc": {"application_count": 1}},
                )
        return jsonify({"success": True, "message": "Application submitted successfully."}), 201
    except Exception as exc:
        return jsonify({"success": False, "error": generic_500(exc)}), 500
