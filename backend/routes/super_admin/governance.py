from __future__ import annotations

import os
import uuid
import re
import time
import traceback
from datetime import datetime, timezone, timedelta

import pymongo
from bson import ObjectId
from flask import request, jsonify, g, make_response

from core.http_utils import generic_500
from core.db import get_mongo_db, check_mongo_connection, check_qdrant_connection
from core.audit_chain import chain_append
from core.admin_utils import match_id
from core.security import _authenticate_request, resolve_user, require_auth, require_super_admin
from core.catalog import (
    _catalog_rows, _catalog_collection, _normalize_catalog_payload,
    _catalog_string_list, _catalog_id, _ensure_catalog_seeded,
    DRILL_CATALOG_COLLECTION, SKILL_CATALOG_COLLECTION, DRILL_CATALOG,
)
from routes.super_admin.blueprint import super_admin_bp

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
        now = datetime.now(timezone.utc)
        if rater:
            updates["rater_id"] = rater
            if "rating_pass_a" in updates:
                updates["rater_id_a"] = rater
                updates["rated_at_a"] = now.isoformat()
            if "rating_pass_b" in updates:
                updates["rater_id_b"] = rater
                updates["rated_at_b"] = now.isoformat()
        notes = str(data.get("notes") or "").strip()
        if notes:
            updates["rating_notes"] = notes[:2000]
        updates["rated_at"] = now.isoformat()
        updates["rated_by"] = str((getattr(g, "user", {}) or {}).get("email") or "").strip()
        updates["updated_at"] = now.isoformat()

        query = match_id(session_id, "id", "_id", "session_id")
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


@super_admin_bp.route("/api/super-admin/transcript-ratings/candidates", methods=["GET"])
@require_super_admin
def super_admin_transcript_rating_candidates():
    """Completed sessions available for human double-rating (summary only)."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503

        status = (request.args.get("status") or "all").strip().lower()
        page = max(1, int(request.args.get("page") or 1))
        limit = max(1, min(100, int(request.args.get("limit") or 25)))

        query: dict = {"status": {"$in": ["completed", "evaluated"]}}
        if status == "unrated":
            query["rating_pass_a"] = {"$exists": False}
            query["rating_pass_b"] = {"$exists": False}
        elif status == "partial":
            query["$or"] = [
                {"rating_pass_a": {"$exists": True}, "rating_pass_b": {"$exists": False}},
                {"rating_pass_a": {"$exists": False}, "rating_pass_b": {"$exists": True}},
            ]
        elif status == "dual":
            query["rating_pass_a"] = {"$exists": True}
            query["rating_pass_b"] = {"$exists": True}

        total = db.interview_sessions.count_documents(query)
        docs = list(
            db.interview_sessions.find(
                query,
                {
                    "_id": 0, "id": 1, "session_id": 1, "candidate_name": 1, "candidate_email": 1,
                    "job_title": 1, "role_title": 1, "total_score": 1, "overall_score": 1,
                    "scorecard.overall_score": 1, "rating_pass_a": 1, "rating_pass_b": 1,
                    "rater_id": 1, "rater_id_a": 1, "rater_id_b": 1, "rated_at": 1,
                    "created_at": 1, "finished_at": 1,
                },
            )
            .sort("finished_at", -1)
            .skip((page - 1) * limit)
            .limit(limit)
        )

        items = []
        for d in docs:
            sc = d.get("scorecard") if isinstance(d.get("scorecard"), dict) else {}
            score = d.get("total_score")
            if score is None:
                score = d.get("overall_score", sc.get("overall_score"))
            items.append({
                "sessionId": str(d.get("id") or d.get("session_id") or ""),
                "candidateName": d.get("candidate_name") or d.get("candidate_email") or "Candidate",
                "jobTitle": d.get("job_title") or d.get("role_title") or "Technical Assessment",
                "overallScore": score,
                "hasPassA": bool(d.get("rating_pass_a")),
                "hasPassB": bool(d.get("rating_pass_b")),
                "raterA": d.get("rater_id_a") or (d.get("rater_id") if d.get("rating_pass_a") else None),
                "raterB": d.get("rater_id_b") or (d.get("rater_id") if d.get("rating_pass_b") else None),
                "ratedAt": d.get("rated_at"),
                "finishedAt": d.get("finished_at") or d.get("created_at"),
            })

        return jsonify({"success": True, "items": items, "total": total, "page": page, "limit": limit}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500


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
        from core.calibration import compute_calibration, compute_llm_human_calibration
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        sessions = list(db.interview_sessions.find(
            {"status": {"$in": ["completed", "evaluated"]},
             "rating_pass_a": {"$exists": True},
             "rating_pass_b": {"$exists": True}},
            {"_id": 0, "id": 1, "session_id": 1,
             "rating_pass_a": 1, "rating_pass_b": 1, "rating_notes": 1,
             "scorecard": 1, "overall_score": 1},
        ).limit(5000))
        report = compute_calibration(sessions)
        llm_report = compute_llm_human_calibration(sessions)
        return jsonify({"success": True, "report": report, "llm_vs_human": llm_report}), 200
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
            match_id(session_id, "id", "_id", "session_id"),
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


@super_admin_bp.route("/api/super-admin/evaluation-validation", methods=["GET"])
@require_super_admin
def super_admin_evaluation_validation():
    """Threshold re-fit evidence and score/selection parity slices."""
    try:
        from core.score_validation import compute_parity_slices, compute_threshold_analysis

        db = get_mongo_db()
        if db is None:
            return jsonify({"success": False, "error": "Database unavailable"}), 503
        sessions = list(db.interview_sessions.find(
            {"status": {"$in": ["completed", "evaluated"]}},
            {
                "_id": 0, "id": 1, "total_score": 1, "overall_score": 1, "scorecard.overall_score": 1,
                "hiring_status": 1, "student_status": 1, "decision": 1, "recruiter_decision": 1,
                "config": 1, "mode": 1, "language": 1, "session_type": 1,
            },
        ).limit(5000))
        return jsonify({
            "success": True,
            "sessions_scanned": len(sessions),
            "thresholds": compute_threshold_analysis(sessions),
            "parity": compute_parity_slices(sessions),
        }), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": generic_500(e)}), 500
