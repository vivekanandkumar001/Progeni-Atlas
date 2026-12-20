"""Internal API for the realtime agent runtime.

The agent never writes interview state directly to Mongo. It calls these
endpoints with a shared service token, and Flask keeps the turn bookkeeping,
terminal guards, scorecard and billing in one place.

Endpoints (all require ``X-Agent-Service-Token`` matching
``AGENT_SERVICE_TOKEN``):

    GET  /api/internal/agent/session/<id>     - contract + turn context
    POST /api/internal/agent/turn/<id>        - commit one assessed turn
    POST /api/internal/agent/proctoring/<id>  - record a disclosed event
    POST /api/internal/agent/end/<id>         - close the session
"""
from __future__ import annotations

import hmac
import logging
import os
from datetime import datetime, timezone
from functools import wraps

from flask import Blueprint, jsonify, request
from pydantic import ValidationError

from core.db import get_mongo_db
from core.wallet import settle_interview_billing_completion
from app.interview.adaptive_plan import (
    choose_focus,
    extension_question,
    extra_question_count,
    looks_like_question,
    remaining_seconds,
    should_extend,
    time_based_plan_enabled,
)
from app.interview.services.agent_payloads import AgentTurnPayload
from app.interview.services.contract import build_interview_contract
from app.interview.services.scorecard import generate_dynamic_scorecard
from app.interview.session_helpers import (
    _requested_question_mismatch,
    _turn_deadline_exceeded,
    terminal_session_error,
)

agent_bp = Blueprint("agent_bp", __name__)

logger = logging.getLogger("progeni_atlas.agent_routes")

from core.constants import DISCLOSED_PROCTORING_EVENTS

DISCLOSED_COUNTER_EVENTS = DISCLOSED_PROCTORING_EVENTS


def _synthesize_adaptive_follow_up(session: dict, history_item: dict, focus_label: str) -> str:
    """One deeper follow-up when the planned arc ends but time remains."""
    try:
        from app.interview.services.questions import synthesize_conversational_next_question

        text = synthesize_conversational_next_question(
            cand_name=session.get("candidate_name") or "Candidate",
            previous_answer=str(history_item.get("answer") or ""),
            acknowledgement=str(history_item.get("interviewer_response") or ""),
            next_stage=focus_label or "Follow-up",
            planned_focus=(
                f"Ask one deeper, concrete follow-up for the {focus_label} competency, "
                "using the candidate's last answer: a trade-off, a failure mode, or a "
                "metric they could have measured."
            ),
            job_title=session.get("job_title") or session.get("role_title") or "Software Engineer",
        )
        return str(text or "").strip()
    except Exception as exc:  # noqa: BLE001
        logger.debug("adaptive follow-up synthesis failed: %s", exc)
        return ""


def async_scorecard_enabled() -> bool:
    """Queue the final-turn scorecard instead of blocking the agent commit."""
    return (os.environ.get("AGENT_ASYNC_SCORECARD") or "").strip().lower() in (
        "1", "true", "yes", "on",
    )


def require_service_token(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        expected = (os.environ.get("AGENT_SERVICE_TOKEN") or "").strip()
        if not expected:
            return jsonify({
                "error": "Agent service is not configured.",
                "error_code": "agent_not_configured",
            }), 503
        provided = (request.headers.get("X-Agent-Service-Token") or "").strip()
        if not hmac.compare_digest(expected, provided):
            return jsonify({"error": "Unauthorized"}), 401
        return view(*args, **kwargs)

    return wrapper


def _session_query(session_id: str) -> dict:
    return {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]}


def _load_session(db, session_id: str):
    if db is None:
        return None
    return db.interview_sessions.find_one(_session_query(session_id))


def _resolve_next_turn(*, current_turn: int, total_turns: int, finished: bool) -> tuple[int, bool]:
    """Advance one core turn, or finish when the arc is exhausted.

    A pending probe is handled by the probe branch before this runs, so
    ``next_turn`` past the last question always means the interview is over.
    """
    next_turn = current_turn if finished else current_turn + 1
    if not finished and next_turn > int(total_turns):
        return current_turn, True
    return next_turn, bool(finished)


