"""
Progeni Atlas — Aptitude & Cognitive Testing Blueprint
======================================================
Production-grade REST API powering standardized cognitive screening,
computer-adaptive test assembly, anti-cheating telemetry, zero-leak
opaque payload delivery, and server-authoritative scoring.
"""

import os
import copy
import math
import uuid
import time
import traceback
from datetime import datetime, timezone, timedelta
from typing import Any, Dict, List, Optional
from flask import Blueprint, request, jsonify, g

from core.db import get_mongo_db
from core.security import (
    _authenticate_request, resolve_user, require_auth
)
from core.context import get_current_candidate
from app.aptitude.generator import validate_question_batch
from app.aptitude.bank import (
    APTITUDE_QUESTIONS_CATALOG,
    STANDARD_TEST_TEMPLATES,
    get_template_by_id,
    assemble_session_questions,
    paper_hash,
    rendered_hash,
)

aptitude_bp = Blueprint("aptitude_bp", __name__)

DEFAULT_VIOLATION_LIMITS = {"tabSwitch": 5, "fullscreenExit": 3, "devtools": 2}

_STRICTNESS_VIOLATION_LIMITS = {
    "STRICT": {"tabSwitch": 3, "fullscreenExit": 2, "devtools": 1},
    "STANDARD": {"tabSwitch": 5, "fullscreenExit": 3, "devtools": 2},
}

_ALLOWED_VIOLATION_TYPES = {
    "TAB_SWITCH", "BLUR", "FULLSCREEN_EXIT", "DEVTOOLS_OPENED", "COPY_PASTE"
}


def _norm_pool_min() -> int:
    """Minimum completed attempts on a track before a percentile is published."""
    try:
        return max(1, int(os.environ.get("APTITUDE_NORM_POOL_MIN", "300")))
    except (TypeError, ValueError):
        return 300


def _as_count(value: Any) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _violation_limits(template: dict | None) -> dict:
    """Resolve integrity limits from the template, falling back safely."""
    if isinstance(template, dict):
        configured = template.get("violationLimits")
        if isinstance(configured, dict) and configured:
            return {
                key: _as_count(configured.get(key, DEFAULT_VIOLATION_LIMITS[key]))
                for key in DEFAULT_VIOLATION_LIMITS
            }
        strictness = str(template.get("proctoringStrictness") or "").upper()
        if strictness in _STRICTNESS_VIOLATION_LIMITS:
            return dict(_STRICTNESS_VIOLATION_LIMITS[strictness])
    return dict(DEFAULT_VIOLATION_LIMITS)


def _public_template(template: dict) -> dict:
    """Return a safe candidate-facing template without internal secrets."""
    public = copy.deepcopy(template or {})
    public["sections"] = [
        {
            "name": section.get("name"),
            "questionCount": _as_count(section.get("questionCount")),
            "suggestedMinutes": section.get(
                "suggestedMinutes", section.get("timeMinutes", 0)
            ),
        }
        for section in (public.get("sections") or [])
    ]
    if not isinstance(public.get("violationLimits"), dict) or not public.get("violationLimits"):
        public["violationLimits"] = _violation_limits(template)
    public.setdefault("timeEnforcement", "overall")
    public.pop("timeMinutes", None)
    # Blueprint internals stay server-side (anchor items are common items).
    public.pop("anchorItems", None)
    public.pop("difficultyMix", None)
    public.pop("version", None)
    return public


def _compute_trust_score(telemetry: dict) -> int:
    """Single source of truth for the integrity trust score."""
    telemetry = telemetry if isinstance(telemetry, dict) else {}
    return max(0, 100 - (
        _as_count(telemetry.get("tabSwitchCount")) * 6 +
        _as_count(telemetry.get("fullscreenExitCount")) * 8 +
        _as_count(telemetry.get("devtoolsOpenedCount")) * 25 +
        _as_count(telemetry.get("copyPasteAttempts")) * 5
    ))


def _integrity_verdict(trust_score: int) -> str:
    if trust_score >= 90:
        return "clean"
    if trust_score >= 75:
        return "review"
    return "flagged"


def _report_status_error(doc: dict):
    """Fail closed when a scorecard is requested before completion."""
    status = str(doc.get("status") or "")
    if status == "terminated":
        return jsonify({
            "error": "This assessment was terminated due to repeated integrity violations. No scorecard is available.",
            "code": "APTITUDE_SESSION_TERMINATED",
            "status": "terminated",
        }), 409
    if status != "completed":
        return jsonify({
            "error": "This assessment is not completed yet. Submit the test to unlock the scorecard.",
            "code": "APTITUDE_REPORT_NOT_READY",
            "status": status,
        }), 409
    return None



def _get_owned_aptitude_session(session_id: str):
    """
    Resolve an aptitude test session strictly for its owner.
    Returns (doc, user, error_response_or_None).
    """
    user, _, _ = get_current_candidate(request)
    if not user:
        return None, None, (jsonify({"success": False, "error": "Authentication required"}), 401)
    db = get_mongo_db()
    if db is None:
        return None, user, (jsonify({"error": "Database unavailable"}), 503)
    doc = db.aptitude_sessions.find_one({"sessionId": session_id})
    if not doc:
        return None, user, (jsonify({"error": "Aptitude session not found"}), 404)
    uid = str(user.get("id") or user.get("_id") or "")
    role = str(user.get("role", "")).lower()
    cand_id = str(doc.get("candidateId") or "")
    if role in ("admin", "super_admin"):
        return doc, user, None
    if cand_id and cand_id == uid:
        return doc, user, None
    return None, user, (jsonify({"error": "You do not have access to this test session"}), 403)


def _template_question_count(template: dict) -> int:
    try:
        return sum(int(s.get("questionCount", 0) or 0) for s in template.get("sections", []))
    except Exception:
        return 0


def _assemble_validated_paper(template_id: str, candidate_id: str, db, session_seed: str, expected: int, paper_seq: int | None = None) -> list[dict]:
    """Assemble a paper and drop any item that fails the shared quality gate.

    Validation happens before hashing, persistence or delivery so an invalid
    question can never reach a candidate, even if a stale generated-bank row
    or a regression in a family slips past the generator-level checks.
    """
    raw: list[dict] = []
    for attempt in range(3):
        seed = session_seed if attempt == 0 else f"{session_seed}:validate-retry-{attempt}"
        assembled = assemble_session_questions(
            template_id, candidate_id=candidate_id, db=db, session_seed=seed, paper_seq=paper_seq
        )
        valid, invalid = validate_question_batch(assembled)
        if invalid:
            print(f"[Aptitude] dropped {len(invalid)} invalid assembled question(s): "
                  f"{[row.get('errors') for row in invalid[:3]]}")
        if len(valid) > len(raw):
            raw = valid
        if len(raw) >= expected or attempt == 2:
            break
    return raw


def _servable_public_questions(doc: dict) -> list[dict]:
    """Filter legacy stored papers through the same validator before delivery."""
    public_questions = list(doc.get("questions") or [])
    if not public_questions:
        return []
    secrets = doc.get("serverSecretAnswers") or {}
    candidates = []
    for question in public_questions:
        question_id = str(question.get("id") or question.get("index") or "")
        secret = secrets.get(question_id) or secrets.get(str(question.get("id"))) or {}
        candidates.append({**question, **secret})
    valid, _invalid = validate_question_batch(candidates)
    valid_ids = {str(item.get("id") or item.get("index")) for item in valid}
    return [
        q for q in public_questions
        if str(q.get("id") or q.get("index")) in valid_ids
    ]


