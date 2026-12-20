"""Shadow-compare agent turn decisions against stored interviewer decisions.

Usage (from backend/, with provider keys configured)::

    venv/Scripts/python.exe scripts/shadow_compare.py history.json

``history.json`` is a list of stored interview history items, e.g. exported
from ``interview_sessions.history``::

    [{"turn_index": 2, "question": "...", "answer": "...", "stage": "technical_core",
      "action_decision": "PASS", "scores": {"relevance": 7, ...}}]

The script re-runs the shared turn policy for each item and prints an
agreement table. It makes real LLM calls; no keys means no output.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(BACKEND / ".env")

from app.interview import policy as interviewer_policy  # noqa: E402


def compare(items: list[dict]) -> dict:
    rows = []
    agreements = 0
    compared = 0
    for item in items:
        if not isinstance(item, dict) or not item.get("answer"):
            continue
        stored = str(item.get("action_decision") or "").upper()
        assessment = interviewer_policy.assess_turn(
            question=str(item.get("question") or ""),
            answer=str(item.get("answer") or ""),
            expected_concepts=item.get("missing_concepts") or [],
            job_title=item.get("job_title"),
            job_description=str(item.get("job_description") or ""),
            candidate_name="the candidate",
            stage=item.get("stage"),
            turn_index=int(item.get("turn_index") or 1),
            is_follow_up=bool(item.get("is_follow_up")),
            follow_up_allowed=True,
            asked_questions=[],
            recent_turns=[],
            recent_lines=[],
            clarifications_used=0,
        )
        agree = bool(stored) and assessment.decision == stored
        if stored:
            compared += 1
            agreements += 1 if agree else 0
        stored_scores = item.get("scores") or {}
        rows.append({
            "turn": item.get("turn_index"),
            "stored": stored or None,
            "agent": assessment.decision,
            "agree": agree if stored else None,
            "stored_scores": stored_scores,
            "agent_scores": {
                "relevance": assessment.relevance,
                "depth": assessment.depth,
                "correctness": assessment.correctness,
            },
        })
    return {
        "compared": compared,
        "agreements": agreements,
        "agreement_pct": round(100 * agreements / compared, 1) if compared else None,
        "rows": rows,
    }


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: shadow_compare.py history.json")
    items = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    result = compare(items)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
