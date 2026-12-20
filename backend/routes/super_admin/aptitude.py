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
from core.security import _authenticate_request, resolve_user, require_auth, require_super_admin
from core.catalog import (
    _catalog_rows, _catalog_collection, _normalize_catalog_payload,
    _catalog_string_list, _catalog_id, _ensure_catalog_seeded,
    DRILL_CATALOG_COLLECTION, SKILL_CATALOG_COLLECTION, DRILL_CATALOG,
)
from routes.super_admin.blueprint import super_admin_bp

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

