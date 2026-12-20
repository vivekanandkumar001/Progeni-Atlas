"""Session/turn helpers extracted from the interview routes monolith.

Idempotent replay, terminal guards, candidate-safe DTOs, job context and the
deterministic voice-agent rollout. ``app.interview.routes`` re-exports every
name here so existing callers and tests keep working.
"""
from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from flask import g

from app.interview.core.scoring import resolve_recommendation
from core.wallet import is_demo_session

logger = logging.getLogger("progeni_atlas.interview_helpers")


def _find_replayed_answer(history: list[dict] | None, idempotency_key: str) -> dict | None:
    """Return the stored history item that consumed ``idempotency_key``, if any.

    The client (``room/page.tsx``) sends ``answer:{sessionId}:turn-{turnIndex}:q-{qId}``
    on every submit so a network retry can never double-bill the LLM or append the
    same turn twice. A hit here means "this exact answer was already processed" —
    the caller must replay the stored outcome, not re-run the assessment.
    """
    key = (idempotency_key or "").strip()
    if not key:
        return None
    for item in reversed(list(history or [])):
        if not isinstance(item, dict):
            continue
        if str(item.get("idempotency_key") or "") == key:
            return item
    return None


def _resolve_answer_idempotency_key(data: dict | None) -> str:
    """Accept both the room's ``request_id`` and the legacy ``idempotencyKey``.

    The room has always sent ``request_id``; the replay lookup only understood
    ``idempotencyKey``. That mismatch made network retries pay for a second LLM
    assessment. Both names now resolve to the same replay key.
    """
    payload = data if isinstance(data, dict) else {}
    return str(payload.get("idempotencyKey") or payload.get("request_id") or "").strip()


def _is_no_answer_text(value: Any) -> bool:
    """True for timeout/empty placeholders that must never become evidence."""
    text = str(value or "").strip().casefold()
    if not text:
        return True
    if text in {
        "no answer recorded.",
        "no answer recorded",
        "no spoken response recorded.",
        "no spoken response recorded",
        "no response recorded.",
        "no response recorded",
    }:
        return True
    return (
        "no response" in text
        or "time limit" in text
        or "timed out" in text
        or text in {"no", "idk", "pass", "skip", "i don't know", "nothing"}
    )


def _compute_zero_turns(session_doc: dict | None) -> bool:
    """True when no assessable answering turns were recorded.

    Clarifications, timeouts and legacy no-response placeholders are not
    evidence. When a history exists it is authoritative; otherwise the stored
    counter is used. This keeps the service-delivery gate honest for both new
    and legacy sessions.
    """
    if not isinstance(session_doc, dict):
        return True
    answered = session_doc.get("answered_turns")
    if isinstance(answered, int) and answered < 1:
        return True
    history = session_doc.get("history") or []
    if history:
        answer_turns = [
            h for h in history
            if isinstance(h, dict)
            and not h.get("is_clarification")
            and not h.get("unscored")
            and not _is_no_answer_text(h.get("answer"))
        ]
        return len(answer_turns) < 1
    if isinstance(answered, int):
        return answered < 1
    return True


