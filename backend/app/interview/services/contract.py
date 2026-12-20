"""Server-authoritative interview contract.

Extracted from ``app/interview/routes.py`` (Stage 2 of the routes split).
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from core.db import get_mongo_db

from app.interview.services.questions import generate_dynamic_session_questions
from app.interview.services.scorecard import generate_dynamic_scorecard
from app.interview.session_helpers import _voice_agent_enabled, legacy_room_enabled

logger = logging.getLogger("progeni_atlas.interview_contract")


def get_session_questions_data(session_id, req=None):
    """Generate or retrieve assessment questions dynamically tailored to the session role and candidate's verified skills."""
    db = get_mongo_db()
    session_doc = None
    if db is not None and session_id:
        try:
            session_doc = db.interview_sessions.find_one({"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]})
        except Exception:
            session_doc = None

    # Return existing persisted questions if already created for this session
    if session_doc and isinstance(session_doc.get("questions"), list) and len(session_doc["questions"]) > 0:
        persisted = session_doc["questions"]
        # If the persisted questions contain the old robotic fallback strings, re-synthesize them dynamically with Gemini
        is_old_robotic = any(
            "Architect an edge-rendered web application" in str(q.get("prompt_text", "")) or
            "To get us started, walk me through how you structured client-server data flow" in str(q.get("prompt_text", ""))
            for q in persisted
        )
        if not is_old_robotic:
            return persisted

    questions = generate_dynamic_session_questions(session_id, session_doc, req)

    # Persist in session doc so questions remain immutable and consistent across turns
    if db is not None and session_id:
        try:
            db.interview_sessions.update_one(
                {"$or": [{"id": session_id}, {"session_id": session_id}]},
                {"$set": {
                    "questions": questions,
                    "stages": [q["stage"] for q in questions]
                }}
            )
        except Exception as exc:
            logger.debug("get_session_questions_data: update_one failed: %s", exc)

    return questions


def build_interview_contract(session_id, session_doc=None, current_turn=1, state="QUESTION_READY"):
    """Single server-authoritative interview contract matching frontend InterviewContract."""
    questions = get_session_questions_data(session_id)
    total_turns = len(questions)

    current_turn = max(1, min(current_turn, total_turns))
    q_idx = current_turn - 1
    current_q = questions[q_idx] if q_idx < len(questions) else questions[-1]

    mode = "practice"
    language = "en"
    if session_doc and isinstance(session_doc.get("config"), dict):
        mode = "practice" if session_doc["config"].get("is_practice") else "real"
        language = str(session_doc["config"].get("language") or "en")
    elif session_doc and session_doc.get("session_type") == "mock":
        mode = "practice"

    status = (session_doc and session_doc.get("status")) or "in_progress"
    answered_turns = (session_doc and session_doc.get("answered_turns")) or (current_turn - 1)
    is_finished = status == "completed" or state == "COMPLETED"
 
    # Practice session is fixed at 10 minutes.
    # Real interview duration is recruiter-decided (stored on session_doc or job_profile, default 30 minutes).
    if mode == "practice":
        duration_minutes = 10
    else:
        recruiter_duration = session_doc and (session_doc.get("duration_minutes") or session_doc.get("durationMinutes"))
        duration_minutes = int(recruiter_duration) if recruiter_duration else 30

    total_allowed_seconds = duration_minutes * 60
    remaining_time = total_allowed_seconds
    # Session clock starts only when the candidate actually starts (started_at).
    # A recruiter-scheduled session that never started must never auto-expire,
    # no matter how old its created_at is.
    if session_doc and session_doc.get("started_at"):
        try:
            base_time = session_doc.get("started_at")
            created_dt = datetime.fromisoformat(str(base_time).replace("Z", "+00:00"))
            elapsed = (datetime.now(timezone.utc) - created_dt).total_seconds()
            remaining_time = max(0, int(total_allowed_seconds - elapsed))
        except Exception:
            remaining_time = total_allowed_seconds
    else:
        remaining_time = total_allowed_seconds

    # Global Hard Cap: When total session time reaches 0, auto-complete the interview —
    # ONLY if at least one turn was answered (service was delivered).
    if remaining_time <= 0:
        _answered_now = answered_turns or 0
        if _answered_now >= 1:
            is_finished = True
            state = "COMPLETED"
            status = "completed"
        else:
            is_finished = True
            state = "EXPIRED"
            status = "expired"
        if session_doc and session_doc.get("status") not in ("completed", "expired"):
            db_conn = get_mongo_db()
            if db_conn is not None:
                try:
                    if (answered_turns or 0) >= 1:
                        db_conn.interview_sessions.update_one(
                            {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]},
                            {"$set": {
                                "status": "completed",
                                "state": "COMPLETED",
                                "completed_reason": "session_time_expired",
                                "updated_at": datetime.now(timezone.utc).isoformat()
                            }}
                        )
                        generate_dynamic_scorecard(session_id, session_doc)
                    else:
                        # Zero answered turns: never marked COMPLETED or scored.
                        db_conn.interview_sessions.update_one(
                            {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]},
                            {"$set": {
                                "status": "expired",
                                "state": "EXPIRED",
                                "completed_reason": "session_expired_no_attempt",
                                "updated_at": datetime.now(timezone.utc).isoformat()
                            }}
                        )
                except Exception as exp_err:
                    print(f"[build_interview_contract session expiration warning] {exp_err}")

    # A pending follow-up probe becomes the active question without advancing
    # the core turn counter. The probe is cleared as soon as it is answered.
    pending_probe = None
    if session_doc and isinstance(session_doc, dict):
        stored_probe = session_doc.get("pending_probe")
        if isinstance(stored_probe, dict) and stored_probe.get("text"):
            pending_probe = stored_probe
    probe_active = bool(pending_probe) and not is_finished
    active_q = current_q
    if probe_active:
        active_q = {
            "id": pending_probe.get("id") or f"{current_q.get('id') or f'q{current_turn}'}-f1",
            "prompt_text": pending_probe.get("text"),
            "stage": pending_probe.get("stage") or current_q.get("stage"),
            "expected_concepts": pending_probe.get("expected_concepts") or current_q.get("expected_concepts") or [],
            "is_follow_up": True,
        }

    # Per-question time limit calculation (120 seconds = 2 minutes default)
    question_duration = int(session_doc.get("question_duration_seconds") or 120) if session_doc else 120
    question_remaining = question_duration
    if session_doc and session_doc.get("turn_started_at"):
        try:
            t_start = datetime.fromisoformat(str(session_doc["turn_started_at"]).replace("Z", "+00:00"))
            q_elapsed = (datetime.now(timezone.utc) - t_start).total_seconds()
            question_remaining = max(0, int(question_duration - q_elapsed))
        except Exception:
            question_remaining = question_duration
    else:
        question_remaining = question_duration

    stages = [q.get("stage", f"Stage {i+1}") for i, q in enumerate(questions)]
    curr_stage = current_q.get("stage", "intro") if not is_finished else "Completed"
    # Phase-aware arc metadata: drives the UI stepper and unscored handling
    active_phase = str(active_q.get("phase") or "").strip().lower() if not probe_active else "probe"
    phase_index = 0
    for _i, _q in enumerate(questions):
        if str(_q.get("phase") or "").lower() == active_phase:
            phase_index = _i + 1
            break
    phase_labels = {"warm_open": "Warm Open", "rapport": "Context & Background", "technical_core": "Technical Core", "behavioral": "How You Work", "candidate_questions": "Your Turn", "close": "Wrap Up", "probe": "Follow-up"}
    if probe_active:
        curr_stage = f"{curr_stage} Â· Follow-up"

    return {
        "session_id": session_id,
        "state": "COMPLETED" if is_finished else state,
        "status": "completed" if is_finished else status,
        "mode": mode,
        "language": language,
        "current_stage": curr_stage,
        "stages": stages,
        "turn": current_turn,
        "turn_index": current_turn if not is_finished else total_turns,
        "total_turns": total_turns,
        "answered_turns": answered_turns,
        "question_id": active_q.get("id") if not is_finished else None,
        "question": active_q.get("prompt_text") if not is_finished else None,
        "is_follow_up": probe_active,
        "interviewer_response": (session_doc and session_doc.get("last_interviewer_response")),
        "can_answer": (not is_finished) and state in ["QUESTION_READY", "LISTENING", "CANDIDATE_RESPONDING"],
        "remaining_time_seconds": remaining_time,
        "question_remaining_seconds": question_remaining if not is_finished else 0,
        "question_duration_seconds": question_duration,
        "duration_minutes": duration_minutes,
        "phase": {
            "id": active_phase,
            "label": phase_labels.get(active_phase, curr_stage),
            "index": phase_index,
            "scored": active_phase not in ("warm_open", "candidate_questions", "close", "probe"),
            "goal": None,
        },
        "proctoring_status": "completed" if is_finished else "active",
        "voice_agent": _voice_agent_enabled(session_id, session_doc, mode),
        "legacy_room_enabled": legacy_room_enabled(),
        "finished": is_finished,
        "history": (session_doc and session_doc.get("history")) or []
    }
