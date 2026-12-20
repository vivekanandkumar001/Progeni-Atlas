"""
Progeni Atlas - Canonical competency taxonomy & normalization
=============================================================
Interview scorecards historically mixed rubric keys (``technicalDepth``),
free-form LLM topic names (``AWS & Architecture``) and stage labels
(``Introduction & Background``) in the same list. This module maps every raw
name onto one of five canonical competencies so dashboards, dossiers and the
candidate profile agree on the same buckets.
"""

from __future__ import annotations

from typing import Any, Iterable

CANONICAL_COMPETENCIES: list[dict[str, Any]] = [
    {
        "id": "technical_depth",
        "label": "Technical depth",
        "benchmark": 75,
        "keywords": (
            "technical", "engineering", "coding", "code", "depth", "proficiency",
            "react", "node", "backend", "frontend", "python", "java", "sql",
            "machine learning", "ml", "data structure", "database", "caching",
            "distributed", "concurrency", "api",
        ),
    },
    {
        "id": "system_design",
        "label": "System design",
        "benchmark": 75,
        "keywords": (
            "system design", "architecture", "scalab", "aws", "cloud", "infra",
            "reliability", "operations", "devops", "microservice", "capacity",
            "latency", "throughput",
        ),
    },
    {
        "id": "problem_solving",
        "label": "Problem solving",
        "benchmark": 75,
        "keywords": (
            "problem solving", "algorithm", "reasoning", "debug", "analytical",
            "optimization", "logic",
        ),
    },
    {
        "id": "communication",
        "label": "Communication",
        "benchmark": 75,
        "keywords": (
            "communication", "professionalism", "presentation", "articul",
            "introduction", "background", "clarity", "explanation",
        ),
    },
    {
        "id": "behavioral",
        "label": "Behavioral & collaboration",
        "benchmark": 75,
        "keywords": (
            "behavior", "behaviour", "team", "collabor", "leadership",
            "conflict", "ownership", "culture",
        ),
    },
]

_BY_ID = {row["id"]: row for row in CANONICAL_COMPETENCIES}

# The scorecard's own competency keys (core/scoring.py) mapped onto canonical
# ids. scoring.py consumes this - the taxonomy owns the vocabulary, the scoring
# contract owns the weights.
SCORING_KEY_TO_CANONICAL: dict[str, str] = {
    "technicalDepth": "technical_depth",
    "systemArchitecture": "system_design",
    "communication": "communication",
    "problemSolving": "problem_solving",
}

_EXPLICIT_ALIASES = {
    "technicaldepth": "technical_depth",
    "technical depth": "technical_depth",
    "systemarchitecture": "system_design",
    "system architecture": "system_design",
    "problemsolving": "problem_solving",
    "problem solving": "problem_solving",
    "communication": "communication",
    "system design & problem solving": "system_design",
    "software engineering & architecture": "system_design",
    "technical communication": "communication",
    "communication & professionalism": "communication",
    "introduction & background": "communication",
}


def _clean(raw: Any) -> str:
    text = str(raw or "").strip().lower()
    for char in ("_", "-", "/", "(", ")", "&", ",", ".", ":"):
        text = text.replace(char, " ")
    return " ".join(text.split())


def normalize_competency(raw: Any) -> dict[str, Any]:
    """Map any raw scorecard competency name to a canonical competency."""
    cleaned = _clean(raw)
    original = str(raw or "").strip()

    canonical_id = _EXPLICIT_ALIASES.get(cleaned)
    if canonical_id is None:
        for row in CANONICAL_COMPETENCIES:
            if any(keyword in cleaned for keyword in row["keywords"]):
                canonical_id = row["id"]
                break
    if canonical_id is None:
        canonical_id = "technical_depth"  # most unlabelled topics are technical

    row = _BY_ID[canonical_id]
    return {"id": canonical_id, "label": row["label"], "raw": original}


def aggregate_competencies(scorecards: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Average normalized competency scores across scorecards.

    Returns the canonical competencies sorted by score, plus the strongest /
    weakest ones and how many scorecards actually carried scored competencies.
    """
    totals: dict[str, dict[str, Any]] = {}
    scanned = 0
    scored_sessions = 0

    for scorecard in scorecards:
        if not isinstance(scorecard, dict):
            continue
        scanned += 1
        has_scored = False
        for comp in scorecard.get("competencies") or []:
            if not isinstance(comp, dict):
                continue
            try:
                score = float(comp.get("score"))
            except (TypeError, ValueError):
                continue
            normalized = normalize_competency(comp.get("competency") or comp.get("name"))
            entry = totals.setdefault(normalized["id"], {
                "id": normalized["id"],
                "label": normalized["label"],
                "sum": 0.0,
                "count": 0,
                "rawNames": set(),
                "evidence": "",
            })
            entry["sum"] += score
            entry["count"] += 1
            if normalized["raw"]:
                entry["rawNames"].add(normalized["raw"])
            if comp.get("evidence") and not entry["evidence"]:
                entry["evidence"] = str(comp["evidence"])[:240]
            has_scored = True
        if has_scored:
            scored_sessions += 1

    competencies = []
    for entry in totals.values():
        competencies.append({
            "id": entry["id"],
            "label": entry["label"],
            "score": round(entry["sum"] / max(1, entry["count"]), 1),
            "sessions": entry["count"],
            "benchmark": _BY_ID[entry["id"]]["benchmark"],
            "evidence": entry["evidence"],
            "rawNames": sorted(entry["rawNames"]),
        })
    competencies.sort(key=lambda row: row["score"], reverse=True)

    return {
        "competencies": competencies,
        "scoredSessions": scored_sessions,
        "totalSessions": scanned,
        "strongest": competencies[0] if competencies else None,
        "weakest": competencies[-1] if competencies else None,
        "taxonomy": [{"id": row["id"], "label": row["label"], "benchmark": row["benchmark"]} for row in CANONICAL_COMPETENCIES],
    }
