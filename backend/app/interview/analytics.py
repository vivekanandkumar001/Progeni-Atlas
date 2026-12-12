"""Recruiter interview analytics - aggregate only, org-scoped, no PII.

The output is deliberately aggregate: no candidate names, emails, session
ids or transcripts. Cohorts smaller than ``MIN_COHORT`` are suppressed so a
single interview can never be re-identified from a dashboard.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone

MIN_COHORT = 5
MAX_SESSIONS = 5000
TERMINAL = {"completed", "expired", "cancelled", "canceled", "terminated", "closed", "finished"}


def _num(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _ts(value) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(float(value), tz=timezone.utc)
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = int(round((p / 100.0) * (len(ordered) - 1)))
    return round(ordered[max(0, min(rank, len(ordered) - 1))], 2)


def _collection(db, name: str):
    try:
        return db[name]
    except Exception:
        return getattr(db, name, None)


def _org_query(org_id: str) -> dict:
    return {"$or": [{"org_id": org_id}, {"organization_id": org_id}]}


def _score(session: dict) -> float | None:
    scorecard = session.get("scorecard") if isinstance(session.get("scorecard"), dict) else {}
    for source in (scorecard, session):
        for key in ("overall_score", "total_score", "score"):
            value = _num(source.get(key))
            if value is not None:
                return value
    return None


def build_interview_analytics(
    db,
    *,
    org_id: str,
    days: int = 30,
    now: datetime | None = None,
) -> dict:
    now = now or datetime.now(timezone.utc)
    cutoff = now - timedelta(days=max(1, int(days)))
    sessions = list(_collection(db, "interview_sessions").find(_org_query(org_id)).limit(MAX_SESSIONS))
    sessions = [
        s for s in sessions
        if isinstance(s, dict) and (_ts(s.get("created_at")) or now) >= cutoff
    ]

    history_turns: list[dict] = []
    stage_counts: Counter = Counter()
    red_flag_counts: Counter = Counter()
    scores: list[float] = []
    completed = 0
    cohort_scores: dict[str, list[float]] = defaultdict(list)
    session_ids: list[str] = []

    for session in sessions:
        session_id = str(session.get("id") or session.get("session_id") or session.get("_id") or "")
        if session_id:
            session_ids.append(session_id)
        status = str(session.get("status") or "").lower()
        if status in TERMINAL:
            completed += 1
        score = _score(session)
        if score is not None:
            scores.append(score)
            cohort_scores[str(session.get("job_title") or session.get("role_title") or "Unspecified")].append(score)
        for item in session.get("history") or []:
            if not isinstance(item, dict):
                continue
            history_turns.append(item)
            if item.get("stage"):
                stage_counts[str(item["stage"])] += 1
            for flag in item.get("red_flags") or []:
                red_flag_counts[str(flag)[:80]] += 1

    probe_turns = [
        t for t in history_turns
        if t.get("is_follow_up") or str(t.get("action_decision") or "").upper() == "PROBE_FURTHER"
    ]
    scored_turns = [t for t in history_turns if isinstance(t.get("scores"), dict)]
    probe_ids = {id(t) for t in probe_turns}
    probe_scored = [t for t in scored_turns if id(t) in probe_ids]
    rest_scored = [t for t in scored_turns if id(t) not in probe_ids]

    def turn_avg(turns):
        values = [
            sum(v for v in (_num(t["scores"].get(k)) for k in ("relevance", "depth", "correctness")) if v is not None)
            / 3
            for t in turns
            if isinstance(t.get("scores"), dict)
        ]
        return round(sum(values) / len(values), 2) if values else None

    probe_avg, rest_avg = turn_avg(probe_scored), turn_avg(rest_scored)

    proctoring: Counter = Counter()
    proctoring_coll = _collection(db, "proctoring_events")
    if proctoring_coll is not None and session_ids:
        for event in proctoring_coll.find({"session_id": {"$in": session_ids}}):
            if isinstance(event, dict):
                proctoring[str(event.get("event_type") or "unknown")] += 1

    voice_cost = 0.0
    voice_latency: list[float] = []
    events_coll = _collection(db, "interview_agent_events")
    if events_coll is not None and session_ids:
        for event in events_coll.find({"session_id": {"$in": session_ids}, "type": "turn_metrics"}):
            payload = (event or {}).get("payload") or {}
            cost = _num(payload.get("cost_inr"))
            if cost is not None:
                voice_cost += cost
            latency = _num(payload.get("voice_to_voice_ms"))
            if latency is not None:
                voice_latency.append(latency)

    cohorts = [
        {"cohort": name, "sessions": len(values), "avg_score": round(sum(values) / len(values), 1)}
        for name, values in cohort_scores.items()
        if len(values) >= MIN_COHORT
    ]
    suppressed = sum(1 for values in cohort_scores.values() if len(values) < MIN_COHORT)

    return {
        "range_days": max(1, int(days)),
        "org_scoped": True,
        "sessions": len(sessions),
        "completed_sessions": completed,
        "completion_rate": round(completed / len(sessions), 3) if sessions else 0.0,
        "avg_score": round(sum(scores) / len(scores), 1) if scores else None,
        "probe_rate": round(len(probe_turns) / len(history_turns), 3) if history_turns else 0.0,
        "probe_score_avg": probe_avg,
        "non_probe_score_avg": rest_avg,
        "probe_score_lift": (
            round(probe_avg - rest_avg, 2)
            if probe_avg is not None and rest_avg is not None
            else None
        ),
        "red_flag_clusters": [
            {"flag": flag, "count": count} for flag, count in red_flag_counts.most_common(10)
        ],
        "stage_coverage": dict(stage_counts),
        "proctoring_events": dict(proctoring),
        "voice_cost_inr": round(voice_cost, 2),
        "voice_latency_ms": {
            "p50": percentile(voice_latency, 50),
            "p95": percentile(voice_latency, 95),
            "samples": len(voice_latency),
        },
        "cohorts": sorted(cohorts, key=lambda item: item["sessions"], reverse=True),
        "cohorts_suppressed": suppressed,
        "privacy": f"aggregate only; cohorts < {MIN_COHORT} suppressed; no candidate identifiers",
    }