@agent_bp.route("/api/internal/agent/session/<session_id>", methods=["GET"])
@require_service_token
def agent_session_context(session_id):
    try:
        db = get_mongo_db()
        session = _load_session(db, session_id)
        if not session:
            return jsonify({"error": "Interview session not found."}), 404
        terminal = terminal_session_error(session)
        if terminal:
            return jsonify(terminal), 409
        turn_index = int(session.get("turn_index") or 1)
        contract = build_interview_contract(
            session_id, session, turn_index, session.get("state") or "QUESTION_READY"
        )
        return jsonify({
            "session_id": session_id,
            "contract": contract,
            "config": session.get("config") or {},
            "candidate_name": session.get("candidate_name") or session.get("full_name"),
            "job_title": session.get("job_title") or session.get("role_title"),
            "skills": list(session.get("skills") or session.get("resume_skills") or []),
            "resume_skills": list(session.get("resume_skills") or session.get("skills") or []),
            "pending_probe": session.get("pending_probe"),
            "probe_counts": session.get("probe_counts") or {},
            "clarification_counts": session.get("clarification_counts") or {},
            "answered_turns": int(session.get("answered_turns") or 0),
            "difficulty_level": int(session.get("difficulty_level") or 2),
            "mode": contract.get("mode"),
        }), 200
    except Exception:
        return jsonify({"error": "An unexpected error occurred"}), 500