def _validated_paper_doc(doc: dict) -> tuple[dict, list[list[str]]]:
    """Return a copy of the stored session with only validator-approved items.

    Legacy sessions can contain duplicate/equivalent options or secret keys
    that disagree with the public question ids. Re-running the *same* gate used
    at assembly time is the only safe way to publish their review payload: an
    unvalidated item must never contribute a correctIndex/options/explanation.
    Returns (sanitized_doc, error_code_lists_for_excluded_items).
    """
    session = doc if isinstance(doc, dict) else {}
    public_questions = list(session.get("questions") or [])
    secrets = session.get("serverSecretAnswers") or {}

    candidates = []
    for question in public_questions:
        question_id = str(question.get("id") or question.get("index") or "")
        secret = secrets.get(question_id) or secrets.get(str(question.get("id"))) or {}
        candidates.append({**question, **secret})

    valid, invalid = validate_question_batch(candidates)
    valid_ids = {
        str(item.get("id") or item.get("index"))
        for item in valid
    }
    sanitized = dict(session)
    sanitized["questions"] = [
        q for q in public_questions
        if str(q.get("id") or q.get("index")) in valid_ids
    ]
    # Only approved secrets survive; candidate answers are never copied here.
    sanitized["serverSecretAnswers"] = {
        str(key): value for key, value in secrets.items()
        if str(key) in valid_ids
    }
    return sanitized, [list(row.get("errors") or []) for row in invalid]


