"""Threshold validation and parity monitoring for interview scores.

Turns completed sessions (score + recruiter outcome) into evidence about the
recommendation cut-offs and about score/selection parity across available
slices. These are monitoring statistics, not a legal adverse-impact finding:
outcome labels are recruiter decisions, i.e. a proxy ground truth.
"""
from __future__ import annotations

from typing import Any, Callable, Iterable, Optional

POSITIVE_OUTCOMES = {"selected", "shortlisted", "advanced_to_panel", "hire", "strong_hire"}
NEGATIVE_OUTCOMES = {"rejected", "no_hire"}

MIN_LABELED_FOR_THRESHOLDS = 20
MIN_GROUP_SIZE = 5
FOUR_FIFTHS = 0.80
CURRENT_THRESHOLDS = (55.0, 70.0, 85.0)


def session_score(session: dict) -> Optional[float]:
    """Overall 0-100 score from the session or its scorecard."""
    scorecard = session.get("scorecard") if isinstance(session.get("scorecard"), dict) else {}
    for value in (session.get("total_score"), session.get("overall_score"), scorecard.get("overall_score")):
        try:
            if value is not None:
                return float(value)
        except (TypeError, ValueError):
            continue
    return None


def session_outcome(session: dict) -> Optional[str]:
    """'positive' / 'negative' from the recruiter's recorded decision."""
    for key in ("hiring_status", "student_status", "decision", "recruiter_decision"):
        value = str(session.get(key) or "").strip().lower()
        if value in POSITIVE_OUTCOMES:
            return "positive"
        if value in NEGATIVE_OUTCOMES:
            return "negative"
    return None


def _labeled_pairs(sessions: Iterable[Any]) -> list[tuple[float, str]]:
    pairs: list[tuple[float, str]] = []
    for session in sessions:
        if not isinstance(session, dict):
            continue
        score = session_score(session)
        outcome = session_outcome(session)
        if score is None or outcome is None:
            continue
        pairs.append((score, outcome))
    return pairs


def _metrics(pairs: list[tuple[float, str]], threshold: float) -> dict:
    tp = fp = tn = fn = 0
    for score, outcome in pairs:
        predicted = score >= threshold
        if predicted and outcome == "positive":
            tp += 1
        elif predicted and outcome == "negative":
            fp += 1
        elif not predicted and outcome == "negative":
            tn += 1
        else:
            fn += 1
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    specificity = tn / (tn + fp) if (tn + fp) else None
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision is not None and recall is not None and (precision + recall) > 0
        else None
    )
    youden = (recall + specificity - 1) if recall is not None and specificity is not None else None
    return {
        "threshold": threshold,
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "precision": round(precision, 4) if precision is not None else None,
        "recall": round(recall, 4) if recall is not None else None,
        "specificity": round(specificity, 4) if specificity is not None else None,
        "f1": round(f1, 4) if f1 is not None else None,
        "youden_j": round(youden, 4) if youden is not None else None,
    }


def compute_threshold_analysis(sessions: Iterable[Any], step: float = 5.0) -> dict:
    """Precision/recall/F1 across candidate cut-offs from real decisions."""
    pairs = _labeled_pairs(sessions)
    labeled = len(pairs)
    positives = sum(1 for _s, o in pairs if o == "positive")

    if labeled < MIN_LABELED_FOR_THRESHOLDS:
        return {
            "verdict": "INSUFFICIENT_DATA",
            "labeled_sessions": labeled,
            "min_required": MIN_LABELED_FOR_THRESHOLDS,
            "positive_rate": round(positives / labeled, 4) if labeled else None,
            "current_thresholds": list(CURRENT_THRESHOLDS),
            "rows": [],
            "note": (
                "Needs completed sessions that carry both an overall score and a recruiter decision. "
                f"Have {labeled} of {MIN_LABELED_FOR_THRESHOLDS} required."
            ),
        }

    rows = []
    threshold = 30.0
    while threshold <= 95.0:
        rows.append(_metrics(pairs, threshold))
        threshold += step

    def _best(key: str) -> Optional[dict]:
        scored = [r for r in rows if r.get(key) is not None]
        return max(scored, key=lambda r: r[key]) if scored else None

    best_f1 = _best("f1")
    best_youden = _best("youden_j")
    current = [r for r in rows if r["threshold"] in CURRENT_THRESHOLDS]

    return {
        "verdict": "SUFFICIENT_DATA",
        "labeled_sessions": labeled,
        "positive_rate": round(positives / labeled, 4),
        "current_thresholds": list(CURRENT_THRESHOLDS),
        "current_band_metrics": current,
        "recommended_threshold_f1": best_f1["threshold"] if best_f1 else None,
        "recommended_threshold_youden": best_youden["threshold"] if best_youden else None,
        "rows": rows,
        "note": "Outcome labels are recruiter decisions used as proxy ground truth; re-fit only with enough labeled sessions.",
    }


