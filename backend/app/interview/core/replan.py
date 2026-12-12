"""Bounded session-level re-planning.

The six-question arc is generated once at session start. After every second
answered turn this module may refresh ONLY the remaining questions, anchored
on what the candidate actually said (missing concepts, red flags, stage
coverage). Asked questions are immutable, the arc length and phases never
change, and every failure is a no-op.

Guards:
  * ``AGENT_REPLAN_ENABLED`` (default off)
  * one LLM call at most every ``AGENT_REPLAN_EVERY_TURNS`` (default 2)
  * at most ``AGENT_REPLAN_MAX`` calls per session (default 2)
  * idempotent per (session, turn, replan_count)
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone

MAX_PROMPT_CHARS = 500
MAX_UPDATES = 6


def _flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, "") or default)
    except (TypeError, ValueError):
        return default


def replan_config() -> dict:
    return {
        "enabled": _flag("AGENT_REPLAN_ENABLED", False),
        "every": max(1, _int("AGENT_REPLAN_EVERY_TURNS", 2)),
        "max": max(0, _int("AGENT_REPLAN_MAX", 2)),
    }


def should_replan(
    *,
    answered_turns: int,
    turn_index: int,
    replans_used: int,
    remaining: int,
    every: int = 2,
    maximum: int = 2,
) -> bool:
    if remaining <= 0 or replans_used >= maximum:
        return False
    if answered_turns < every:
        return False
    return answered_turns % every == 0


def build_replan_prompt(*, role: str, history: list[dict], remaining_questions: list[dict]) -> tuple[str, str]:
    system = (
        "You are a senior interviewer re-planning the REST of an interview. "
        "Return ONLY valid json: a list of updates for future turns. "
        "Never change the number, order or phase of turns. Anchor on the candidate's actual "
        "answers, missing concepts and red flags. One clear spoken question per turn, under "
        "45 words, never embed the answer or a hint that solves it."
    )
    recent = [
        {
            "turn": item.get("turn_index"),
            "question": str(item.get("question") or "")[:300],
            "answer": str(item.get("answer") or "")[:400],
            "missing_concepts": (item.get("missing_concepts") or [])[:5],
            "red_flags": (item.get("red_flags") or [])[:3],
            "decision": item.get("action_decision"),
        }
        for item in (history or [])[-3:]
        if isinstance(item, dict)
    ]
    remaining = [
        {
            "turn_index": index + 1,
            "stage": item.get("stage"),
            "phase": item.get("phase"),
            "current_question": str(item.get("prompt_text") or "")[:300],
        }
        for index, item in enumerate(remaining_questions)
    ]
    user = (
        f"Target role: {role or 'software engineering role'}\n\n"
        f"Recent turns:\n{json.dumps(recent, ensure_ascii=False)}\n\n"
        f"Future turns to re-plan (keep their turn_index):\n{json.dumps(remaining, ensure_ascii=False)}\n\n"
        'Return json like: [{"turn_index": 4, "prompt_text": "...", "expected_concepts": ["..."]}]'
    )
    return system, user


def parse_updates(raw) -> list[dict]:
    """Accept a JSON string, a list, or a dict wrapping the list."""
    if isinstance(raw, str):
        text = raw.strip()
        if text.startswith("```"):
            text = text.strip("`")
            if text.lower().startswith("json"):
                text = text[4:]
        try:
            raw = json.loads(text)
        except ValueError:
            start, end = text.find("["), text.rfind("]")
            if start < 0 or end <= start:
                return []
            try:
                raw = json.loads(text[start:end + 1])
            except ValueError:
                return []
    if isinstance(raw, dict):
        raw = raw.get("updates") or raw.get("questions") or raw.get("turns") or []
    if not isinstance(raw, list):
        return []
    updates: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            turn_index = int(item.get("turn_index"))
        except (TypeError, ValueError):
            continue
        text = str(item.get("prompt_text") or item.get("question") or "").strip()
        if turn_index < 1 or len(text) < 20:
            continue
        updates.append({
            "turn_index": turn_index,
            "prompt_text": text[:MAX_PROMPT_CHARS],
            "expected_concepts": [str(c) for c in (item.get("expected_concepts") or [])][:6],
        })
    return updates[:MAX_UPDATES]


def apply_updates(questions: list[dict], updates: list[dict], *, current_turn: int) -> tuple[list[dict], int]:
    """Apply only safe updates: future turns, no repeats, phase/count untouched."""
    updated = [dict(q) for q in questions]
    # current_turn is the ACTIVE (not yet asked) question: turns before it are
    # in the history, turns from it onward can still be re-planned.
    asked = {
        str(q.get("prompt_text") or "").strip().lower()
        for q in questions[: max(0, current_turn - 1)]
    }
    seen: set[str] = set()
    applied = 0
    for update in updates or []:
        index = int(update.get("turn_index") or 0)
        if index < current_turn or index > len(updated):
            continue
        text = str(update.get("prompt_text") or "").strip()
        key = text.lower()
        if not text or key in asked or key in seen:
            continue
        target = updated[index - 1]
        target["prompt_text"] = text
        concepts = update.get("expected_concepts") or []
        if concepts:
            target["expected_concepts"] = concepts
        target["replanned"] = True
        seen.add(key)
        applied += 1
    return updated, applied


def _default_generate(system: str, user: str) -> str:
    from app.services import llm_service

    return llm_service.call_llm(user, system=system, temperature=0.4)


def _session_query(session_id: str) -> dict:
    return {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]}


def replan_session(
    db,
    session_id: str,
    *,
    generate=None,
    config: dict | None = None,
    now: datetime | None = None,
) -> dict:
    """Run one bounded re-plan. Never raises, never blocks a turn."""
    cfg = config or replan_config()
    if not cfg.get("enabled") or db is None:
        return {"applied": 0, "reason": "disabled"}
    try:
        session = db.interview_sessions.find_one(_session_query(session_id))
    except Exception as exc:
        return {"applied": 0, "reason": "db_error", "error": str(exc)[:200]}
    if not session:
        return {"applied": 0, "reason": "no_session"}

    questions = list(session.get("questions") or [])
    history = list(session.get("history") or [])
    current_turn = int(session.get("turn_index") or 1)
    answered = int(session.get("answered_turns") or 0)
    replans = int(session.get("replan_count") or 0)
    remaining = max(0, len(questions) - (current_turn - 1))
    if not should_replan(
        answered_turns=answered,
        turn_index=current_turn,
        replans_used=replans,
        remaining=remaining,
        every=int(cfg.get("every") or 2),
        maximum=int(cfg.get("max") or 2),
    ):
        return {"applied": 0, "reason": "not_due"}

    idem = f"replan:{session_id}:{current_turn}:{replans}"
    if session.get("last_replan_key") == idem:
        return {"applied": 0, "reason": "idempotent"}

    role = str(session.get("job_title") or session.get("role_title") or "")
    system, user = build_replan_prompt(
        role=role,
        history=history,
        remaining_questions=questions[max(0, current_turn - 1):],
    )
    try:
        raw = (generate or _default_generate)(system, user)
        updates = parse_updates(raw)
        new_questions, applied = apply_updates(questions, updates, current_turn=current_turn)
    except Exception as exc:  # a re-plan must never break the turn
        return {"applied": 0, "reason": "error", "error": str(exc)[:200]}

    if not applied:
        return {"applied": 0, "reason": "no_valid_updates", "candidates": len(updates)}

    stamp = (now or datetime.now(timezone.utc)).isoformat()
    try:
        db.interview_sessions.update_one(
            _session_query(session_id),
            {"$set": {
                "questions": new_questions,
                "replan_count": replans + 1,
                "last_replan_key": idem,
                "last_replan_at": stamp,
            }},
        )
    except Exception as exc:
        return {"applied": 0, "reason": "db_error", "error": str(exc)[:200]}
    return {"applied": applied, "candidates": len(updates), "reason": "ok"}