def _map_history_turn_reviews(session_history: list[dict]) -> list[dict]:
    """Map stored history items to the report's turnReviews schema.

    History writer (/answer) stores: scores:{relevance,depth,correctness} (0-10),
    evaluator_feedback, missing_concepts, red_flags, action_decision, intent,
    is_follow_up, is_clarification, timestamp.
    """
    turns: list[dict] = []
    base_ts = None
    for h_item in session_history:
        ts_raw = h_item.get("timestamp")
        if ts_raw:
            try:
                base_ts = datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
                break
            except Exception:
                continue
    for idx, h_item in enumerate(session_history):
        ts_sec = idx * 60
        try:
            if base_ts and h_item.get("timestamp"):
                ts_sec = max(0, int((datetime.fromisoformat(str(h_item["timestamp"]).replace("Z", "+00:00")) - base_ts).total_seconds()))
        except Exception:
            ts_sec = idx * 60
        m, s = divmod(ts_sec, 60)
        raw_scores = h_item.get("scores") or {}

        def _ten(v):
            try:
                return round(max(0.0, min(10.0, float(v))), 1)
            except (TypeError, ValueError):
                return None

        raw_answer = str(h_item.get("answer") or "")
        no_answer = _is_no_answer_text(raw_answer) or bool(h_item.get("unscored"))
        rel = None if no_answer else _ten(raw_scores.get("relevance"))
        dep = None if no_answer else (
            _ten(raw_scores.get("depth")) if raw_scores.get("depth") is not None else rel
        )
        cor = None if no_answer else (
            _ten(raw_scores.get("correctness")) if raw_scores.get("correctness") is not None else rel
        )
        turns.append({
            "turnIndex": h_item.get("turn_index") or (idx + 1),
            "timestampSec": ts_sec,
            "formattedTime": f"{m:02d}:{s:02d}",
            "stage": h_item.get("stage", "technical"),
            "questionAsked": h_item.get("question") or f"Question {idx + 1}",
            "candidateAnswerSummary": raw_answer or "No spoken response recorded.",
            "candidate_code": h_item.get("candidate_code") or "",
            "code_language": h_item.get("code_language") or "python",
            "isFollowUp": bool(h_item.get("is_follow_up")),
            "isClarification": bool(h_item.get("is_clarification")),
            "scores": {"relevance": rel, "depth": dep, "correctness": cor},
            "keyConceptsCovered": h_item.get("covered_concepts") or [],
            "missingConcepts": h_item.get("missing_concepts") or [],
            "redFlags": h_item.get("red_flags") or [],
            "isWeakAnswer": bool((rel is not None and rel < 5.0) or h_item.get("action_decision") == "SWITCH_TOPIC"),
            "evaluatorFeedback": h_item.get("evaluator_feedback") or h_item.get("interviewer_response") or "Evaluated against role standards.",
        })
    return turns


# ---------------------------------------------------------------------------
# Session lifecycle / report derivation helpers (pure unless marked otherwise)
# ---------------------------------------------------------------------------

TERMINAL_SESSION_STATUSES = frozenset({
    "completed", "expired", "cancelled", "canceled", "terminated", "closed", "finished"
})
TERMINAL_SESSION_STATES = frozenset({
    "COMPLETED", "EXPIRED", "CANCELLED", "CANCELED", "TERMINATED", "CLOSED", "FINISHED"
})


def is_terminal_session(session_doc: dict | None) -> bool:
    """True when the session has ended and must never be re-entered."""
    if not isinstance(session_doc, dict):
        return False
    status = str(session_doc.get("status") or "").strip().lower()
    state = str(session_doc.get("state") or "").strip().upper()
    return status in TERMINAL_SESSION_STATUSES or state in TERMINAL_SESSION_STATES


def terminal_session_error(session_doc: dict | None) -> dict | None:
    """JSON error payload for a terminal session, or None if still live."""
    if not is_terminal_session(session_doc):
        return None
    return {
        "error": "This interview session has already ended and cannot be re-entered.",
        "error_code": "SESSION_TERMINAL",
        "status": "expired",
        "sessionId": str((session_doc or {}).get("id") or (session_doc or {}).get("session_id") or ""),
    }


def _turn_deadline_exceeded(session_doc: dict | None, *, grace_seconds: int = 15) -> bool:
    """True when the active question's server-side time limit has passed.

    `grace_seconds` absorbs clock skew and submissions already in flight.
    The /question-timeout path bypasses this check (it advances a question
    that is already expired), see `interview_question_timeout_route`.
    """
    if not isinstance(session_doc, dict):
        return False
    started = session_doc.get("turn_started_at")
    if not started:
        return False
    try:
        duration = int(session_doc.get("question_duration_seconds") or 120)
        t_start = datetime.fromisoformat(str(started).replace("Z", "+00:00"))
        if t_start.tzinfo is None:
            t_start = t_start.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - t_start).total_seconds() > duration + grace_seconds
    except Exception:
        return False


