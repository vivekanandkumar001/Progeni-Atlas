"""Interview-quality eval on the separate 32-turn subset.

Runs the REAL interviewer assessment (``app.interview.policy.assess_turn``)
turn by turn and reports:

    decision agreement, score MAE (relevance/depth/correctness),
    probe consistency, degraded turns, per-stratum agreement,
    a decision confusion matrix and per-turn errors.

The subset's label provenance is documented in quality/human_labeled_subset.json:
labels are inherited from the repo corpus and human authorship is UNVERIFIED.
"""
from __future__ import annotations

import argparse
import json
import statistics
from pathlib import Path

from eval.common import Budget, backend_syspath, load_env

SUBSET = Path(__file__).resolve().parent / "quality" / "human_labeled_subset.json"
SCORE_KEYS = ("relevance", "depth", "correctness")


def _subset() -> dict:
    return json.loads(SUBSET.read_text(encoding="utf-8"))


def run(*, mode: str, budget: Budget) -> dict:
    load_env()
    backend_syspath()
    subset = _subset()
    turns = subset["turns"]

    if mode == "real":
        from app.interview.policy import assess_turn
    else:
        from app.interview.core.schemas import TurnAssessment

        def assess_turn(**kwargs):
            expected = kwargs.get("_expected") or {}
            return TurnAssessment(
                relevance=float(expected.get("relevance") or 0),
                depth=float(expected.get("depth") or 0),
                correctness=float(expected.get("correctness") or 0),
                decision=str(kwargs.get("_decision") or "PASS"),
                interviewer_line="stub line",
            )

    history_by_transcript: dict[str, list[dict]] = {}
    rows = []
    errors = []
    decisions = []
    probe_checks = []
    degraded = 0

    for turn in turns:
        transcript_history = history_by_transcript.setdefault(turn["transcript_id"], [])
        kwargs = dict(
            question=turn["question"],
            answer=turn["answer"],
            expected_concepts=[],
            job_title=turn.get("role"),
            stage="technical_core",
            turn_index=turn["turn_index"],
            is_follow_up=False,
            follow_up_allowed=True,
            asked_questions=[item["question"] for item in transcript_history],
            recent_turns=list(transcript_history[-3:]),
        )
        if mode == "real":
            assessment = assess_turn(**kwargs)
        else:
            kwargs["_expected"] = turn.get("expected_scores") or {}
            kwargs["_decision"] = turn.get("expected_decision")
            assessment = assess_turn(**kwargs)
        if mode == "real":
            budget.charge(0.10, f"quality {turn['turn_id']}")

        actual = {
            "decision": assessment.decision,
            "relevance": assessment.relevance,
            "depth": assessment.depth,
            "correctness": assessment.correctness,
            "degraded": bool(getattr(assessment, "degraded", False)),
            "interviewer_line": assessment.interviewer_line,
        }
        expected = turn.get("expected_scores") or {}
        turn_errors = [
            abs(float(actual[key]) - float(expected[key]))
            for key in SCORE_KEYS
            if expected.get(key) is not None
        ]
        errors.extend(turn_errors)
        matched = str(turn.get("expected_decision") or "").upper() == str(actual["decision"] or "").upper()
        decisions.append(matched)
        follow_up = assessment.follow_up
        probe_ok = (
            bool(follow_up and follow_up.question and follow_up.anchored_on)
            if str(actual["decision"]).upper() == "PROBE_FURTHER"
            else follow_up in (None, {}, [])
        )
        probe_checks.append(probe_ok)
        if actual["degraded"]:
            degraded += 1

        rows.append({
            "turn_id": turn["turn_id"],
            "stratum": turn["stratum"],
            "expected_decision": turn.get("expected_decision"),
            "actual_decision": actual["decision"],
            "decision_match": matched,
            "expected_scores": expected,
            "actual_scores": {key: actual[key] for key in SCORE_KEYS},
            "score_errors": dict(zip(SCORE_KEYS, turn_errors)),
            "probe_ok": probe_ok,
            "degraded": actual["degraded"],
            "interviewer_line": str(actual["interviewer_line"] or "")[:180],
        })
        transcript_history.append({"question": turn["question"], "answer": turn["answer"]})

    total = len(rows)
    strata: dict[str, list[bool]] = {}
    for row in rows:
        strata.setdefault(row["stratum"], []).append(row["decision_match"])
    confusion: dict[str, int] = {}
    for row in rows:
        key = f"{row['expected_decision']}->{row['actual_decision']}"
        confusion[key] = confusion.get(key, 0) + 1

    summary = {
        "turns": total,
        "decision_agreement": round(sum(decisions) / total, 4) if total else 0.0,
        "score_mae": round(statistics.mean(errors), 4) if errors else None,
        "probe_consistency": round(sum(probe_checks) / total, 4) if total else 0.0,
        "degraded_turns": degraded,
        "agreement_by_stratum": {
            name: round(sum(values) / len(values), 4) for name, values in sorted(strata.items())
        },
        "confusion": dict(sorted(confusion.items())),
        "label_provenance": subset["meta"]["label_provenance"],
        "human_authorship": subset["meta"]["human_authorship"],
    }
    table = [["turn", "stratum", "expected", "actual", "match", "MAE turn", "probe ok", "line"]]
    for row in rows:
        mae = round(statistics.mean(row["score_errors"].values()), 3) if row["score_errors"] else None
        table.append([
            row["turn_id"], row["stratum"], row["expected_decision"], row["actual_decision"],
            row["decision_match"], mae, row["probe_ok"], row["interviewer_line"][:60],
        ])
    return {"summary": summary, "rows": rows, "budget": budget.snapshot(), "table": table}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("real", "stub"), default="real")
    parser.add_argument("--budget-inr", type=float, default=25.0)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    payload = run(mode=args.mode, budget=Budget(limit_inr=args.budget_inr))
    if args.json:
        print(json.dumps(payload, indent=2, default=str))
    else:
        print(json.dumps({"summary": payload["summary"], "budget": payload["budget"]}, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