def _published_scorecard(doc: dict, db, *, persist: bool = False) -> dict | None:
    """Shared read-time scorecard publisher for report, PDF and history.

    Stored scorecards are re-derived against the validated paper. If legacy
    items fail validation they are excluded, a sanitized scorecard is rebuilt
    from the remaining evidence, and an explicit data-quality notice is added.
    Returns None when the stored report cannot be published at all (no valid
    questions left), so callers can fail closed with 409.
    """
    session = doc if isinstance(doc, dict) else {}
    # Defense in depth: never derive or expose a scorecard before the paper is
    # actually submitted/completed. This closes the mid-test answer leak.
    if str(session.get("status")) != "completed":
        return None

    stored = session.get("scorecard")
    stored = stored if isinstance(stored, dict) else None
    sanitized_doc, invalid_issues = _validated_paper_doc(session)

    if not sanitized_doc.get("questions"):
        return None
    if not invalid_issues and stored:
        return stored

    # Preserve the original scoring denominator when a legacy scorecard exists:
    # dropping broken items must not inflate the published score.
    denominator = None
    if stored:
        try:
            denominator = int(stored.get("totalQuestions") or 0) or None
        except (TypeError, ValueError):
            denominator = None

    scorecard = _finalize_aptitude_scoring(
        sanitized_doc, db, persist=persist, score_denominator=denominator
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
    """Read-time enrichment for legacy scorecards that predate penalty fields.

    Never mutates the stored report: overallScore already includes the
    negative-marking penalty, so penalty = correct − overallScore×total/100.
    """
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


# ------------------------------------------------------------------------------
# 1. TEMPLATES & CATALOG ENDPOINTS
# ------------------------------------------------------------------------------

@aptitude_bp.route("/api/aptitude/templates", methods=["GET"])
def get_aptitude_templates():
    """Retrieve available standardized test templates and difficulty tiers."""
    try:
        return jsonify({
            "templates": [_public_template(t) for t in STANDARD_TEST_TEMPLATES],
            "totalAvailableQuestions": len(APTITUDE_QUESTIONS_CATALOG),
            "pillars": [
                {"name": "Quantitative", "description": "Arithmetic, Algebra, Probability, Speed-Distance-Time"},
                {"name": "Logical", "description": "Syllogisms, Arrangements, Coded Relations, Deduction"},
                {"name": "Verbal", "description": "Critical Reading, Grammar, Contextual Vocabulary"},
                {"name": "Data Interpretation", "description": "Tabular Telemetry, Chart Ratios, Multi-variable Analysis"},
                {"name": "Abstract", "description": "Matrix Transformations, Pattern Spatial Reasoning"}
            ]
        }), 200
    except Exception:
        return jsonify({"error": "An unexpected error occurred"}), 500


# ------------------------------------------------------------------------------
# 2. SESSION LIFECYCLE & ZERO-LEAK OPAQUE PAYLOAD DELIVERY
# ------------------------------------------------------------------------------

@aptitude_bp.route("/api/aptitude/sessions/start", methods=["POST"])
def start_aptitude_session():
    """
    Start a new aptitude session with server-authoritative deadline.
    GUARANTEE (Zero-Leak): Response NEVER contains 'correctIndex', 'explanation',
    or 'formula'. Correct answers remain strictly locked on the server.
    """
    try:
        data = request.get_json(silent=True) or {}
        template_id = data.get("templateId", "template-campus-general")

        user, _, _ = get_current_candidate(request)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        candidate_id = str(user.get("id") or user.get("_id"))
        candidate_name = user.get("full_name") or user.get("name") or "Candidate"

        template = get_template_by_id(template_id)
        # Persist the resolved template's canonical id so an unknown input id
        # never survives while the resolved template is actually used.
        template_id = template.get("id") or template_id
        duration_minutes = int(template.get("durationMinutes", 30))
        duration_seconds = duration_minutes * 60
        expected_question_count = _template_question_count(template)

        session_seed = f"{candidate_id}:{uuid.uuid4().hex}"
        session_id = f"apt-{uuid.uuid4().hex[:12]}"

        _db = get_mongo_db()
        now = datetime.now(timezone.utc)

        # Start throttling: prevent a candidate from holding unlimited active
        # papers or burning unlimited attempts in a rolling 24h window.
        if _db is not None:
            try:
                max_active = int(os.environ.get("APTITUDE_MAX_ACTIVE_SESSIONS", "2"))
            except (TypeError, ValueError):
                max_active = 2
            try:
                max_starts_24h = int(os.environ.get("APTITUDE_MAX_STARTS_PER_24H", "20"))
            except (TypeError, ValueError):
                max_starts_24h = 20

            active_query = {
                "candidateId": candidate_id,
                "status": "in_progress",
                "expiresAt": {"$gt": now.isoformat()},
            }
            try:
                active_count = _db.aptitude_sessions.count_documents(active_query)
            except Exception:
                active_count = 0
            if max_active > 0 and active_count >= max_active:
                oldest = None
                try:
                    oldest = _db.aptitude_sessions.find_one(
                        active_query,
                        {"sessionId": 1, "_id": 0},
                        sort=[("startedAt", 1)],
                    )
                except Exception:
                    oldest = None
                return jsonify({
                    "error": "You already have the maximum number of aptitude tests in progress. Resume or submit an existing test before starting another.",
                    "code": "APTITUDE_ACTIVE_SESSION_LIMIT",
                    "activeSessionId": (oldest or {}).get("sessionId"),
                }), 409

            if max_starts_24h > 0:
                since = (now - timedelta(hours=24)).isoformat()
                try:
                    starts_24h = _db.aptitude_sessions.count_documents({
                        "candidateId": candidate_id,
                        "startedAt": {"$gte": since},
                    })
                except Exception:
                    starts_24h = 0
                if starts_24h >= max_starts_24h:
                    return jsonify({
                        "error": "You have reached the maximum number of aptitude test starts allowed in 24 hours. Please try again later.",
                        "code": "APTITUDE_DAILY_LIMIT",
                    }), 429

        # Monotonic paper sequence: lets the global reuse policy enforce a
        # "N papers since last use" gap in addition to the day-based gap.
        paper_seq = None
        if _db is not None:
            try:
                seq_doc = _db.counters.find_one_and_update(
                    {"_id": "aptitude_paper_seq"},
                    {"$inc": {"value": 1}},
                    upsert=True,
                    return_document=True,
                )
                paper_seq = int((seq_doc or {}).get("value") or 1)
            except Exception:
                paper_seq = None

        # Assemble randomized, exposure-controlled question paper for this candidate.
        raw_questions = _assemble_validated_paper(
            template_id, candidate_id, _db, session_seed, expected_question_count, paper_seq
        )
        paper = paper_hash(raw_questions)
        try:
            if (
                _db is not None
                and _db.aptitude_sessions.count_documents(
                    {"candidateId": candidate_id, "paperHash": paper}, limit=1
                )
                > 0
            ):
                # astronomically rare with parameterized items — reseed and try again
                session_seed = session_seed + ":retry"
                raw_questions = _assemble_validated_paper(
                    template_id, candidate_id, _db, session_seed, expected_question_count, paper_seq
                )
                paper = paper_hash(raw_questions)
        except Exception:
            pass

        # Never start a test with a short or invalid paper. A shorter paper
        # would produce scores that are not comparable with the template.
        if expected_question_count > 0 and len(raw_questions) < expected_question_count:
            return jsonify({
                "success": False,
                "error": "A validated question paper is not available right now. Please try again later."
            }), 503

        expires_at = now + timedelta(seconds=duration_seconds + 15)  # 15s grace buffer for latency

        # Sanitize questions for candidate (ZERO LEAKS: strip correctIndex & explanation)
        public_questions = []
        server_secret_answers = {}

        for idx, q in enumerate(raw_questions):
            q_id = q.get("id") or f"q-{idx+1}"
            server_secret_answers[q_id] = {
                "correctIndex": q.get("correctIndex", 0),
                "explanation": q.get("explanation", ""),
                "shortSolution": q.get("shortSolution", ""),
                "detailedSolution": q.get("detailedSolution", "") or q.get("explanation", ""),
                "formula": q.get("formula", ""),
                "section": q.get("section", "General"),
                "topic": q.get("topic", "Aptitude"),
                "difficulty": q.get("difficulty", "medium"),
                "timeRecommendedSeconds": q.get("timeRecommendedSeconds", 60)
            }
            public_questions.append({
                "id": q_id,
                "index": idx + 1,
                "section": q.get("section", "General"),
                "topic": q.get("topic", "Aptitude"),
                "difficulty": q.get("difficulty", "medium"),
                "prompt": q.get("prompt", ""),
                "options": q.get("options", []),
                "timeRecommendedSeconds": q.get("timeRecommendedSeconds", 60)
            })

        session_doc = {
            "sessionId": session_id,
            "candidateId": candidate_id,
            "candidateName": candidate_name,
            "templateId": template_id,
            "templateTitle": template.get("title", "Aptitude Assessment"),
            "proctoringStrictness": template.get("proctoringStrictness", "STANDARD"),
            "timeEnforcement": template.get("timeEnforcement", "overall"),
            "violationLimits": _violation_limits(template),
            "status": "in_progress",
            "durationMinutes": duration_minutes,
            "durationSeconds": duration_seconds,
            "startedAt": now.isoformat(),
            "expiresAt": expires_at.isoformat(),
            "questions": public_questions,
            "paperHash": paper,
            "paperSeq": paper_seq,
            "serverSecretAnswers": server_secret_answers,
            "answers": {},
            "telemetry": {
                "tabSwitchCount": 0,
                "fullscreenExitCount": 0,
                "devtoolsOpenedCount": 0,
                "copyPasteAttempts": 0,
                "unfocusedSeconds": 0,
                "violations": []
            },
            "scorecard": None
        }

        db = get_mongo_db()
        if db is not None:
            try:
                db.aptitude_sessions.insert_one(session_doc)
            except Exception as insert_err:
                print(f"[Aptitude] session insert warning: {insert_err}")
            # Record per-user exposure — item caps and paper uniqueness are
            # enforced at assembly time from this ledger.
            try:
                usage_rows = []
                for slot_idx, q in enumerate(raw_questions):
                    usage_rows.append({
                        "userId": candidate_id,
                        "itemId": q.get("id"),
                        "familyId": q.get("familyId") or f"static:{q.get('id')}",
                        "renderedHash": q.get("renderedHash") or rendered_hash(str(q.get("prompt", ""))),
                        "sessionId": session_id,
                        "templateId": template_id,
                        "slotIndex": slot_idx,
                        "paperHash": paper,
                        "paperSeq": paper_seq,
                        "usedAt": now,
                    })
                if usage_rows:
                    db.aptitude_question_usage.insert_many(usage_rows)
            except Exception as usage_err:
                print(f"[Aptitude] usage ledger write warning: {usage_err}")

        return jsonify({
            "sessionId": session_id,
            "template": _public_template(template),
            "questions": public_questions,
            "durationSeconds": duration_seconds,
            "startedAt": now.isoformat(),
            "expiresAt": expires_at.isoformat()
        }), 201

    except Exception as e:
        return jsonify({"error": "An unexpected error occurred"}), 500


@aptitude_bp.route("/api/aptitude/sessions/<session_id>", methods=["GET"])
def get_aptitude_session_state(session_id):
    """Retrieve active test session state with server-authoritative remaining time."""
    try:
        doc, user, err = _get_owned_aptitude_session(session_id)
        if err:
            return err
        db = get_mongo_db()

        now = datetime.now(timezone.utc)
        expires_at = datetime.fromisoformat(doc["expiresAt"].replace("Z", "+00:00"))
        remaining_seconds = max(0, int((expires_at - now).total_seconds()))

        # If expired and still marked in_progress, trigger auto-submit
        if remaining_seconds <= 0 and doc.get("status") == "in_progress":
            _finalize_aptitude_scoring(doc, db)
            doc = db.aptitude_sessions.find_one({"sessionId": session_id})

        return jsonify({
            "sessionId": session_id,
            "templateId": doc.get("templateId"),
            "templateTitle": doc.get("templateTitle"),
            "template": _public_template(get_template_by_id(doc.get("templateId"))),
            "status": doc.get("status"),
            "terminatedReason": doc.get("terminatedReason"),
            "violationLimits": doc.get("violationLimits")
                or _violation_limits(get_template_by_id(doc.get("templateId"))),
            "durationSeconds": doc.get("durationSeconds"),
            "startedAt": doc.get("startedAt"),
            "expiresAt": doc.get("expiresAt"),
            "remainingSeconds": remaining_seconds,
            "questions": _servable_public_questions(doc),
            "answers": doc.get("answers", {}),
            "telemetry": doc.get("telemetry", {}),
        }), 200

    except Exception as e:
        return jsonify({"error": "An unexpected error occurred"}), 500


# ------------------------------------------------------------------------------
# 3. INTERACTIVE ANSWER SUBMISSION & ANOMALY LOGGING
# ------------------------------------------------------------------------------

@aptitude_bp.route("/api/aptitude/sessions/<session_id>/answer", methods=["POST"])
def submit_aptitude_answer(session_id):
    """
    Save candidate answer for a specific question.
    Validates server deadline to prevent post-expiry tamper.
    """
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"error": "Database unavailable"}), 503

        doc, user, err = _get_owned_aptitude_session(session_id)
        if err:
            return err

        status = str(doc.get("status") or "")
        if status == "terminated":
            return jsonify({
                "error": "This assessment was terminated due to repeated integrity violations.",
                "code": "APTITUDE_SESSION_TERMINATED",
                "status": "terminated",
            }), 409
        if status != "in_progress":
            return jsonify({
                "error": "Test session is already closed",
                "code": "APTITUDE_SESSION_CLOSED",
                "status": status,
            }), 409

        # Check server deadline
        now = datetime.now(timezone.utc)
        expires_at = datetime.fromisoformat(doc["expiresAt"].replace("Z", "+00:00"))
        if now > expires_at:
            _finalize_aptitude_scoring(doc, db)
            return jsonify({"error": "Exam time has expired", "status": "completed"}), 403

        payload = request.get_json(silent=True) or {}
        question_id = str(payload.get("questionId", "")).strip()
        if not question_id:
            return jsonify({
                "error": "questionId is required",
                "code": "APTITUDE_UNKNOWN_QUESTION",
            }), 400

        questions_by_id = {
            str(q.get("id")): q for q in (doc.get("questions") or [])
            if q.get("id") is not None
        }
        question = questions_by_id.get(question_id)
        if question is None:
            return jsonify({
                "error": "Unknown questionId for this assessment.",
                "code": "APTITUDE_UNKNOWN_QUESTION",
            }), 400

        options = question.get("options") or []
        selected_index = payload.get("selectedOptionIndex")  # int or None
        if selected_index is not None:
            if isinstance(selected_index, bool) or not isinstance(selected_index, int):
                return jsonify({
                    "error": "selectedOptionIndex must be an integer or null.",
                    "code": "APTITUDE_INVALID_ANSWER",
                }), 400
            if selected_index < 0 or selected_index >= len(options):
                return jsonify({
                    "error": "selectedOptionIndex is out of range for this question.",
                    "code": "APTITUDE_INVALID_ANSWER",
                }), 400

        marked_review = bool(payload.get("isMarkedForReview", False))
        try:
            time_spent = float(payload.get("timeSpentSeconds", 0.0) or 0.0)
        except (TypeError, ValueError):
            time_spent = 0.0
        if not math.isfinite(time_spent):
            time_spent = 0.0
        max_seconds = max(0, _as_count(doc.get("durationSeconds")))
        time_spent = min(max(0.0, time_spent), float(max_seconds))

        # Update answer state in session
        current_answers = doc.get("answers", {})
        current_answers[question_id] = {
            "selectedOptionIndex": selected_index,
            "isMarkedForReview": marked_review,
            "timeSpentSeconds": round(time_spent, 1),
            "answeredAt": now.isoformat()
        }

        db.aptitude_sessions.update_one(
            {"sessionId": session_id},
            {"$set": {"answers": current_answers, "lastActivityAt": now.isoformat()}}
        )

        return jsonify({
            "success": True,
            "questionId": question_id,
            "isAnswered": selected_index is not None,
            "isMarkedForReview": marked_review
        }), 200

    except Exception as e:
        return jsonify({"error": "An unexpected error occurred"}), 500


