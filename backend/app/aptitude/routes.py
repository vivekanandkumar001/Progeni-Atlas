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

from app.aptitude.report_html import render_aptitude_report_html
from app.aptitude.scoring import (
    _as_count,
    _compute_trust_score,
    _finalize_aptitude_scoring,
    _integrity_verdict,
    _norm_pool_min,
    _published_scorecard,
    _servable_public_questions,
    _validated_paper_doc,
    _with_penalty_fields,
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
    """Resolve an aptitude test session strictly for its owner."""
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
    if role == "super_admin":
        return doc, user, None
    if cand_id and cand_id == uid:
        return doc, user, None
    return None, user, (jsonify({"error": "You do not have access to this test session"}), 403)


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

        return render_aptitude_report_html(session_id, doc, scorecard), 200, {"Content-Type": "text/html; charset=utf-8"}
    except Exception:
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
            published = _published_scorecard(doc, db, include_norm_pool=False)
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

