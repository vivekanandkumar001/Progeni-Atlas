"""
Progeni Atlas — Aptitude Scoring, Integrity & Paper Validation Engine
=====================================================================
Extracted from `app.aptitude.routes` with MongoDB-side norm-pool percentile
aggregation and unified paper validation.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timezone
from typing import Any

from app.aptitude.bank import get_template_by_id
from app.aptitude.generator import validate_question_batch

logger = logging.getLogger("progeni_atlas.aptitude_scoring")


def _norm_pool_min() -> int:
    try:
        return max(1, int(os.environ.get("APTITUDE_NORM_POOL_MIN", "300")))
    except (TypeError, ValueError):
        return 300


def _as_count(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _compute_trust_score(telemetry: dict) -> int:
    telemetry = telemetry if isinstance(telemetry, dict) else {}
    return max(
        0,
        100
        - (
            _as_count(telemetry.get("tabSwitchCount")) * 6
            + _as_count(telemetry.get("fullscreenExitCount")) * 8
            + _as_count(telemetry.get("devtoolsOpenedCount")) * 25
            + _as_count(telemetry.get("copyPasteAttempts")) * 5
        ),
    )


def _integrity_verdict(trust_score: int) -> str:
    if trust_score >= 90:
        return "clean"
    if trust_score >= 75:
        return "review"
    return "flagged"


def _validate_session_questions(
    public_questions: list[dict], secrets: dict
) -> tuple[set[str], list[list[str]]]:
    candidates = []
    for question in public_questions:
        question_id = str(question.get("id") or question.get("index") or "")
        secret = secrets.get(question_id) or secrets.get(str(question.get("id"))) or {}
        candidates.append({**question, **secret})
    valid, invalid = validate_question_batch(candidates)
    valid_ids = {str(item.get("id") or item.get("index")) for item in valid}
    return valid_ids, [list(row.get("errors") or []) for row in invalid]


def _servable_public_questions(doc: dict) -> list[dict]:
    public_questions = list(doc.get("questions") or [])
    if not public_questions:
        return []
    valid_ids, _ = _validate_session_questions(
        public_questions, doc.get("serverSecretAnswers") or {}
    )
    return [
        q for q in public_questions if str(q.get("id") or q.get("index")) in valid_ids
    ]


def _validated_paper_doc(doc: dict) -> tuple[dict, list[list[str]]]:
    session = doc if isinstance(doc, dict) else {}
    public_questions = list(session.get("questions") or [])
    secrets = session.get("serverSecretAnswers") or {}
    valid_ids, invalid_errors = _validate_session_questions(public_questions, secrets)
    sanitized = dict(session)
    sanitized["questions"] = [
        q for q in public_questions if str(q.get("id") or q.get("index")) in valid_ids
    ]
    sanitized["serverSecretAnswers"] = {
        str(key): value for key, value in secrets.items() if str(key) in valid_ids
    }
    return sanitized, invalid_errors


def _compute_norm_pool_percentiles(
    db,
    *,
    template_id: str,
    session_id: str | None,
    overall_score_pct: float,
    section_stats: dict[str, dict[str, Any]],
    norm_pool_min: int,
) -> tuple[float | None, str, int, dict[str, float | None]]:
    """Compute overall and sectional percentiles using MongoDB aggregation first."""
    percentile: float | None = None
    percentile_basis = "insufficient_pool"
    norm_pool_size = 0
    sectional_percentile: dict[str, float | None] = {}

    match_filter = {
        "templateId": template_id,
        "status": "completed",
        "sessionId": {"$ne": session_id},
        "scorecard.overallScore": {"$exists": True},
    }

    try:
        agg = list(
            db.aptitude_sessions.aggregate(
                [
                    {"$match": match_filter},
                    {
                        "$group": {
                            "_id": None,
                            "total": {"$sum": 1},
                            "lower": {
                                "$sum": {
                                    "$cond": [
                                        {"$lt": ["$scorecard.overallScore", overall_score_pct]},
                                        1,
                                        0,
                                    ]
                                }
                            },
                        }
                    },
                ]
            )
        )
        if agg:
            norm_pool_size = int(agg[0].get("total") or 0)
            if norm_pool_size >= norm_pool_min:
                lower = int(agg[0].get("lower") or 0)
                percentile = round(100.0 * lower / norm_pool_size, 1)
                percentile_basis = "norm_pool"
                pool_sections = list(
                    db.aptitude_sessions.find(
                        match_filter, {"scorecard.sectionBreakdown": 1, "_id": 0}
                    )
                )
                for sec_name, stats in section_stats.items():
                    mine_acc = (
                        stats["correct"] / max(1, stats["attempted"])
                        if stats["attempted"]
                        else 0.0
                    )
                    sec_pools = []
                    for p in pool_sections:
                        sec_pb = (
                            (p.get("scorecard") or {}).get("sectionBreakdown") or {}
                        ).get(sec_name)
                        if not sec_pb:
                            continue
                        att = sec_pb.get("attempted", 0)
                        if att:
                            sec_pools.append(sec_pb.get("correct", 0) / att)
                    if len(sec_pools) >= norm_pool_min:
                        sec_lower = sum(1 for a in sec_pools if a < mine_acc)
                        sectional_percentile[sec_name] = round(
                            100.0 * sec_lower / len(sec_pools), 1
                        )
                    else:
                        sectional_percentile[sec_name] = None
    except Exception as pool_err:
        logger.warning("[Aptitude] Norm pool aggregation failed: %s", pool_err)

    return percentile, percentile_basis, norm_pool_size, sectional_percentile


def _finalize_aptitude_scoring(
    doc: dict,
    db,
    *,
    persist: bool = True,
    score_denominator: int | None = None,
    include_norm_pool: bool = True,
) -> dict:
    """Server-side 5-pillar grading engine."""
    if str(doc.get("status") or "") in ("terminated", "abandoned"):
        return doc.get("scorecard") or {}

    secret_answers = doc.get("serverSecretAnswers", {})
    candidate_answers = doc.get("answers", {})
    telemetry = doc.get("telemetry", {})
    public_questions = {str(q.get("id")): q for q in doc.get("questions", [])}

    total_questions = len(secret_answers)
    scoring_total = int(score_denominator or total_questions)
    attempted_count = 0
    correct_count = 0
    incorrect_count = 0

    section_stats: dict[str, dict[str, Any]] = {}
    question_review_items = []

    template_id = doc.get("templateId")
    template = get_template_by_id(template_id) if template_id else None
    benchmark_score = float((template or {}).get("benchmarkScore", 60.0))
    cutoff_score = float((template or {}).get("cutoffScore", benchmark_score))
    negative_marking = bool((template or {}).get("negativeMarking", False))

    for q_id, secret in secret_answers.items():
        pub_q = public_questions.get(str(q_id), {})
        sec = secret.get("section") or pub_q.get("section") or "General"
        if sec not in section_stats:
            section_stats[sec] = {"total": 0, "attempted": 0, "correct": 0, "timeSpent": 0.0}
        section_stats[sec]["total"] += 1

        cand_ans = candidate_answers.get(q_id, {})
        sel_idx = cand_ans.get("selectedOptionIndex")
        time_spent = float(cand_ans.get("timeSpentSeconds", 0.0))
        section_stats[sec]["timeSpent"] += time_spent

        is_correct = False
        is_attempted = sel_idx is not None
        if is_attempted:
            attempted_count += 1
            section_stats[sec]["attempted"] += 1
            if int(sel_idx) == int(secret["correctIndex"]):
                correct_count += 1
                section_stats[sec]["correct"] += 1
                is_correct = True
            else:
                incorrect_count += 1

        question_review_items.append({
            "id": q_id,
            "section": sec,
            "topic": secret.get("topic", "General"),
            "prompt": pub_q.get("prompt", ""),
            "options": pub_q.get("options", []),
            "difficulty": secret.get("difficulty", "medium"),
            "selectedOptionIndex": sel_idx,
            "correctIndex": secret["correctIndex"],
            "isCorrect": is_correct,
            "isAttempted": is_attempted,
            "timeSpentSeconds": time_spent,
            "explanation": secret.get("explanation", ""),
            "shortSolution": secret.get("shortSolution", ""),
            "detailedSolution": secret.get("detailedSolution", "") or secret.get("explanation", ""),
            "formula": secret.get("formula", ""),
        })

    accuracy_pct = (
        round((correct_count / max(1, attempted_count)) * 100, 1)
        if attempted_count > 0
        else 0.0
    )
    effective_raw = correct_count - (0.25 * incorrect_count if negative_marking else 0.0)
    overall_score_pct = round(max(0.0, (effective_raw / max(1, scoring_total)) * 100), 1)
    trust_score = _compute_trust_score(telemetry)

    avg_time = sum(q["timeSpentSeconds"] for q in question_review_items) / max(1, total_questions)
    speed_index = "High Velocity" if avg_time < 35 else ("Balanced" if avg_time < 70 else "Deliberate")

    fast = avg_time <= 45
    accurate = accuracy_pct >= 75
    if fast and accurate:
        accuracy_vs_speed = "fast_accurate"
    elif fast:
        accuracy_vs_speed = "fast_careless"
    elif accurate:
        accuracy_vs_speed = "slow_accurate"
    else:
        accuracy_vs_speed = "slow_careless"

    norm_pool_min = _norm_pool_min()
    if include_norm_pool and db is not None and template_id:
        percentile, percentile_basis, norm_pool_size, sectional_percentile = (
            _compute_norm_pool_percentiles(
                db,
                template_id=template_id,
                session_id=doc.get("sessionId"),
                overall_score_pct=overall_score_pct,
                section_stats=section_stats,
                norm_pool_min=norm_pool_min,
            )
        )
    else:
        percentile, percentile_basis, norm_pool_size, sectional_percentile = (
            None,
            "insufficient_pool",
            0,
            {},
        )

    integrity_verdict = _integrity_verdict(trust_score)

    delta_vs_previous = None
    if include_norm_pool and db is not None and template_id:
        try:
            prev = db.aptitude_sessions.find_one(
                {
                    "templateId": template_id,
                    "candidateId": str(doc.get("candidateId") or ""),
                    "status": "completed",
                    "sessionId": {"$ne": doc.get("sessionId")},
                    "completedAt": {"$lt": datetime.now(timezone.utc).isoformat()},
                },
                {"scorecard.overallScore": 1, "_id": 0},
                sort=[("completedAt", -1)],
            )
            if prev and prev.get("scorecard") is not None:
                prev_score = float((prev.get("scorecard") or {}).get("overallScore") or 0)
                delta_vs_previous = round(overall_score_pct - prev_score, 1)
        except Exception as delta_err:
            logger.warning("[Aptitude] Delta lookup failed: %s", delta_err)

    radar = [
        {
            "pillar": sec_name,
            "score": round((stats["correct"] / max(1, stats["attempted"])) * 100, 1)
            if stats["attempted"]
            else 0.0,
            "benchmark": benchmark_score,
        }
        for sec_name, stats in section_stats.items()
    ]

    scorecard = {
        "overallScore": overall_score_pct,
        "percentile": percentile,
        "percentileBasis": percentile_basis,
        "normPoolSize": norm_pool_size,
        "normPoolMin": norm_pool_min,
        "totalQuestions": total_questions,
        "attempted": attempted_count,
        "correct": correct_count,
        "incorrect": incorrect_count,
        "unanswered": total_questions - attempted_count,
        "accuracyPercent": accuracy_pct,
        "trustScore": trust_score,
        "integrityVerdict": integrity_verdict,
        "speedIndex": speed_index,
        "avgSecondsPerQuestion": round(avg_time, 1),
        "accuracyVsSpeed": accuracy_vs_speed,
        "sectionBreakdown": section_stats,
        "sectionalPercentile": sectional_percentile,
        "benchmarkScore": benchmark_score,
        "cutoffScore": cutoff_score,
        "meetsCutoff": overall_score_pct >= cutoff_score,
        "negativeMarking": negative_marking,
        "penaltyPoints": round(0.25 * incorrect_count, 2) if negative_marking else 0.0,
        "radar": radar,
        "deltaVsPrevious": delta_vs_previous,
        "review": question_review_items,
        "generatedAt": datetime.now(timezone.utc).isoformat(),
    }

    if persist and db is not None:
        db.aptitude_sessions.update_one(
            {"sessionId": doc["sessionId"]},
            {
                "$set": {
                    "status": "completed",
                    "completedAt": datetime.now(timezone.utc).isoformat(),
                    "scorecard": scorecard,
                }
            },
        )

    return scorecard


def _published_scorecard(
    doc: dict, db, *, persist: bool = False, include_norm_pool: bool = True
) -> dict | None:
    session = doc if isinstance(doc, dict) else {}
    if str(session.get("status")) != "completed":
        return None

    stored = session.get("scorecard")
    stored = stored if isinstance(stored, dict) else None
    sanitized_doc, invalid_issues = _validated_paper_doc(session)

    if not sanitized_doc.get("questions"):
        return None
    if not invalid_issues and stored:
        return stored

    denominator = None
    if stored:
        try:
            denominator = int(stored.get("totalQuestions") or 0) or None
        except (TypeError, ValueError):
            denominator = None

    scorecard = _finalize_aptitude_scoring(
        sanitized_doc,
        db,
        persist=persist,
        score_denominator=denominator,
        include_norm_pool=include_norm_pool,
    )
    if invalid_issues:
        codes = sorted({code for issue in invalid_issues for code in issue})
        scorecard["dataQuality"] = {
            "status": "partial",
            "notice": (
                "Some stored questions failed validation and were excluded from "
                "this report. The score covers only validated questions and the "
                "original paper length; do not rely on this report without review."
            ),
            "excludedQuestions": len(invalid_issues),
            "validatedQuestions": len(sanitized_doc["questions"]),
            "issues": codes,
        }
    return scorecard


def _with_penalty_fields(scorecard: dict) -> dict:
    if not isinstance(scorecard, dict) or "penaltyPoints" in scorecard:
        return scorecard
    try:
        correct_n = int(scorecard.get("correct") or 0)
        total_n = int(scorecard.get("totalQuestions") or 0)
        effective = float(scorecard.get("overallScore") or 0) * total_n / 100.0
        penalty = round(max(0.0, correct_n - effective), 2)
    except (TypeError, ValueError):
        return scorecard
    enriched = dict(scorecard)
    enriched["negativeMarking"] = penalty > 0
    enriched["penaltyPoints"] = penalty
    return enriched