@aptitude_bp.route("/api/aptitude/sessions/<session_id>/violation", methods=["POST"])
def log_aptitude_violation(session_id):
    """
    Log anti-cheat telemetry: tab switches, fullscreen exit, DevTools, or copy-paste.
    Computes real-time integrity penalties.
    """
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"error": "Database unavailable"}), 503

        doc, user, err = _get_owned_aptitude_session(session_id)
        if err:
            return err

        payload = request.get_json(silent=True) or {}
        violation_type = str(payload.get("type", "")).upper()
        details = str(payload.get("details", ""))
        now = datetime.now(timezone.utc)

        if violation_type not in _ALLOWED_VIOLATION_TYPES:
            return jsonify({"error": "Unknown violation type"}), 400

        defaults = {
            "tabSwitchCount": 0,
            "fullscreenExitCount": 0,
            "devtoolsOpenedCount": 0,
            "copyPasteAttempts": 0,
            "unfocusedSeconds": 0,
            "violations": []
        }
        telemetry = {**defaults, **(doc.get("telemetry") or {})}
        telemetry["violations"] = list(telemetry.get("violations") or [])

        limits = doc.get("violationLimits")
        if not isinstance(limits, dict) or not limits:
            limits = _violation_limits(get_template_by_id(doc.get("templateId")))
        limits = {
            key: _as_count(limits.get(key, DEFAULT_VIOLATION_LIMITS[key]))
            for key in DEFAULT_VIOLATION_LIMITS
        }

        status = str(doc.get("status") or "")

        def _snapshot(status_value: str) -> dict:
            counts = {
                "tabSwitch": _as_count(telemetry.get("tabSwitchCount")),
                "fullscreenExit": _as_count(telemetry.get("fullscreenExitCount")),
                "devtools": _as_count(telemetry.get("devtoolsOpenedCount")),
            }
            return {
                "success": True,
                "status": status_value,
                "isTerminated": status_value == "terminated",
                "totalTabSwitches": counts["tabSwitch"],
                "totalFullscreenExits": counts["fullscreenExit"],
                "totalDevtools": counts["devtools"],
                "totalCopyPaste": _as_count(telemetry.get("copyPasteAttempts")),
                "limits": limits,
                "remaining": {
                    key: max(0, _as_count(limits.get(key)) - counts[key])
                    for key in counts
                },
            }

        # Idempotent reporting after the session has already ended: never log
        # or increment violations on a closed/terminated paper.
        if status != "in_progress":
            return jsonify(_snapshot(status)), 200

        # Map each allowed violation to the counter it increments.
        counter_field_by_type = {
            "TAB_SWITCH": "tabSwitchCount",
            "BLUR": "tabSwitchCount",
            "FULLSCREEN_EXIT": "fullscreenExitCount",
            "DEVTOOLS_OPENED": "devtoolsOpenedCount",
            "COPY_PASTE": "copyPasteAttempts",
        }
        counter_field = counter_field_by_type[violation_type]

        # Debounce by counter, server-side: visibilitychange + window blur can
        # describe one user action, and the client's dedupe must never be the
        # only guard for integrity counts.
        try:
            dedupe_seconds = float(os.environ.get("APTITUDE_VIOLATION_DEDUPE_SECONDS", "1.5"))
        except (TypeError, ValueError):
            dedupe_seconds = 1.5
        if dedupe_seconds > 0:
            previous_ts = None
            for item in reversed(telemetry["violations"]):
                if not isinstance(item, dict):
                    continue
                if counter_field_by_type.get(str(item.get("type"))) == counter_field:
                    previous_ts = item.get("timestamp")
                    break
            if previous_ts:
                try:
                    previous = datetime.fromisoformat(str(previous_ts).replace("Z", "+00:00"))
                    if previous.tzinfo is None:
                        previous = previous.replace(tzinfo=timezone.utc)
                    if (now - previous).total_seconds() < dedupe_seconds:
                        return jsonify(_snapshot(status)), 200
                except (TypeError, ValueError):
                    pass

        if violation_type in ("TAB_SWITCH", "BLUR"):
            telemetry["tabSwitchCount"] = _as_count(telemetry.get("tabSwitchCount")) + 1
        elif violation_type == "FULLSCREEN_EXIT":
            telemetry["fullscreenExitCount"] = _as_count(telemetry.get("fullscreenExitCount")) + 1
        elif violation_type == "DEVTOOLS_OPENED":
            telemetry["devtoolsOpenedCount"] = _as_count(telemetry.get("devtoolsOpenedCount")) + 1
        elif violation_type == "COPY_PASTE":
            telemetry["copyPasteAttempts"] = _as_count(telemetry.get("copyPasteAttempts")) + 1

        telemetry["violations"].append({
            "type": violation_type,
            "details": details,
            "timestamp": now.isoformat()
        })

        # Terminate exactly at the template-configured limits.
        breaches = []
        breach_filters = []
        if _as_count(telemetry.get("tabSwitchCount")) >= _as_count(limits.get("tabSwitch")):
            breaches.append(f"tab switches ({telemetry['tabSwitchCount']}/{limits.get('tabSwitch')})")
            breach_filters.append({"telemetry.tabSwitchCount": {"$gte": _as_count(limits.get("tabSwitch"))}})
        if _as_count(telemetry.get("fullscreenExitCount")) >= _as_count(limits.get("fullscreenExit")):
            breaches.append(
                f"fullscreen exits ({telemetry['fullscreenExitCount']}/{limits.get('fullscreenExit')})"
            )
            breach_filters.append({"telemetry.fullscreenExitCount": {"$gte": _as_count(limits.get("fullscreenExit"))}})
        if _as_count(telemetry.get("devtoolsOpenedCount")) >= _as_count(limits.get("devtools")):
            breaches.append(f"devtools openings ({telemetry['devtoolsOpenedCount']}/{limits.get('devtools')})")
            breach_filters.append({"telemetry.devtoolsOpenedCount": {"$gte": _as_count(limits.get("devtools"))}})

        # Atomic per-field increment: concurrent violations cannot overwrite
        # each other's counters, because only the relevant field is touched.
        db.aptitude_sessions.update_one(
            {"sessionId": session_id, "status": "in_progress"},
            {
                "$inc": {f"telemetry.{counter_field}": 1},
                "$push": {
                    "telemetry.violations": {
                        "type": violation_type,
                        "details": details,
                        "timestamp": now.isoformat(),
                    }
                },
            },
        )

        # Termination is a second, conditional update: the stored counter must
        # actually be at the limit, so two concurrent violations at limit-1
        # cannot both miss the breach and leave the paper over-limit.
        if breach_filters:
            db.aptitude_sessions.update_one(
                {
                    "sessionId": session_id,
                    "status": "in_progress",
                    "$or": breach_filters,
                },
                {"$set": {
                    "status": "terminated",
                    "terminatedAt": now.isoformat(),
                    "terminatedReason": (
                        "Assessment terminated: integrity limit reached — "
                        + "; ".join(breaches) + "."
                    ),
                }},
            )

        final_status = "terminated" if breaches else "in_progress"
        return jsonify(_snapshot(final_status)), 200

    except Exception as e:
        return jsonify({"error": "An unexpected error occurred"}), 500


# ------------------------------------------------------------------------------
# 4. SUBMISSION, SCORING & COGNITIVE RADAR EVALUATION
# ------------------------------------------------------------------------------