def _mean(values: list[float]) -> Optional[float]:
    return round(sum(values) / len(values), 2) if values else None


def _selection_parity(groups: dict[str, list[tuple[Optional[float], Optional[str]]]]) -> list[dict]:
    table = []
    for group, rows in sorted(groups.items()):
        scores = [s for s, _o in rows if s is not None]
        labeled = [(s, o) for s, o in rows if o is not None]
        selected = sum(1 for _s, o in labeled if o == "positive")
        rate = round(selected / len(labeled), 4) if labeled else None
        table.append({
            "group": group,
            "total": len(rows),
            "meanScore": _mean(scores),
            "labeled": len(labeled),
            "selected": selected,
            "selectionRate": rate,
        })
    max_rate = max((row["selectionRate"] or 0.0) for row in table) if table else 0.0
    for row in table:
        ratio = round((row["selectionRate"] or 0.0) / max_rate, 3) if max_rate > 0 and row["selectionRate"] is not None else None
        row["impactRatio"] = ratio
        row["adverseImpactFlagged"] = bool(ratio is not None and ratio < FOUR_FIFTHS and row["labeled"] >= MIN_GROUP_SIZE)
    return table


_SLICE_DEFINITIONS: dict[str, Callable[[dict], str]] = {
    "language": lambda s: str(
        ((s.get("config") or {}).get("language") if isinstance(s.get("config"), dict) else None)
        or s.get("language") or "unknown"
    ).lower(),
    "mode": lambda s: (
        "practice" if isinstance(s.get("config"), dict) and (s.get("config") or {}).get("is_practice")
        else str(s.get("mode") or "real").lower()
    ),
    "experience_level": lambda s: str(
        ((s.get("config") or {}).get("experience_level") if isinstance(s.get("config"), dict) else None)
        or "unknown"
    ).lower(),
    "session_type": lambda s: str(s.get("session_type") or "technical").lower(),
}


def compute_parity_slices(sessions: Iterable[Any], slice_keys: Optional[list[str]] = None) -> dict:
    """Score/selection parity per available slice (monitoring, not legal audit)."""
    keys = slice_keys or list(_SLICE_DEFINITIONS)
    buckets: dict[str, dict[str, list[tuple[Optional[float], Optional[str]]]]] = {k: {} for k in keys if k in _SLICE_DEFINITIONS}

    for session in sessions:
        if not isinstance(session, dict):
            continue
        score = session_score(session)
        outcome = session_outcome(session)
        if score is None and outcome is None:
            continue
        for key in buckets:
            group = _SLICE_DEFINITIONS[key](session)
            buckets[key].setdefault(group, []).append((score, outcome))

    return {
        "min_group_size": MIN_GROUP_SIZE,
        "four_fifths_threshold": FOUR_FIFTHS,
        "slices": {key: _selection_parity(groups) for key, groups in buckets.items()},
        "note": (
            "Impact ratios compare selection rates against the highest-rate group. "
            "Flags are monitoring signals, not legal adverse-impact determinations."
        ),
    }