def _requested_question_mismatch(active_q: dict | None, requested_id: Any) -> bool:
    """True when the client answered a question other than the active one.

    Older clients do not send `question_id`; they keep the legacy behaviour.
    """
    requested = str(requested_id or "").strip()
    if not requested:
        return False
    active = str((active_q or {}).get("id") or "").strip()
    return bool(active) and requested != active


def record_terminal_lobby_closure(db, session_id: str, session_doc: dict | None) -> bool:
    """Record a lobby/media closure marker without rewriting session status.

    Completed sessions must remain `completed` so reports, skill insights and
    candidate history still find them. The terminal gate is enforced by the
    409 response; this field is only a best-effort audit marker for re-entry
    attempts. Idempotent via the marker predicate.
    """
    if db is None or not is_terminal_session(session_doc):
        return False
    try:
        result = db.interview_sessions.update_one(
            {
                "$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}],
                "lobby_access_closed_at": {"$exists": False},
            },
            {"$set": {
                "lobby_access_closed_at": datetime.now(timezone.utc).isoformat(),
                "lobby_access_closed_reason": "terminal_session_reentry_blocked",
            }},
            upsert=False,
        )
        return bool(getattr(result, "modified_count", 0))
    except Exception as gate_err:
        logger.warning("[TerminalGate] could not record lobby closure: %s", gate_err)
        return False


_NEUTRAL_ROLE_TITLE = "Interview Session"
_NEUTRAL_COMPANY_NAME = "Not specified"


def _clean_context_value(value, limit: int = 160) -> str:
    text = re.sub(r"\s+", " ", str(value or "").strip()).strip('"\'')
    return text[:limit].strip()


def _role_from_text(text: Any) -> str:
    """Extract a role label from custom instructions or a JD when no field exists."""
    raw = str(text or "")
    if not raw.strip():
        return ""
    match = re.search(
        r"\b(?:job[ _-]?title|role|position|title)\s*[:\-]\s*([^\n,;]{2,120})",
        raw,
        flags=re.IGNORECASE,
    )
    if match:
        return _clean_context_value(match.group(1), 120)
    first_line = next((line.strip() for line in raw.splitlines() if line.strip()), "")
    first_line = re.sub(r"^(?:job description|jd|role)\s*[:\-]\s*", "", first_line, flags=re.IGNORECASE)
    return _clean_context_value(first_line, 120)


def _interview_date_iso(value: Any) -> str | None:
    """Normalise a stored timestamp to timezone-aware ISO/UTC; never use now()."""
    if isinstance(value, datetime):
        dt = value
    else:
        raw = str(value or "").strip()
        if not raw:
            return None
        try:
            dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except (TypeError, ValueError):
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def derive_job_context(session_doc: dict | None) -> dict:
    """Derive the report's jobContext entirely from stored session/config data.

    No fabricated role, company, duration or date. Missing values stay neutral;
    interviewDate comes only from started_at / finished_at / created_at.
    """
    session = session_doc if isinstance(session_doc, dict) else {}
    config = session.get("config") if isinstance(session.get("config"), dict) else {}
    custom_instructions = (
        config.get("custom_instructions")
        or config.get("customInstructions")
        or session.get("custom_instructions")
        or config.get("instructions")
    )
    job_description = (
        config.get("job_description")
        or config.get("jobDescription")
        or session.get("job_description")
        or session.get("jd")
    )

    role = (
        session.get("job_title")
        or session.get("role_title")
        or session.get("target_position")
        or config.get("job_role")
        or config.get("role_title")
        or config.get("job_title")
    )
    if not role and custom_instructions:
        role = _role_from_text(custom_instructions)
    if not role and job_description:
        role = _role_from_text(job_description)
    role = _clean_context_value(role) or _NEUTRAL_ROLE_TITLE

    company = (
        session.get("company_name")
        or session.get("companyName")
        or session.get("org_name")
        or session.get("organization_name")
        or config.get("company_name")
        or session.get("org_id")
        or session.get("organization_id")
    )
    company = _clean_context_value(company) or _NEUTRAL_COMPANY_NAME

    duration_raw = (
        session.get("duration_minutes")
        or session.get("durationMinutes")
        or config.get("duration_minutes")
    )
    if duration_raw is None and config.get("max_duration_seconds") is not None:
        try:
            duration_raw = float(config["max_duration_seconds"]) / 60.0
        except (TypeError, ValueError):
            duration_raw = None
    duration_minutes = None
    if duration_raw is not None:
        try:
            parsed_duration = float(duration_raw)
            if parsed_duration > 0:
                duration_minutes = int(round(parsed_duration))
        except (TypeError, ValueError):
            duration_minutes = None

    interview_date = (
        _interview_date_iso(session.get("started_at"))
        or _interview_date_iso(session.get("finished_at"))
        or _interview_date_iso(session.get("created_at"))
    )

    return {
        "roleTitle": role,
        "companyName": company,
        "interviewDate": interview_date,
        "durationMinutes": duration_minutes,
    }