def _finalize_aptitude_scoring(
    doc: dict, db, *, persist: bool = True, score_denominator: int | None = None
) -> dict:
    """Internal server-side grading engine executing 5-pillar cognitive analytics.

    ``persist=False`` is used by read-time normalization: no immutable stored
    scorecard or session state is rewritten. ``score_denominator`` keeps a
    legacy paper's original scoring basis when broken items are excluded.
    """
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

    section_stats: Dict[str, Dict[str, Any]] = {}
    question_review_items = []

    # Template context — needed for negative-marking math & benchmark line
    from app.aptitude.bank import get_template_by_id

    template_id = doc.get("templateId")
    template = get_template_by_id(template_id) if template_id else None
    template_title = (template or {}).get("title") or doc.get("templateTitle") or "Aptitude Assessment"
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
            "formula": secret.get("formula", "")
        })

    # Accuracy and Scored Percentage (with negative marking when the template demands it)
    accuracy_pct = round((correct_count / max(1, attempted_count)) * 100, 1) if attempted_count > 0 else 0.0
    effective_raw = correct_count - (0.25 * incorrect_count if negative_marking else 0.0)
    overall_score_pct = round(max(0.0, (effective_raw / max(1, scoring_total)) * 100), 1)

    # Trust Score (starts at 100%, drops by 6% per tab switch, 8% per fullscreen
    # exit, 25% per DevTools opening and 5% per copy/paste attempt)
    trust_score = _compute_trust_score(telemetry)

    # Speed Index: compare average time per question to recommended 60s
    avg_time = (sum(q["timeSpentSeconds"] for q in question_review_items) / max(1, total_questions))
    if avg_time < 35:
        speed_index = "High Velocity"
    elif avg_time < 70:
        speed_index = "Balanced"
    else:
        speed_index = "Deliberate"

    # Accuracy vs Speed quadrant (fast/slow vs accurate/careless)
    fast = avg_time <= 45
    accurate = accuracy_pct >= 75
    if fast and accurate:
        accuracy_vs_speed = "fast_accurate"
    elif fast and not accurate:
        accuracy_vs_speed = "fast_careless"
    elif accurate:
        accuracy_vs_speed = "slow_accurate"
    else:
        accuracy_vs_speed = "slow_careless"

    # Cognitive Percentile — REAL norm comparison vs completed attempts of the
    # SAME track. Never fabricate: until the pool has >=30 completed attempts,
    # the candidate sees raw accuracy + "benchmarking" state instead.
    NORM_POOL_MIN = _norm_pool_min()
    percentile = None
    percentile_basis = "insufficient_pool"
    norm_pool_size = 0
    sectional_percentile: dict = {}
    if db is not None and template_id:
        try:
            pool_cursor = db.aptitude_sessions.find(
                {
                    "templateId": template_id,
                    "status": "completed",
                    "sessionId": {"$ne": doc.get("sessionId")},
                    "scorecard.overallScore": {"$exists": True},
                },
                {"scorecard.overallScore": 1, "scorecard.sectionBreakdown": 1, "_id": 0},
            )
            pool = list(pool_cursor)
            norm_pool_size = len(pool)
            if norm_pool_size >= NORM_POOL_MIN:
                lower = sum(1 for p in pool if float(p.get("scorecard", {}).get("overallScore") or 0) < overall_score_pct)
                percentile = round(100.0 * lower / norm_pool_size, 1)
                percentile_basis = "norm_pool"
                # Sectional percentiles — same norm method per pillar
                for sec_name, stats in section_stats.items():
                    mine_acc = (stats["correct"] / max(1, stats["attempted"])) if stats["attempted"] else 0.0
                    sec_pools = []
                    for p in pool:
                        sec_pb = (p.get("scorecard", {}).get("sectionBreakdown") or {}).get(sec_name)
                        if not sec_pb:
                            continue
                        att = sec_pb.get("attempted", 0)
                        if att:
                            sec_pools.append(sec_pb.get("correct", 0) / att)
                    if len(sec_pools) >= NORM_POOL_MIN:
                        sec_lower = sum(1 for a in sec_pools if a < mine_acc)
                        sectional_percentile[sec_name] = round(100.0 * sec_lower / len(sec_pools), 1)
                    else:
                        sectional_percentile[sec_name] = None
        except Exception as pool_err:
            print(f"[Aptitude] Norm pool lookup failed: {pool_err}")

    # Integrity verdict band from trust score
    integrity_verdict = _integrity_verdict(trust_score)

    # Delta vs previous completed attempt on the same track
    delta_vs_previous = None
    if db is not None and template_id:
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
            print(f"[Aptitude] Delta lookup failed: {delta_err}")

    # Sectional radar vs benchmark line
    radar = [
        {
            "pillar": sec_name,
            "score": round((stats["correct"] / max(1, stats["attempted"])) * 100, 1) if stats["attempted"] else 0.0,
            "benchmark": benchmark_score,
        }
        for sec_name, stats in section_stats.items()
    ]

    scorecard = {
        "overallScore": overall_score_pct,
        "percentile": percentile,
        "percentileBasis": percentile_basis,
        "normPoolSize": norm_pool_size,
        "normPoolMin": NORM_POOL_MIN,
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
        "generatedAt": datetime.now(timezone.utc).isoformat()
    }

    if persist and db is not None:
        db.aptitude_sessions.update_one(
            {"sessionId": doc["sessionId"]},
            {
                "$set": {
                    "status": "completed",
                    "completedAt": datetime.now(timezone.utc).isoformat(),
                    "scorecard": scorecard
                }
            }
        )

    return scorecard


