"""
Progeni Atlas — Aptitude item analytics (classical test theory)
===============================================================
Computes per-item metrics from real completed attempts and persists them
for the admin console and future IRT calibration:

  * served         how many times the item was delivered (exposure ledger)
  * attempts       answered (non-null option) count
  * pValue         difficulty index = correct / attempts
  * discrimination point-biserial correlation of item correctness with the
                   candidate's rest score (total correct minus this item)
  * avgSeconds     mean time spent per attempt
  * flag           review_difficulty | review_discrimination | low_exposure

No fabricated values: metrics are only emitted when there is enough evidence
(>= MIN_ATTEMPTS_FOR_DISCRIMINATION attempts and non-zero score variance).
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

STATS_COLLECTION = "aptitude_item_stats"
SETTINGS_KEY = "aptitude_item_stats"
MIN_ATTEMPTS_FOR_DISCRIMINATION = 8
MIN_SESSIONS_PER_FORM_FOR_RELIABILITY = 20
MIN_RESPONSES_FOR_IRT = 30  # provisional floor; industry re-calibrates at 200+


def _sigmoid(x: float) -> float:
    if x >= 0:
        return 1 / (1 + math.exp(-x))
    z = math.exp(x)
    return z / (1 + z)


def _fit_rasch(matrix: dict[str, dict[str, bool]], max_iter: int = 80) -> dict[str, Any]:
    """Joint MLE for the Rasch (1PL) model: P(correct) = logistic(theta − b).

    Items need >= MIN_RESPONSES_FOR_IRT responses to be calibrated; the output is
    explicitly marked provisional so a small sample is never presented as final.
    """
    persons = [p for p, row in matrix.items() if row]
    if not persons:
        return {"status": "insufficient_data", "reason": "no responses", "items": [], "persons": 0}

    item_responses: dict[str, int] = {}
    item_correct: dict[str, int] = {}
    for row in matrix.values():
        for item, ok in row.items():
            item_responses[item] = item_responses.get(item, 0) + 1
            item_correct[item] = item_correct.get(item, 0) + (1 if ok else 0)

    eligible = [i for i, n in item_responses.items() if n >= MIN_RESPONSES_FOR_IRT]
    # Items everyone gets right/wrong carry no difficulty information; they
    # still inform ability estimates but are not calibrated.
    extreme = {i for i in eligible if item_correct[i] in (0, item_responses[i])}
    items = sorted(i for i in eligible if i not in extreme)
    if not items:
        return {
            "status": "insufficient_data",
            "reason": "no non-extreme item has enough responses yet",
            "items": [],
            "persons": len(persons),
        }

    keep = set(eligible)
    theta = {p: 0.0 for p in persons}
    b = {i: 0.0 for i in items}
    converged = False
    iterations = 0

    for iterations in range(1, max_iter + 1):
        max_delta = 0.0
        for p in persons:
            answered = {i: ok for i, ok in matrix[p].items() if i in keep}
            if not answered:
                continue
            correct = sum(1 for ok in answered.values() if ok)
            if correct == 0 or correct == len(answered):
                # Extreme response pattern: ability is not finite; cap it and
                # never let it drive the convergence check.
                theta[p] = -4.0 if correct == 0 else 4.0
                continue
            num = den = 0.0
            for i, ok in answered.items():
                pr = _sigmoid(theta[p] - b.get(i, 0.0))
                num += (1.0 if ok else 0.0) - pr
                den += pr * (1 - pr)
            if den > 1e-9:
                delta = max(-2.0, min(2.0, num / den)) * 0.6  # damped Newton
                theta[p] = max(-4.0, min(4.0, theta[p] + delta))
                max_delta = max(max_delta, abs(delta))
        for i in items:
            num = den = 0.0
            for p in persons:
                if i not in matrix[p]:
                    continue
                pr = _sigmoid(theta[p] - b[i])
                num += (1.0 if matrix[p][i] else 0.0) - pr
                den += pr * (1 - pr)
            if den > 1e-9:
                delta = max(-2.0, min(2.0, num / den)) * 0.6  # damped Newton
                b[i] -= delta  # Newton: b_new = b − Σ(x−p)/Σpq
                max_delta = max(max_delta, abs(delta))
        mean_theta = sum(theta.values()) / len(theta)
        for p in theta:
            theta[p] -= mean_theta
        for i in b:
            b[i] -= mean_theta
        if max_delta < 1e-3:
            converged = True
            break

    # Identification for reporting: center item difficulties at 0.
    if b:
        mean_b = sum(b.values()) / len(b)
        for i in b:
            b[i] -= mean_b

    item_rows = []
    for i in items:
        responders = [matrix[p][i] for p in persons if i in matrix[p]]
        p_hat = sum(1 for v in responders if v) / len(responders)
        pr = _sigmoid(0.0 - b[i])
        se = 1 / math.sqrt(max(pr * (1 - pr) * len(responders), 1e-9))
        item_rows.append({
            "itemId": i,
            "b": round(b[i], 3),
            "se": round(se, 3),
            "responses": len(responders),
            "pValue": round(p_hat, 3),
            "extreme": False,
        })
    for i in sorted(extreme):
        item_rows.append({
            "itemId": i,
            "b": None,
            "se": None,
            "responses": item_responses[i],
            "pValue": round(item_correct[i] / item_responses[i], 3),
            "extreme": True,
        })
    item_rows.sort(key=lambda row: (row["b"] is None, -(row["b"] or 0)))
    return {
        "status": "ok",
        "model": "rasch_1pl",
        "items": item_rows,
        "persons": len(persons),
        "iterations": iterations,
        "converged": converged,
        "minResponsesPerItem": MIN_RESPONSES_FOR_IRT,
        "note": "Provisional calibration: industry practice re-calibrates at 200+ responses per item.",
    }


def _kr20(responses: list[dict[str, bool]]) -> float | None:
    """KR-20 reliability for one identical paper form (all sessions same form)."""
    n = len(responses)
    if n < MIN_SESSIONS_PER_FORM_FOR_RELIABILITY:
        return None
    items = sorted(set().union(*[set(r) for r in responses]))
    k = len(items)
    if k < 10:
        return None
    totals = [sum(1 for v in r.values() if v) for r in responses]
    mean_t = sum(totals) / n
    var_t = sum((t - mean_t) ** 2 for t in totals) / n
    if var_t <= 0:
        return None
    pq = 0.0
    for item in items:
        answered = [r[item] for r in responses if item in r]
        p = sum(1 for v in answered if v) / len(answered)
        pq += p * (1 - p)
    return k / (k - 1) * (1 - pq / var_t)


def _point_biserial(pairs: list[tuple[bool, float]]) -> float | None:
    """Correlation between item correctness (0/1) and the rest score."""
    n = len(pairs)
    if n < MIN_ATTEMPTS_FOR_DISCRIMINATION:
        return None
    xs = [1.0 if ok else 0.0 for ok, _ in pairs]
    ys = [score for _, score in pairs]
    mean_x = sum(xs) / n
    mean_y = sum(ys) / n
    if mean_x in (0.0, 1.0):
        return None
    var_x = sum((x - mean_x) ** 2 for x in xs) / n
    var_y = sum((y - mean_y) ** 2 for y in ys) / n
    if var_x <= 0 or var_y <= 0:
        return None
    cov = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys)) / n
    return cov / math.sqrt(var_x * var_y)


def _flag(row: dict) -> str | None:
    if int(row.get("attempts") or 0) < 5:
        return "low_exposure"
    p_value = row.get("pValue")
    discrimination = row.get("discrimination")
    if p_value is not None and (p_value < 0.15 or p_value > 0.95):
        return "review_difficulty"
    if discrimination is not None and discrimination < 0.15:
        return "review_discrimination"
    return None


def compute_item_stats(db) -> dict[str, Any]:
    """Rebuild item statistics from completed sessions + the exposure ledger."""
    if db is None:
        return {"status": "error", "reason": "database unavailable"}

    served: dict[str, int] = {}
    family_by_item: dict[str, str] = {}
    try:
        for row in db.aptitude_question_usage.aggregate([
            {"$group": {"_id": "$itemId", "n": {"$sum": 1}, "familyId": {"$first": "$familyId"}}}
        ]):
            item_id = str(row.get("_id") or "")
            if not item_id:
                continue
            served[item_id] = int(row.get("n") or 0)
            if row.get("familyId"):
                family_by_item[item_id] = str(row["familyId"])
    except Exception:
        pass

    items: dict[str, dict] = {}

    def bucket(item_id: str, meta: dict) -> dict:
        return items.setdefault(item_id, {
            "itemId": item_id,
            "section": meta.get("section"),
            "topic": meta.get("topic"),
            "difficulty": meta.get("difficulty"),
            "attempts": 0,
            "correct": 0,
            "timeSum": 0.0,
            "pairs": [],
        })

    processed = 0
    forms: dict[str, list[dict[str, bool]]] = {}
    matrix: dict[str, dict[str, bool]] = {}
    delivered: dict[str, int] = {}
    cursor = db.aptitude_sessions.find(
        {"status": "completed"},
        {"_id": 0, "sessionId": 1, "paperHash": 1, "questions.id": 1, "scorecard.review": 1, "scorecard.correct": 1},
    )
    for session in cursor:
        # Delivered count is authoritative from the paper itself: the exposure
        # ledger may not cover sessions that predate it.
        for question in session.get("questions") or []:
            question_id = str(question.get("id") or "")
            if question_id:
                delivered[question_id] = delivered.get(question_id, 0) + 1
        scorecard = session.get("scorecard") or {}
        review = scorecard.get("review") or []
        total_correct = int(scorecard.get("correct") or 0)
        form_row: dict[str, bool] = {}
        for entry in review:
            if not isinstance(entry, dict):
                continue
            item_id = str(entry.get("id") or "")
            if not item_id:
                continue
            row = bucket(item_id, entry)
            if not entry.get("isAttempted"):
                continue
            ok = bool(entry.get("isCorrect"))
            rest_score = float(max(0, total_correct - (1 if ok else 0)))
            row["attempts"] += 1
            row["correct"] += 1 if ok else 0
            row["timeSum"] += float(entry.get("timeSpentSeconds") or 0)
            row["pairs"].append((ok, rest_score))
            form_row[item_id] = ok
        paper = str(session.get("paperHash") or "")
        if paper and form_row and len(forms.get(paper, [])) < 500:
            forms.setdefault(paper, []).append(form_row)
        if form_row:
            matrix[str(session.get("sessionId") or f"session-{processed}")] = form_row
        processed += 1

    irt = _fit_rasch(matrix)
    irt_by_item = {row["itemId"]: row["b"] for row in irt.get("items") or []}

    now = datetime.now(timezone.utc)
    flagged = 0
    low_exposure = 0
    discriminations: list[float] = []
    upserts = []

    from pymongo import UpdateOne

    for item_id, row in items.items():
        attempts = row["attempts"]
        p_value = round(row["correct"] / attempts, 4) if attempts else None
        disc_raw = _point_biserial(row["pairs"])
        discrimination = round(disc_raw, 4) if disc_raw is not None else None
        if discrimination is not None:
            discriminations.append(discrimination)
        doc = {
            "itemId": item_id,
            "familyId": family_by_item.get(item_id),
            "section": row["section"],
            "topic": row["topic"],
            "difficulty": row["difficulty"],
            "served": max(served.get(item_id, 0), delivered.get(item_id, 0)),
            "attempts": attempts,
            "correct": row["correct"],
            "pValue": p_value,
            "discrimination": discrimination,
            "irtDifficulty": irt_by_item.get(item_id),
            "avgSeconds": round(row["timeSum"] / attempts, 1) if attempts else None,
            "updatedAt": now,
        }
        doc["flag"] = _flag(doc)
        if doc["flag"] == "low_exposure":
            low_exposure += 1
        elif doc["flag"]:
            flagged += 1
        upserts.append(UpdateOne({"itemId": item_id}, {"$set": doc}, upsert=True))

    if upserts:
        db[STATS_COLLECTION].bulk_write(upserts, ordered=False)

    form_rows = []
    for paper, responses in forms.items():
        kr = _kr20(responses)
        if kr is None:
            continue
        form_rows.append({
            "paperHash": paper,
            "sessions": len(responses),
            "items": len(set().union(*[set(r) for r in responses])),
            "kr20": round(kr, 3),
        })
    form_rows.sort(key=lambda row: row["kr20"], reverse=True)
    best_kr20 = form_rows[0]["kr20"] if form_rows else None
    reliability = {
        "forms": form_rows[:10],
        "bestKr20": best_kr20,
        "minSessionsPerForm": MIN_SESSIONS_PER_FORM_FOR_RELIABILITY,
        "note": (
            "KR-20 per identical paper form (same item set)."
            if best_kr20 is not None
            else "Insufficient data: KR-20 needs >= 20 attempts of the same paper form."
        ),
    }

    summary = {
        "status": "ok",
        "sessionsProcessed": processed,
        "items": len(upserts),
        "flagged": flagged,
        "lowExposure": low_exposure,
        "avgDiscrimination": round(sum(discriminations) / len(discriminations), 3) if discriminations else None,
        "reliability": reliability,
        "irt": {
            "status": irt.get("status"),
            "model": irt.get("model"),
            "persons": irt.get("persons"),
            "items": len(irt.get("items") or []),
            "converged": irt.get("converged"),
            "minResponsesPerItem": irt.get("minResponsesPerItem"),
            "reason": irt.get("reason"),
            "note": irt.get("note"),
        },
        "computedAt": now.isoformat(),
    }
    try:
        db.platform_settings.update_one(
            {"key": SETTINGS_KEY},
            {"$set": {**summary, "key": SETTINGS_KEY}},
            upsert=True,
        )
    except Exception:
        pass
    return summary
