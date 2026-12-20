"""Authoritative interview-turn context from the Flask internal API.

The agent must never grade against a question/context supplied by the browser:
a candidate controls their client and could swap the question text while keeping
the real ``question_id``. ``resolve_question_context`` fetches the active turn
from ``GET /api/internal/agent/session/<id>`` and returns it only when the
server's active ``question_id`` matches the requested one.
"""
from __future__ import annotations

import httpx

SESSION_PATH = "/api/internal/agent/session/{session_id}"


async def fetch_session_context(
    session_id: str,
    *,
    base_url: str,
    service_token: str,
    client: httpx.AsyncClient | None = None,
) -> dict | None:
    """Return the internal session payload, or None on any failure."""
    base = str(base_url or "").rstrip("/")
    token = str(service_token or "").strip()
    if not base or not token or not session_id:
        return None
    owns_client = client is None
    client = client or httpx.AsyncClient(timeout=5.0)
    try:
        response = await client.get(
            f"{base}{SESSION_PATH.format(session_id=session_id)}",
            headers={"X-Agent-Service-Token": token},
        )
        if response.status_code != 200:
            return None
        data = response.json()
        return data if isinstance(data, dict) else None
    except Exception:
        return None
    finally:
        if owns_client:
            await client.aclose()


def build_turn_context(data: dict | None, question_id: str) -> dict | None:
    """Map the internal payload to VoiceLoop context for the active question.

    Returns None when the server does not consider ``question_id`` active.
    """
    payload = data if isinstance(data, dict) else {}
    contract = payload.get("contract") if isinstance(payload.get("contract"), dict) else {}
    active_id = str(contract.get("question_id") or "").strip()
    if not active_id or active_id != str(question_id or "").strip():
        return None
    question = str(contract.get("question") or "").strip()
    if not question:
        return None

    config = payload.get("config") if isinstance(payload.get("config"), dict) else {}
    probe = payload.get("pending_probe") if isinstance(payload.get("pending_probe"), dict) else {}
    probe_counts = payload.get("probe_counts") if isinstance(payload.get("probe_counts"), dict) else {}
    clarification_counts = (
        payload.get("clarification_counts")
        if isinstance(payload.get("clarification_counts"), dict)
        else {}
    )
    try:
        turn_index = int(contract.get("turn") or contract.get("turn_index") or 1)
    except (TypeError, ValueError):
        turn_index = 1
    try:
        total_turns = int(contract.get("total_turns") or 0)
    except (TypeError, ValueError):
        total_turns = 0
    is_follow_up = bool(contract.get("is_follow_up"))
    phase = contract.get("phase") if isinstance(contract.get("phase"), dict) else {}
    turn_key = str(turn_index)

    return {
        "question_id": active_id,
        "question": question,
        "context": {
            "job_title": payload.get("job_title")
            or config.get("job_role")
            or config.get("role_title"),
            "job_description": config.get("job_description"),
            "candidate_name": payload.get("candidate_name") or "the candidate",
            "stage": contract.get("current_stage"),
            "phase": phase.get("id"),
            "turn_index": turn_index,
            "is_follow_up": is_follow_up,
            "is_last_turn": bool(total_turns and turn_index >= total_turns and not is_follow_up),
            "probe_allowed": (not is_follow_up)
            and int(probe_counts.get(turn_key, 0) or 0) < 1,
            "clarifications_used": int(clarification_counts.get(turn_key, 0) or 0),
            "expected_concepts": list(probe.get("expected_concepts") or [])
            if is_follow_up
            else [],
            "skills": list(payload.get("skills") or config.get("skills") or []),
            "resume_skills": list(payload.get("resume_skills") or payload.get("skills") or []),
            "difficulty_level": payload.get("difficulty_level"),
            "language": contract.get("language") or "en",
            "answered_turns": payload.get("answered_turns"),
        },
    }


async def resolve_question_context(
    session_id: str,
    question_id: str,
    *,
    base_url: str,
    service_token: str,
    client: httpx.AsyncClient | None = None,
) -> dict | None:
    data = await fetch_session_context(
        session_id, base_url=base_url, service_token=service_token, client=client
    )
    return build_turn_context(data, question_id)