@aptitude_bp.route("/api/aptitude/sessions/<session_id>/submit", methods=["POST"])
def submit_aptitude_session(session_id):
    """Candidate submits the test. Generates official scorecard and unlocks explanations."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"error": "Database unavailable"}), 503

        doc, user, err = _get_owned_aptitude_session(session_id)
        if err:
            return err

        status = str(doc.get("status") or "")
        if status == "completed":
            stored = doc.get("scorecard")
            scorecard = stored if isinstance(stored, dict) else _published_scorecard(doc, db)
            return jsonify({
                "success": True,
                "status": "completed",
                "scorecard": scorecard,
                "idempotent": True,
            }), 200

        if status == "terminated":
            return jsonify({
                "error": "This assessment was terminated due to repeated integrity violations. No scorecard is available.",
                "code": "APTITUDE_SESSION_TERMINATED",
                "status": "terminated",
                "terminatedReason": doc.get("terminatedReason"),
            }), 409

        scorecard = _finalize_aptitude_scoring(doc, db)
        return jsonify({
            "success": True,
            "status": "completed",
            "scorecard": scorecard,
            "idempotent": False,
        }), 200

    except Exception as e:
        return jsonify({"error": "An unexpected error occurred"}), 500


@aptitude_bp.route("/api/aptitude/sessions/<session_id>/report", methods=["GET"])
def get_aptitude_session_report(session_id):
    """Retrieve completed test report with full question explanations and radar chart metrics."""
    try:
        db = get_mongo_db()
        if db is None:
            return jsonify({"error": "Database unavailable"}), 503

        doc, user, err = _get_owned_aptitude_session(session_id)
        if err:
            return err

        status_error = _report_status_error(doc)
        if status_error:
            return status_error

        scorecard = _with_penalty_fields(_published_scorecard(doc, db))
        if scorecard is None:
            return jsonify({
                "error": "The stored aptitude report contains no validator-approved questions. "
                         "It cannot be published until the session data is repaired.",
                "code": "APTITUDE_REPORT_UNAVAILABLE",
            }), 409

        return jsonify({
            "sessionId": session_id,
            "candidateName": doc.get("candidateName", "Candidate"),
            "templateTitle": doc.get("templateTitle", "Aptitude Assessment"),
            "startedAt": doc.get("startedAt"),
            "completedAt": doc.get("completedAt"),
            "status": doc.get("status"),
            "telemetry": doc.get("telemetry", {}),
            "scorecard": scorecard,
            "abVariant": _get_ab_variant(),
        }), 200

    except Exception as e:
        return jsonify({"error": "An unexpected error occurred"}), 500


@aptitude_bp.route("/api/aptitude/sessions/<session_id>/report/pdf", methods=["GET"])
def get_aptitude_report_pdf(session_id):
    """Print-ready (browser print → Save as PDF) aptitude scorecard."""
    try:
        db = get_mongo_db()
        doc, user, err = _get_owned_aptitude_session(session_id)
        if err:
            return err

        status_error = _report_status_error(doc)
        if status_error:
            return status_error

        scorecard = _with_penalty_fields(_published_scorecard(doc, db))
        if scorecard is None:
            return jsonify({
                "error": "The stored aptitude report contains no validator-approved questions. "
                         "It cannot be published until the session data is repaired.",
                "code": "APTITUDE_REPORT_UNAVAILABLE",
            }), 409

        import html as html_lib

        sc = scorecard

        def _esc(value) -> str:
            return html_lib.escape(str(value if value is not None else ""))

        safe_title = _esc(doc.get("templateTitle", "Aptitude Assessment"))
        cand_name = _esc(doc.get("candidateName", "Candidate"))
        cand_email = _esc(doc.get("candidateEmail", ""))
        overall = float(sc.get("overallScore") or 0)
        accuracy = float(sc.get("accuracyPercent") or 0)
        trust = int(sc.get("trustScore") or 0)
        verdict = str(sc.get("integrityVerdict") or "clean")
        percentile = sc.get("percentile")
        percentile_txt = f"{percentile}th percentile" if percentile is not None else "Benchmarking"
        cutoff = sc.get("cutoffScore")
        meets = sc.get("meetsCutoff")
        correct_n = int(sc.get("correct") or 0)
        incorrect_n = int(sc.get("incorrect") or 0)
        attempted_n = int(sc.get("attempted") or 0)
        total_n = int(sc.get("totalQuestions") or 0)
        penalty = float(sc.get("penaltyPoints") or 0)
        negative = bool(sc.get("negativeMarking") or penalty > 0)
        pace = str(sc.get("speedIndex") or "Balanced")
        avg_secs = sc.get("avgSecondsPerQuestion")
        pace_rushed = avg_secs is not None and float(avg_secs) < 25 and accuracy < 50
        pace_txt = "Rushed" if pace_rushed else pace
        telemetry = doc.get("telemetry") or {}
        duration_minutes = int(doc.get("durationMinutes") or 0)
        started = _esc(str(doc.get("startedAt") or "")[:16].replace("T", " "))
        completed = _esc(str(doc.get("completedAt") or "")[:16].replace("T", " "))
        now_str = datetime.now(timezone.utc).strftime("%b %d, %Y")

        quality = sc.get("dataQuality") or {}
        quality_notice = (
            '<div class="notice"><b>Data quality notice</b>'
            f'<div>{_esc(quality.get("notice"))}</div></div>'
        ) if quality else ""

        cutoff_chip = ""
        if cutoff is not None:
            cutoff_chip = (
                f'<span class="chip {"chip-pass" if meets else "chip-fail"}">'
                f'{"Above" if meets else "Below"} cut-off · {float(cutoff):.0f}%</span>'
            )
        penalty_line = (
            f'<div class="penalty">Penalized score: {correct_n} correct − {penalty} penalty '
            f'(0.25 × {incorrect_n} wrong answers)</div>'
        ) if negative else ""

        radar_rows = "".join(
            f"<tr><td>{_esc(r.get('pillar'))}</td>"
            f"<td class=\"num\">{float(r.get('score') or 0):.1f}%</td>"
            f"<td class=\"num\">{float(r.get('benchmark') or 0):.0f}%</td>"
            f"<td>{'Above' if float(r.get('score') or 0) >= float(r.get('benchmark') or 0) else 'Below'} benchmark</td></tr>"
            for r in (sc.get("radar") or [])
        )

        section_rows = ""
        for name, s in (sc.get("sectionBreakdown") or {}).items():
            attempted = int(s.get("attempted") or 0)
            sec_accuracy = round((int(s.get("correct") or 0) / attempted) * 100, 1) if attempted else 0.0
            section_rows += (
                f"<tr><td><b>{_esc(name)}</b></td>"
                f"<td class=\"num\">{attempted}/{int(s.get('total') or 0)}</td>"
                f"<td class=\"num\">{int(s.get('correct') or 0)}</td>"
                f"<td class=\"num\">{sec_accuracy}%</td>"
                f"<td><div class=\"bar\"><span style=\"width:{max(0, min(100, sec_accuracy))}%\"></span></div></td>"
                f"<td class=\"num\">{round(float(s.get('timeSpent') or 0), 1)}s</td></tr>"
            )

        review_blocks = []
        for idx, q in enumerate(sc.get("review") or [], start=1):
            options = q.get("options") or []
            correct_index = q.get("correctIndex")
            selected_index = q.get("selectedOptionIndex")
            options_html = ""
            for opt_idx, option in enumerate(options):
                classes = ["opt"]
                marks = []
                if opt_idx == correct_index:
                    classes.append("opt-correct")
                    marks.append("correct answer")
                if opt_idx == selected_index:
                    if opt_idx != correct_index:
                        classes.append("opt-wrong")
                    marks.append("your answer")
                options_html += (
                    f'<div class="{" ".join(classes)}">'
                    f'<span class="opt-letter">{chr(65 + opt_idx)}</span>'
                    f'<span class="opt-text">{_esc(option)}</span>'
                    f'<span class="opt-mark">{_esc(" · ".join(marks))}</span>'
                    "</div>"
                )
            if q.get("isCorrect"):
                result, result_class = "Correct", "res-correct"
            elif q.get("isAttempted"):
                result, result_class = "Incorrect", "res-wrong"
            else:
                result, result_class = "Unanswered", "res-none"

            solutions = ""
            if q.get("shortSolution"):
                solutions += f'<div class="sol sol-short"><b>Short solution:</b> {_esc(q.get("shortSolution"))}</div>'
            detailed = q.get("detailedSolution") or q.get("explanation")
            if detailed:
                solutions += f'<div class="sol"><b>Detailed solution:</b> {_esc(detailed)}</div>'
            if q.get("formula"):
                solutions += f'<div class="sol sol-formula"><b>Formula:</b> {_esc(q.get("formula"))}</div>'

            review_blocks.append(
                f'<div class="q">'
                f'<div class="q-head">'
                f'<span class="q-num">Q{idx}</span>'
                f'<span class="q-meta">{_esc(q.get("section"))} · {_esc(q.get("topic"))} · {_esc(q.get("difficulty"))}</span>'
                f'<span class="q-time">{float(q.get("timeSpentSeconds") or 0):.0f}s</span>'
                f'<span class="q-res {result_class}">{result}</span>'
                f'</div>'
                f'<div class="q-prompt">{_esc(q.get("prompt"))}</div>'
                f'{options_html}{solutions}</div>'
            )
        review_html = "".join(review_blocks) or '<p class="muted">No question-level review available.</p>'

        telemetry_tiles = "".join(
            f'<div class="tile"><span>{label}</span><b>{int(telemetry.get(key) or 0)}</b></div>'
            for label, key in (
                ("Tab switches", "tabSwitchCount"),
                ("Fullscreen exits", "fullscreenExitCount"),
                ("DevTools", "devtoolsOpenedCount"),
                ("Copy / paste", "copyPasteAttempts"),
            )
        )

        return f"""<!DOCTYPE html>