def _candidate_session_summary(session_meta: dict) -> dict:
    """Minimal, candidate-safe session DTO for passive report/metadata reads.

    Omits internal ids, recruiter/org ids, proctoring payloads and engineering
    notes. Scores and recommendations are only returned when the session has at
    least one genuinely scored answer, and the recommendation is re-derived
    from the score through the shared contract.
    """
    session_meta = session_meta if isinstance(session_meta, dict) else {}
    context = derive_job_context(session_meta)
    session_id = str(session_meta.get("id") or session_meta.get("session_id") or session_meta.get("_id") or "")
    config = session_meta.get("config") if isinstance(session_meta.get("config"), dict) else {}

    score_raw = None
    for key in ("overall_score", "total_score", "score"):
        if session_meta.get(key) is not None:
            score_raw = session_meta.get(key)
            break

    score = None
    recommendation = None
    if score_raw is not None and session_has_scored_answers(session_meta):
        try:
            score = round(float(score_raw), 1)
            recommendation = resolve_recommendation(score, source=session_meta)
        except (TypeError, ValueError):
            score = None

    is_demo = is_demo_session({**session_meta, "config": config})

    return {
        "id": session_id,
        "sessionId": session_id,
        "status": session_meta.get("status"),
        "state": session_meta.get("state"),
        "job_title": context["roleTitle"],
        "roleTitle": context["roleTitle"],
        "company_name": context["companyName"],
        "companyName": context["companyName"],
        "interviewDate": context["interviewDate"],
        "duration_minutes": context["durationMinutes"],
        "durationMinutes": context["durationMinutes"],
        "scheduled_at": session_meta.get("scheduled_at") or session_meta.get("scheduled_time"),
        "started_at": session_meta.get("started_at"),
        "ended_at": session_meta.get("ended_at"),
        "finished_at": session_meta.get("finished_at"),
        "created_at": session_meta.get("created_at"),
        "candidate_name": session_meta.get("candidate_name") or session_meta.get("full_name"),
        "overall_score": score,
        "total_score": score,
        "final_recommendation": recommendation,
        "recommendation": recommendation,
        "isPractice": bool(config.get("is_practice") or session_meta.get("is_practice") or session_meta.get("session_type") in ("mock", "practice")),
        "isDemo": is_demo,
        "demoNumber": config.get("demo_number") or session_meta.get("demo_number"),
    }


def _candidate_scorecard_payload(scorecard: dict) -> dict:
    """Strip internal scorecard machinery from a candidate-facing response."""
    scorecard = scorecard if isinstance(scorecard, dict) else {}
    allowed = (
        "status",
        "overall_score",
        "recommendation",
        "executive_summary",
        "strengths",
        "concerns",
        "model_used",
        "generated_at",
        "competencies",
        "overall_parameter_scores",
    )
    return {key: scorecard[key] for key in allowed if key in scorecard}


def _caller_is_internal() -> bool:
    """Admin/recruiter callers may see operational fields; candidates may not."""
    try:
        role = str((getattr(g, "user", None) or {}).get("role", "")).casefold()
    except Exception:
        role = ""
    return role in {"admin", "org_admin", "super_admin", "recruiter", "hr"}


