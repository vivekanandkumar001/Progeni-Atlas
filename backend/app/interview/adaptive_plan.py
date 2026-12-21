"""Time-based question planning.

The interview is bounded by its duration, not by a fixed question count.
When the planned arc is exhausted but time remains, one more follow-up is
appended (bounded, so a broken clock can never loop forever).
"""
from __future__ import annotations

import os
from datetime import datetime, timezone


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default) or default)
    except (TypeError, ValueError):
        return default


def time_based_plan_enabled() -> bool:
    if (os.environ.get("INTERVIEW_TIME_BASED_PLAN") or "1").strip().lower() not in ("1", "true", "yes", "on"):
        return False
    # A kill switch can disable adaptive extension without a redeploy.
    try:
        from core.feature_flags import is_enabled

        return is_enabled("adaptive_questions")
    except Exception:  # noqa: BLE001
        return True


def remaining_seconds(session: dict | None, *, now: datetime | None = None) -> int | None:
    """Seconds left in the interview, or None when the clock is unknown."""
    if not isinstance(session, dict):
        return None
    started = session.get("started_at")
    if not started:
        return None
    try:
        started_dt = datetime.fromisoformat(str(started).replace("Z", "+00:00"))
        if started_dt.tzinfo is None:
            started_dt = started_dt.replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None
    duration = int(session.get("duration_minutes") or 10) * 60
    elapsed = ((now or datetime.now(timezone.utc)) - started_dt).total_seconds()
    return max(0, int(duration - elapsed))


def extra_question_count(questions: list[dict]) -> int:
    return sum(1 for q in questions if isinstance(q, dict) and q.get("adaptive_extension"))


def looks_like_question(text: str) -> bool:
    clean = str(text or "").strip()
    return len(clean) > 20 and ("?" in clean or len(clean.split()) >= 6)


def should_extend(
    *,
    remaining: int | None,
    extra_count: int,
    has_question_text: bool,
    min_remaining_seconds: int | None = None,
    max_extra: int | None = None,
    reserve_seconds: int | None = None,
) -> bool:
    if not has_question_text or remaining is None:
        return False
    minimum = _env_int("INTERVIEW_MIN_REMAINING_SECONDS", 90) if min_remaining_seconds is None else min_remaining_seconds
    maximum = _env_int("INTERVIEW_MAX_EXTRA_QUESTIONS", 4) if max_extra is None else max_extra
    # Keep room for the closing turn: never start a new question in the last
    # minutes of the interview.
    reserve = _env_int("INTERVIEW_WRAPUP_RESERVE_SECONDS", 90) if reserve_seconds is None else reserve_seconds
    return remaining >= minimum + reserve and extra_count < maximum


# Phases that never carry a score, so they are useless as extension targets.
_UNSCORED_PHASES = frozenset({"", "warm_open", "candidate_questions", "close", "probe"})


def choose_focus(questions: list[dict], current_turn: int) -> tuple[str, str]:
    """Least-covered scored phase as ``(phase, label)``.

    Extending on the weakest competency is more useful than a generic
    "tell me more" and keeps the dossier balanced.
    """
    labels: dict[str, str] = {}
    for q in questions:
        if not isinstance(q, dict):
            continue
        phase = str(q.get("phase") or "").strip().lower()
        if phase in _UNSCORED_PHASES:
            continue
        labels.setdefault(phase, str(q.get("stage") or phase.replace("_", " ").title()))

    if not labels:
        return "technical_core", "Technical Core"

    counts: dict[str, int] = {}
    for q in questions[: max(0, int(current_turn))]:
        if not isinstance(q, dict):
            continue
        phase = str(q.get("phase") or "").strip().lower()
        if phase in labels:
            counts[phase] = counts.get(phase, 0) + 1

    focus = min(labels, key=lambda phase: counts.get(phase, 0))
    return focus, labels[focus]


def extension_question(
    *,
    session_id: str,
    index: int,
    text: str,
    stage: str = "Follow-up",
    phase: str = "technical_core",
    target_competency: str | None = None,
    source: str = "synthesized",
) -> dict:
    return {
        "id": f"{session_id}-x{index}",
        "prompt_text": str(text or "").strip(),
        "stage": stage,
        # Scored phase (never "probe"), otherwise extra questions add time but
        # no evidence to the scorecard.
        "phase": phase or "technical_core",
        "expected_concepts": [],
        "adaptive_extension": True,
        "target_competency": target_competency or stage,
        "extension_source": source,
    }