<html><head><meta charset="utf-8"><title>Progeni Atlas Aptitude Report - {safe_title}</title>
<style>
  :root {{ --ink:#0f172a; --muted:#64748b; --faint:#94a3b8; --line:#e2e8f0; --accent:#0284c7; --good:#059669; --bad:#e11d48; --warn:#d97706; }}
  @page {{ size: A4; margin: 14mm; }}
  * {{ box-sizing: border-box; }}
  body {{ font-family: -apple-system, 'Segoe UI', Roboto, sans-serif; color: var(--ink); background:#fff; margin:0; padding:24px; font-size:12px; line-height:1.45; }}
  .noprint {{ text-align:right; margin-bottom:12px }}
  .noprint button {{ padding:8px 16px; background:var(--accent); color:#fff; border:0; border-radius:8px; font-weight:700; cursor:pointer; font-size:12px }}
  .head {{ display:flex; justify-content:space-between; align-items:center; gap:16px; border-bottom:2px solid var(--accent); padding-bottom:12px; }}
  .logo {{ font-weight:800; font-size:20px; letter-spacing:-0.4px }}
  .sub {{ font-size:9px; color:var(--muted); text-transform:uppercase; letter-spacing:.12em; font-family:monospace }}
  .cand {{ text-align:right }}
  .cand-name {{ font-size:15px; font-weight:800; letter-spacing:-0.2px }}
  .cand-mail {{ font-size:10px; color:var(--muted); margin-top:1px }}
  .meta-row {{ display:flex; flex-wrap:wrap; gap:4px 18px; font-family:monospace; font-size:9px; color:var(--muted); margin-top:8px }}
  .meta-row b {{ color:var(--faint); font-weight:700; text-transform:uppercase; letter-spacing:.08em; margin-right:4px }}
  h1 {{ margin:0; font-size:20px; letter-spacing:-0.3px }}
  .who {{ margin:3px 0 0; color:var(--muted); font-size:12px }}
  .summary {{ display:flex; gap:14px; border:1px solid var(--line); border-radius:14px; padding:16px; margin:16px 0; }}
  .score-block {{ min-width:180px; border-right:1px solid var(--line); padding-right:16px }}
  .score {{ font-size:44px; font-weight:800; line-height:1; letter-spacing:-1.5px }}
  .score-label {{ font-size:9px; text-transform:uppercase; letter-spacing:.14em; color:var(--faint); margin-top:4px }}
  .chips {{ margin-top:8px; display:flex; flex-wrap:wrap; gap:6px }}
  .chip {{ display:inline-block; padding:2px 9px; border-radius:999px; border:1px solid var(--line); font-size:9px; font-weight:700; text-transform:uppercase; letter-spacing:.05em; }}
  .chip-pass {{ border-color:#a7f3d0; background:#ecfdf5; color:var(--good) }}
  .chip-fail {{ border-color:#fecdd3; background:#fff1f2; color:var(--bad) }}
  .chip-neutral {{ background:#f8fafc; color:var(--muted) }}
  .penalty {{ margin-top:8px; font-size:10px; color:var(--muted) }}
  .metrics {{ display:grid; grid-template-columns:repeat(3, 1fr); gap:10px; flex:1 }}
  .metric {{ border:1px solid var(--line); border-radius:10px; padding:10px }}
  .metric .k {{ font-size:9px; text-transform:uppercase; letter-spacing:.12em; color:var(--faint) }}
  .metric .v {{ font-size:18px; font-weight:800; margin-top:2px; font-variant-numeric:tabular-nums }}
  .metric .s {{ font-size:9px; color:var(--muted); margin-top:2px }}
  .good {{ color:var(--good) }} .bad {{ color:var(--bad) }} .warn {{ color:var(--warn) }}
  .notice {{ border:1px solid #fcd34d; background:#fffbeb; border-radius:10px; padding:10px 12px; margin:12px 0; font-size:10px }}
  h3 {{ font-size:10px; text-transform:uppercase; letter-spacing:.14em; color:var(--muted); margin:20px 0 6px; }}
  table {{ width:100%; border-collapse:collapse; font-size:10.5px }}
  th, td {{ text-align:left; padding:6px 8px; border-bottom:1px solid var(--line); vertical-align:top }}
  th {{ background:#f8fafc; text-transform:uppercase; font-size:8.5px; letter-spacing:.08em; color:var(--muted) }}
  .num {{ font-variant-numeric:tabular-nums; white-space:nowrap }}
  .bar {{ height:6px; background:#f1f5f9; border-radius:999px; overflow:hidden; min-width:80px }}
  .bar span {{ display:block; height:100%; background:var(--accent); border-radius:999px }}
  .muted {{ color:var(--faint) }}
  .q {{ border:1px solid var(--line); border-radius:12px; padding:12px; margin:10px 0; page-break-inside:avoid; }}
  .q-head {{ display:flex; flex-wrap:wrap; align-items:center; gap:8px; border-bottom:1px solid var(--line); padding-bottom:6px; }}
  .q-num {{ font-weight:800; font-size:10px; background:#f1f5f9; border-radius:5px; padding:1px 6px }}
  .q-meta {{ font-size:9.5px; color:var(--muted); flex:1 }}
  .q-time {{ font-size:9.5px; color:var(--faint); font-family:monospace }}
  .q-res {{ font-size:9px; font-weight:800; text-transform:uppercase; letter-spacing:.06em }}
  .res-correct {{ color:var(--good) }} .res-wrong {{ color:var(--bad) }} .res-none {{ color:var(--faint) }}
  .q-prompt {{ margin:8px 0; font-size:11px; white-space:pre-line }}
  .opt {{ display:flex; gap:8px; align-items:flex-start; border:1px solid var(--line); border-radius:8px; padding:5px 8px; margin:3px 0; font-size:10px }}
  .opt-letter {{ font-weight:800; color:var(--faint); min-width:14px }}
  .opt-text {{ flex:1 }}
  .opt-mark {{ font-size:8.5px; text-transform:uppercase; letter-spacing:.05em; white-space:nowrap; color:var(--muted) }}
  .opt-correct {{ border-color:#a7f3d0; background:#ecfdf5 }}
  .opt-correct .opt-mark {{ color:var(--good); font-weight:700 }}
  .opt-wrong {{ border-color:#fecdd3; background:#fff1f2 }}
  .opt-wrong .opt-mark {{ color:var(--bad); font-weight:700 }}
  .sol {{ margin-top:6px; font-size:10px; color:var(--muted); background:#f8fafc; border-radius:8px; padding:7px 9px }}
  .sol b {{ color:var(--ink) }}
  .sol-short {{ background:#ecfdf5 }}
  .sol-formula {{ background:#eff6ff; font-family:monospace }}
  .tiles {{ display:grid; grid-template-columns:repeat(4, 1fr); gap:8px }}
  .tile {{ border:1px solid var(--line); border-radius:8px; padding:8px }}
  .tile span {{ display:block; font-size:8.5px; text-transform:uppercase; letter-spacing:.1em; color:var(--faint) }}
  .tile b {{ font-size:14px; font-variant-numeric:tabular-nums }}
  .foot {{ border-top:1px solid var(--line); margin-top:26px; padding-top:10px; font-size:9px; color:var(--faint); display:flex; justify-content:space-between; gap:12px }}
  @media print {{ body {{ padding:0 }} .noprint {{ display:none }} .q {{ break-inside:avoid }} }}
</style></head><body>
<div class="noprint">
  <button onclick="window.print()">Print / Save as PDF</button>
</div>
<div class="head">
  <div>
    <div class="logo">PROGENI ATLAS</div>
    <div class="sub">Aptitude &amp; Cognitive Screening</div>
  </div>
  <div class="cand">
    <div class="cand-name">{cand_name}</div>
    {f'<div class="cand-mail">{cand_email}</div>' if cand_email else ''}
  </div>
</div>
<div class="meta-row">
  <span><b>Ref</b>{session_id.upper()}</span>
  <span><b>Issued</b>{now_str}</span>
  <span><b>Started</b>{started}</span>
  <span><b>Completed</b>{completed}</span>
</div>

<div style="margin-top:14px">
  <h1>{safe_title}</h1>
  <p class="who">{total_n} items · {duration_minutes} minutes · single overall timer</p>
</div>

<div class="summary">
  <div class="score-block">
    <div class="score">{overall:.1f}%</div>
    <div class="score-label">Overall score</div>
    <div class="chips">
      <span class="chip chip-neutral">{correct_n}/{total_n} correct</span>
      {cutoff_chip}
      <span class="chip chip-neutral">Integrity: {verdict}</span>
    </div>
    {penalty_line}
  </div>
  <div class="metrics">
    <div class="metric"><div class="k">Percentile</div><div class="v">{percentile_txt}</div><div class="s">norm pool {sc.get('normPoolSize', 0)}</div></div>
    <div class="metric"><div class="k">Accuracy</div><div class="v">{accuracy:.1f}%</div><div class="s">{correct_n} of {attempted_n} attempted</div></div>
    <div class="metric"><div class="k">Pace</div><div class="v {('bad' if pace_rushed else '')}">{pace_txt}</div><div class="s">{f'{float(avg_secs):.1f}s / question' if avg_secs is not None else 'response cadence'}</div></div>
    <div class="metric"><div class="k">Integrity trust</div><div class="v {('good' if verdict == 'clean' else 'warn' if verdict == 'review' else 'bad')}">{trust}/100</div><div class="s">{'Clean session' if verdict == 'clean' else 'Review recommended' if verdict == 'review' else 'Flagged for review'}</div></div>
    <div class="metric"><div class="k">Unanswered</div><div class="v">{int(sc.get('unanswered') or 0)}</div><div class="s">of {total_n} items</div></div>
    <div class="metric"><div class="k">Benchmark</div><div class="v">{float(sc.get('benchmarkScore') or 60):.0f}%</div><div class="s">platform reference line</div></div>
  </div>
</div>

{quality_notice}

<h3>Section breakdown</h3>
<table><thead><tr><th>Section</th><th>Attempted</th><th>Correct</th><th>Accuracy</th><th>Distribution</th><th>Time</th></tr></thead>
<tbody>{section_rows or '<tr><td colspan="6" class="muted">No section data</td></tr>'}</tbody></table>

<h3>Cognitive profile vs benchmark</h3>
<table><thead><tr><th>Pillar</th><th>Score</th><th>Benchmark</th><th>Status</th></tr></thead>
<tbody>{radar_rows or '<tr><td colspan="4" class="muted">No pillar data</td></tr>'}</tbody></table>

<h3>Integrity &amp; proctoring</h3>
<div class="tiles">{telemetry_tiles}</div>

<h3>Question review ({len(sc.get('review') or [])} items)</h3>
{review_html}

<div class="foot">
  <span>Progeni Atlas · Verified screening dossier</span>
  <span>Candidate-authorized copy · Generated {now_str} · Tamper-evident ledger</span>
</div>
</body></html>""", 200, {"Content-Type": "text/html; charset=utf-8"}
    except Exception as e:
        import traceback
        traceback.print_exc()
        return jsonify({"error": "An unexpected error occurred"}), 500


def _get_ab_variant() -> str:
    """Report hero A/B variant from platform_settings (default 'B' = new copy)."""
    try:
        db = get_mongo_db()
        if db is not None:
            doc = db.platform_settings.find_one({"key": "aptitude_ab"})
            variant = str((doc or {}).get("variant") or "B").upper()
            return variant if variant in ("A", "B") else "B"
    except Exception:
        pass
    return os.environ.get("APTITUDE_AB_VARIANT", "B").upper()


@aptitude_bp.route("/api/aptitude/events", methods=["POST"])
def log_aptitude_event():
    """Lightweight report-page funnel event (view / retake_click) for A/B measurement."""
    try:
        user, _, _ = get_current_candidate(request)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        db = get_mongo_db()
        if db is None:
            return jsonify({"success": True, "persisted": False}), 200
        data = request.get_json(silent=True) or {}
        event_name = str(data.get("name") or "").strip().lower()
        if event_name not in ("report_view", "retake_click", "share_click", "pdf_download"):
            return jsonify({"success": False, "error": "Unknown event"}), 400
        candidate_id = str(user.get("id") or user.get("_id") or "")
        db.aptitude_events.insert_one({
            "id": str(uuid.uuid4()),
            "candidateId": candidate_id,
            "sessionId": str(data.get("sessionId") or ""),
            "name": event_name,
            "variant": _get_ab_variant(),
            "createdAt": datetime.now(timezone.utc).isoformat(),
        })
        return jsonify({"success": True, "persisted": True}), 200
    except Exception as e:
        traceback.print_exc()
        return jsonify({"success": False, "error": "An unexpected error occurred"}), 500


@aptitude_bp.route("/api/candidate/aptitude/history", methods=["GET"])
def get_candidate_aptitude_history():
    """Retrieve all past aptitude test attempts for the logged-in candidate."""
    try:
        user, _, _ = get_current_candidate(request)
        if not user:
            return jsonify({"success": False, "error": "Authentication required"}), 401
        candidate_id = str(user.get("id") or user.get("_id"))

        db = get_mongo_db()
        if db is None:
            return jsonify({"attempts": []}), 200

        # Always scoped to the caller — never leak other candidates' test history.
        # Filter terminal statuses in the query itself so stale/abandoned
        # in_progress docs cannot crowd completed attempts out of the limit.
        query = {
            "candidateId": candidate_id,
            "status": {"$in": ["completed", "terminated"]},
        }

        cursor = db.aptitude_sessions.find(query).sort("startedAt", -1).limit(20)
        attempts = []
        for doc in cursor:
            status = str(doc.get("status") or "")
            if status not in ("completed", "terminated"):
                continue

            if status == "terminated":
                # Honest terminal row: never derive or publish a scorecard for
                # an integrity-terminated attempt.
                trust_score = _compute_trust_score(doc.get("telemetry") or {})
                attempts.append({
                    "sessionId": doc.get("sessionId"),
                    "templateTitle": doc.get("templateTitle"),
                    "startedAt": doc.get("startedAt"),
                    "status": "terminated",
                    "dataQuality": {
                        "status": "terminated",
                        "notice": "This assessment was terminated due to repeated integrity violations. No score is reported.",
                    },
                    "score": None,
                    "accuracy": 0,
                    "percentile": None,
                    "percentileBasis": "insufficient_pool",
                    "normPoolSize": 0,
                    "trustScore": trust_score,
                    "integrityVerdict": _integrity_verdict(trust_score),
                    "speedIndex": "Deliberate",
                    "deltaVsPrevious": None,
                    "terminatedReason": doc.get("terminatedReason"),
                })
                continue

            # Same read-time validation as report/PDF so history never shows
            # a stale score derived from an invalid legacy paper.
            published = _published_scorecard(doc, db)
            sc = published or {}
            quality = sc.get("dataQuality") or {}
            unpublished_stored = published is None and bool(doc.get("scorecard"))
            if unpublished_stored:
                quality = {
                    "status": "unavailable",
                    "notice": "Stored report contains no validator-approved questions.",
                }
            attempts.append({
                "sessionId": doc.get("sessionId"),
                "templateTitle": doc.get("templateTitle"),
                "startedAt": doc.get("startedAt"),
                "status": doc.get("status"),
                "dataQuality": quality or None,
                # Incomplete attempts historically reported 0; keep that shape
                # unless a stored (but unpublished) scorecard is being hidden.
                "score": None if unpublished_stored else sc.get("overallScore", 0),
                "accuracy": sc.get("accuracyPercent", 0),
                "percentile": sc.get("percentile"),
                "percentileBasis": sc.get("percentileBasis", "insufficient_pool"),
                "normPoolSize": sc.get("normPoolSize", 0),
                "trustScore": sc.get("trustScore", 100),
                "integrityVerdict": sc.get("integrityVerdict", "clean"),
                "speedIndex": sc.get("speedIndex", "Balanced"),
                "deltaVsPrevious": sc.get("deltaVsPrevious"),
                "terminatedReason": doc.get("terminatedReason"),
            })

        active_attempts = []
        try:
            now = datetime.now(timezone.utc)
            for doc in db.aptitude_sessions.find({
                "candidateId": candidate_id,
                "status": "in_progress",
                "expiresAt": {"$gt": now.isoformat()},
            }).sort("startedAt", -1).limit(5):
                try:
                    expires = datetime.fromisoformat(str(doc.get("expiresAt")).replace("Z", "+00:00"))
                    remaining = max(0, int((expires - now).total_seconds()))
                except (TypeError, ValueError):
                    remaining = 0
                active_attempts.append({
                    "sessionId": doc.get("sessionId"),
                    "templateTitle": doc.get("templateTitle"),
                    "startedAt": doc.get("startedAt"),
                    "expiresAt": doc.get("expiresAt"),
                    "remainingSeconds": remaining,
                    "answered": len(doc.get("answers") or {}),
                    "totalQuestions": len(doc.get("questions") or []),
                })
        except Exception:
            active_attempts = []

        return jsonify({"attempts": attempts, "activeAttempts": active_attempts}), 200

    except Exception as e:
        return jsonify({"error": "An unexpected error occurred"}), 500