@agent_bp.route("/api/internal/agent/turn/<session_id>", methods=["POST"])
@require_service_token
def agent_commit_turn(session_id):
    try:
        db = get_mongo_db()
        data = request.get_json(silent=True) or {}
        try:
            AgentTurnPayload.model_validate(data)
        except ValidationError as exc:
            return jsonify({
                "error": "Invalid agent turn payload.",
                "error_code": "INVALID_AGENT_PAYLOAD",
                "details": exc.errors(include_url=False)[:5],
            }), 400
        session = _load_session(db, session_id)
        if not session:
            return jsonify({"error": "Interview session not found."}), 404

        idempotency_key = str(data.get("idempotency_key") or "").strip()
        history = list(session.get("history") or [])
        if idempotency_key:
            for item in history:
                if isinstance(item, dict) and item.get("idempotency_key") == idempotency_key:
                    contract = build_interview_contract(
                        session_id, session, int(session.get("turn_index") or 1),
                        session.get("state") or "QUESTION_READY",
                    )
                    return jsonify({**contract, "finished": False, "idempotent_replay": True}), 200

        terminal = terminal_session_error(session)
        if terminal:
            return jsonify(terminal), 409

        if not bool(data.get("is_timeout")) and _turn_deadline_exceeded(session):
            return jsonify({
                "error": "The time limit for this question has passed.",
                "error_code": "question_expired",
            }), 409

        questions = list(session.get("questions") or [])
        if not questions:
            return jsonify({"error": "No interview questions are available for this session."}), 409
        current_turn = max(1, min(int(session.get("turn_index") or 1), len(questions)))
        core_q = questions[current_turn - 1]

        pending_probe = session.get("pending_probe") or None
        if isinstance(pending_probe, dict) and pending_probe.get("text"):
            active_q = {
                "id": pending_probe.get("id") or f"{core_q.get('id')}-f1",
                "prompt_text": pending_probe.get("text"),
            }
            is_follow_up = True
        else:
            active_q = core_q
            is_follow_up = False

        if _requested_question_mismatch(active_q, data.get("question_id")):
            return jsonify({
                "error": "This answer belongs to a different question. Reload the active question and retry.",
                "error_code": "QUESTION_STALE",
                "question_id": active_q.get("id"),
                "question": active_q.get("prompt_text"),
                "turn_index": current_turn,
            }), 409

        scores = data.get("scores") if isinstance(data.get("scores"), dict) else None
        decision = str(data.get("decision") or "PASS").upper()
        probe = data.get("probe") if isinstance(data.get("probe"), dict) else None
        finished = bool(data.get("finished"))
        now_iso = datetime.now(timezone.utc).isoformat()

        history_item = {
            "turn_index": current_turn,
            "question": active_q.get("prompt_text"),
            "answer": str(data.get("answer") or "")[:8000],
            "interviewer_response": str(data.get("interviewer_line") or "")[:1000],
            "evaluator_feedback": str(data.get("notes") or "")[:1200],
            "missing_concepts": data.get("missing_concepts") or [],
            "red_flags": data.get("red_flags") or [],
            "action_decision": decision,
            "intent": str(data.get("intent") or "answer"),
            "scores": scores,
            "unscored": bool(data.get("unscored")),
            "is_timeout": bool(data.get("is_timeout")),
            "is_follow_up": is_follow_up,
            "idempotency_key": idempotency_key or None,
            "agent": True,
            "telemetry": data.get("telemetry") if isinstance(data.get("telemetry"), dict) else None,
            "model_used": (str(data.get("model_used") or "").strip() or None),
            "server_timings": data.get("server_timings") or None,
        }

        update_fields = {
            "id": session_id,
            "session_id": session_id,
            "last_interviewer_response": history_item["interviewer_response"],
            "turn_started_at": now_iso,
            "question_duration_seconds": 120,
            "updated_at": now_iso,
        }
        probe_counts = dict(session.get("probe_counts") or {})
        if probe and not is_follow_up and decision == "PROBE_FURTHER":
            turn_key = str(current_turn)
            probe_counts[turn_key] = int(probe_counts.get(turn_key, 0)) + 1
            update_fields.update({
                "pending_probe": {
                    "id": probe.get("id") or f"{core_q.get('id') or 'q'}-f{probe_counts[turn_key]}",
                    "text": str(probe.get("question") or "")[:1000],
                    "of_turn": current_turn,
                    "stage": core_q.get("stage", "intro"),
                    "dimension": probe.get("dimension") or "depth",
                    "anchored_on": probe.get("anchored_on") or "",
                    "rationale": probe.get("rationale") or "",
                    "expected_concepts": list(core_q.get("expected_concepts") or []),
                    "asked_at": now_iso,
                },
                "probe_counts": probe_counts,
                "state": "QUESTION_READY",
                "status": "in_progress",
            })
        else:
            next_turn, finished = _resolve_next_turn(
                current_turn=current_turn,
                total_turns=len(questions),
                finished=finished,
            )
            bridged = str(data.get("next_question_text") or "").strip()
            if bridged and not finished and next_turn - 1 < len(questions):
                questions[next_turn - 1]["prompt_text"] = bridged
            # Time-based plan: the planned arc is a minimum, not a cap. When it
            # is exhausted but the interview clock still has room, append one
            # bounded follow-up and keep going. The time limit stays the hard
            # bound; INTERVIEW_MAX_EXTRA_QUESTIONS stops a broken clock looping.
            if (
                finished
                and time_based_plan_enabled()
                and should_extend(
                    remaining=remaining_seconds(session),
                    extra_count=extra_question_count(questions),
                    has_question_text=True,
                )
            ):
                focus_phase, focus_label = choose_focus(questions, current_turn)
                from_agent = looks_like_question(bridged)
                follow_up = (
                    bridged
                    if from_agent
                    else _synthesize_adaptive_follow_up(session, history_item, focus_label)
                )
                if follow_up:
                    questions.append(
                        extension_question(
                            session_id=session_id,
                            index=extra_question_count(questions) + 1,
                            text=follow_up,
                            stage=focus_label,
                            phase=focus_phase,
                            target_competency=focus_label,
                            source="agent" if from_agent else "synthesized",
                        )
                    )
                    next_turn = len(questions)
                    finished = False
            difficulty_level = int(session.get("difficulty_level") or 2)
            if scores and str(core_q.get("phase") or "") == "technical_core":
                try:
                    from app.interview.core.arc import adjust_difficulty

                    difficulty_level = adjust_difficulty(difficulty_level, scores)
                except Exception as exc:
                    logger.debug("agent_commit_turn: adjust_difficulty failed: %s", exc)
            update_fields.update({
                "pending_probe": None,
                "probe_counts": probe_counts,
                "turn_index": next_turn,
                "difficulty_level": difficulty_level,
                "answered_turns": int(session.get("answered_turns") or 0) + (1 if scores else 0),
                "state": "COMPLETED" if finished else "QUESTION_READY",
                "status": "completed" if finished else "in_progress",
                "questions": questions,
            })

        db.interview_sessions.update_one(
            _session_query(session_id),
            {"$set": update_fields, "$push": {"history": history_item}},
            upsert=False,
        )
        session = _load_session(db, session_id)
        if finished:
            try:
                if session:
                    settle_interview_billing_completion(session_id, session)
            except Exception as settle_err:
                logger.warning("agent_commit_turn: billing settlement failed: %s", settle_err)
            async_scorecard = async_scorecard_enabled()
            if async_scorecard and db is not None:
                try:
                    from app.interview.worker import enqueue_scorecard_job

                    enqueue_scorecard_job(db, session_id, reason="agent_turn_final")
                except Exception:
                    generate_dynamic_scorecard(session_id, session, request)
            else:
                generate_dynamic_scorecard(session_id, session, request)

        if not finished:
            # Bounded, default-off re-plan of future questions only. It never
            # raises and never blocks the committed turn.
            try:
                from app.interview.core.replan import replan_session

                replan_session(db, session_id)
            except Exception as exc:
                logger.debug("agent_commit_turn: replan_session failed: %s", exc)

        contract = build_interview_contract(
            session_id,
            session,
            int((session or {}).get("turn_index") or current_turn),
            "COMPLETED" if finished else "QUESTION_READY",
        )
        return jsonify({
            **contract,
            "finished": finished,
            "outcome": "PASSED" if finished else ("FOLLOW_UP" if probe else "CONTINUE"),
        }), 200
    except Exception:
        return jsonify({"error": "An unexpected error occurred"}), 500