def _turn_has_scored_answer(turn: dict) -> bool:
    """A turn is real evidence only if it has a candidate answer and a score."""
    if not isinstance(turn, dict) or turn.get("isClarification"):
        return False
    if _is_no_answer_text(turn.get("candidateAnswerSummary")):
        return False
    scores = turn.get("scores") if isinstance(turn.get("scores"), dict) else {}
    return any(isinstance(scores.get(key), (int, float)) for key in ("relevance", "depth", "correctness"))


def session_has_scored_answers(session_doc: dict | None) -> bool:
    """Shared gate for scorecard, report and finish: actual scored answers only."""
    if _compute_zero_turns(session_doc):
        return False
    history = (session_doc or {}).get("history") or []
    return any(_turn_has_scored_answer(turn) for turn in _map_history_turn_reviews(history))


def _scored_history_turns(history: list[dict] | None) -> list[dict]:
    """Only real answered turns may contribute to averages or evidence.

    Uses the same mapped-review gate as /finish and /report, so legacy timeout
    placeholders and unscored turns cannot leak into the scorer's fallbacks.
    """
    rows = [h for h in (history or []) if isinstance(h, dict)]
    reviewed = _map_history_turn_reviews(rows)
    return [
        turn for turn, review in zip(rows, reviewed)
        if _turn_has_scored_answer(review)
    ]


def _candidate_evidence_snippet(turn: dict, limit: int = 180) -> str:
    """Candidate answer first, evaluator feedback second — never question/stage."""
    answer = str((turn or {}).get("answer") or "").strip()
    if answer and answer not in ("No answer recorded.", "No spoken response recorded."):
        return answer[:limit]
    return str((turn or {}).get("evaluator_feedback") or "").strip()[:limit]


def _drop_no_answer_evidence(items: list[str], history: list[dict]) -> list[str]:
    """Remove cached strengths that quote a timeout/no-answer placeholder."""
    snippets = {
        str(h.get("answer") or "").strip()
        for h in (history or [])
        if isinstance(h, dict) and _is_no_answer_text(h.get("answer"))
    }
    snippets.discard("")
    return [
        item for item in (items or [])
        if not any(snippet in str(item) for snippet in snippets)
    ]




def legacy_room_enabled() -> bool:
    """Whether the turn-based legacy /room stays available as a fallback.

    The realtime /room-agent is canonical and defaults to active. Set
    ``LEGACY_INTERVIEW_ROOM_ENABLED=true`` only as an emergency rollback.
    """
    raw = os.environ.get("LEGACY_INTERVIEW_ROOM_ENABLED")
    if raw is None:
        return False
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _rollout_bucket(session_id: str) -> int:
    import hashlib

    return int(hashlib.sha1(str(session_id).encode("utf-8")).hexdigest()[:8], 16) % 100


def _voice_agent_enabled(session_id: str, session_doc: dict | None, mode: str) -> bool:
    """Determine whether the canonical realtime agent room is active.

    Explicit per-session ``config.voice_agent`` wins. When the legacy room is
    retired (default), the canonical agent room is active unless explicitly
    disabled at the session level. When ``LEGACY_INTERVIEW_ROOM_ENABLED=true``,
    deterministic percentage rollout gates traffic via ``AGENT_VOICE_LOOP``.
    """
    config = (session_doc or {}).get("config") or {}
    override = config.get("voice_agent")
    if override is not None:
        return bool(override)
    if not legacy_room_enabled():
        return True
    if (os.environ.get("AGENT_VOICE_LOOP") or "").strip().lower() not in ("1", "true", "yes", "on"):
        return False
    if str(mode) == "practice":
        env_name = "AGENT_PRACTICE_ROLLOUT_PERCENT"
    else:
        env_name = "AGENT_REAL_ROLLOUT_PERCENT"
    try:
        percent = max(0, min(100, int(os.environ.get(env_name, "0") or 0)))
    except ValueError:
        percent = 0
    if percent <= 0:
        return False
    if percent >= 100:
        return True
    return _rollout_bucket(session_id) < percent