@agent_bp.route("/api/internal/agent/proctoring/<session_id>", methods=["POST"])
@require_service_token
def agent_record_proctoring(session_id):
    try:
        db = get_mongo_db()
        data = request.get_json(silent=True) or {}
        event_type = str(data.get("event_type") or "unknown")[:64]
        if db is not None:
            if event_type in DISCLOSED_COUNTER_EVENTS:
                db.proctoring_events.insert_one({
                    "session_id": session_id,
                    "event_type": event_type,
                    "detail": str(data.get("detail") or "")[:500],
                    "metadata": data.get("metadata") if isinstance(data.get("metadata"), dict) else None,
                    "source": "agent",
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                })
            # Mirror the event into the unified interviewer experience gate.
            from core.experience import record_proctoring_capability

            record_proctoring_capability(db, session_id, event_type, source="agent")
        count = 0
        if db is not None:
            count = db.proctoring_events.count_documents({
                "session_id": session_id,
                "event_type": {"$in": list(DISCLOSED_COUNTER_EVENTS)},
            })
        return jsonify({
            "success": True,
            "warningCount": count,
            "flagged": count >= 5,
            "terminated": False,
        }), 200
    except Exception:
        return jsonify({"warningCount": 0, "flagged": False, "terminated": False}), 200


@agent_bp.route("/api/internal/agent/end/<session_id>", methods=["POST"])
@require_service_token
def agent_end_session(session_id):
    try:
        db = get_mongo_db()
        session = _load_session(db, session_id)
        if not session:
            return jsonify({"error": "Interview session not found."}), 404
        if terminal_session_error(session):
            return jsonify({"finished": True, "already_terminal": True}), 200
        now_iso = datetime.now(timezone.utc).isoformat()
        db.interview_sessions.update_one(
            _session_query(session_id),
            {"$set": {
                "state": "COMPLETED",
                "status": "completed",
                "finished_at": now_iso,
                "updated_at": now_iso,
            }},
            upsert=False,
        )
        session = _load_session(db, session_id)
        try:
            if session:
                settle_interview_billing_completion(session_id, session)
        except Exception as settle_err:
            logger.warning("agent_end_session: billing settlement failed: %s", settle_err)
        generate_dynamic_scorecard(session_id, session, request)
        return jsonify({"finished": True, "already_terminal": False}), 200
    except Exception:
        return jsonify({"error": "An unexpected error occurred"}), 500
