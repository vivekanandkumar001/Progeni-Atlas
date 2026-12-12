"""Memory ablation: does a digest of OLDER turns improve the assessment?

Arms
----
baseline   last 3 turns only (what the agent does today)
treatment  last 2 turns + a <=300-char extractive digest of older turns

Metrics per arm: probe repetition (follow-up repeats an asked question),
anchor hit (follow-up references an older concept), mean score.

Usage (from the repo root)::

    # no LLM: show the digest and what each arm would send
    backend/venv/Scripts/python.exe backend/scripts/eval_memory.py --provider dry

    # real assessment calls (needs GEMINI_API_KEY)
    backend/venv/Scripts/python.exe backend/scripts/eval_memory.py --provider gemini
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(BACKEND / ".env")

DEFAULT_CORPUS = BACKEND / "tests" / "golden" / "memory_transcripts.json"
SCORE_KEYS = ("relevance", "depth", "correctness")


def tokens(text) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", str(text or "").lower()))


def jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def repeats_question(candidate: str, earlier_questions: list[str], threshold: float = 0.5) -> bool:
    cand = tokens(candidate)
    return any(
        jaccard(cand, tokens(question)) >= threshold
        for question in earlier_questions
        if str(question or "").strip()
    )


def build_digest(history: list[dict], keep_recent: int = 3, max_chars: int = 300) -> str:
    older = history[:-keep_recent] if keep_recent else list(history)
    if not older:
        return ""
    topics, gaps, flags, claims = [], [], [], []
    for item in older:
        if not isinstance(item, dict):
            continue
        question = str(item.get("question") or "").strip()
        if question:
            topics.append(question[:50])
        gaps.extend(str(c) for c in (item.get("missing_concepts") or []))
        flags.extend(str(f) for f in (item.get("red_flags") or []))
        answer = str(item.get("answer") or "").strip()
        if answer:
            claims.append(answer[:60])
    parts = []
    if topics:
        parts.append("Asked: " + "; ".join(dict.fromkeys(topics))[:110])
    if gaps:
        parts.append("Gaps: " + ", ".join(dict.fromkeys(gaps))[:70])
    if flags:
        parts.append("Flags: " + ", ".join(dict.fromkeys(flags))[:55])
    if claims:
        parts.append("Said: " + " | ".join(dict.fromkeys(claims))[:55])
    return ". ".join(parts)[:max_chars]


def arm_turns(history: list[dict], arm: str) -> list[dict]:
    recent = [
        {"question": h.get("question", ""), "answer": h.get("answer", "")}
        for h in history[-3:]
    ]
    if arm == "baseline":
        return recent
    digest = build_digest(history)
    if not digest:
        return recent
    # Appended newest: _build_user_message keeps the last 3, so this replaces
    # the oldest real turn (2 recent + digest vs 3 recent).
    return [*recent[-2:], {"question": "Earlier interview digest (older turns)", "answer": digest}]


def _probe_dict(assessment) -> dict:
    probe = getattr(assessment, "follow_up", None)
    if probe is None:
        return {}
    if hasattr(probe, "__dict__"):
        return dict(vars(probe))
    return probe if isinstance(probe, dict) else {}


def _anchor_hit(assessment, concepts: list[str]) -> bool:
    probe = _probe_dict(assessment)
    haystack = " ".join([
        str(getattr(assessment, "interviewer_line", "") or ""),
        str(probe.get("question") or ""),
        str(probe.get("anchored_on") or ""),
    ]).lower()
    return any(str(c).lower() in haystack for c in concepts if str(c).strip())


def _score(assessment) -> float:
    values = [float(getattr(assessment, k, 0) or 0) for k in SCORE_KEYS]
    return round(sum(values) / len(values), 2)


def evaluate_case(case: dict, provider: str) -> dict:
    history = case.get("turns") or []
    asked = [str(t.get("question") or "") for t in history]
    older_concepts = [
        str(c) for item in history[:-3] for c in (item.get("missing_concepts") or [])
    ] + [str(c) for c in (case.get("focus_concepts") or [])]
    rows = {}
    for arm in ("baseline", "treatment"):
        if provider == "dry":
            rows[arm] = {
                "turns_sent": arm_turns(history, arm),
                "digest_chars": len(build_digest(history)),
            }
            continue
        from app.interview.policy import assess_turn

        assessment = assess_turn(
            question=str(case.get("final_question") or ""),
            answer=str(case.get("final_answer") or ""),
            job_title=case.get("role"),
            candidate_name="Candidate",
            stage="technical_core",
            turn_index=len(history) + 1,
            follow_up_allowed=True,
            asked_questions=asked,
            recent_turns=arm_turns(history, arm),
        )
        probe = _probe_dict(assessment)
        rows[arm] = {
            "decision": assessment.decision,
            "score": _score(assessment),
            "probe": str(probe.get("question") or ""),
            "repeats": repeats_question(str(probe.get("question") or ""), asked),
            "anchors_older": _anchor_hit(assessment, older_concepts),
            "degraded": bool(getattr(assessment, "degraded", False)),
        }
    return {"id": case.get("id"), "arms": rows}


def summarize(results: list[dict]) -> dict:
    rows = [r for r in results if "decision" in (r["arms"].get("baseline") or {})]
    if not rows:
        return {}
    def arm_stats(arm: str) -> dict:
        arms = [r["arms"][arm] for r in rows]
        return {
            "repeat_rate": round(sum(1 for a in arms if a["repeats"]) / len(arms), 3),
            "anchor_rate": round(sum(1 for a in arms if a["anchors_older"]) / len(arms), 3),
            "avg_score": round(sum(a["score"] for a in arms) / len(arms), 2),
            "degraded": sum(1 for a in arms if a["degraded"]),
        }
    baseline, treatment = arm_stats("baseline"), arm_stats("treatment")
    return {
        "cases": len(rows),
        "baseline": baseline,
        "treatment": treatment,
        "repeat_delta": round(treatment["repeat_rate"] - baseline["repeat_rate"], 3),
        "anchor_delta": round(treatment["anchor_rate"] - baseline["anchor_rate"], 3),
        "score_delta": round(treatment["avg_score"] - baseline["avg_score"], 2),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("dry", "gemini"), default="dry")
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    cases = json.loads(args.corpus.read_text(encoding="utf-8"))
    results = [evaluate_case(case, args.provider) for case in cases]
    summary = summarize(results)
    if args.json:
        print(json.dumps({"results": results, "summary": summary}, indent=2))
    else:
        for result in results:
            print(result["id"])
            for arm, row in result["arms"].items():
                if args.provider == "dry":
                    print(f"  {arm:<10} digest={row['digest_chars']} chars, turns={len(row['turns_sent'])}")
                else:
                    print(f"  {arm:<10} decision={row['decision']:<13} score={row['score']:<5} "
                          f"repeat={row['repeats']} anchor={row['anchors_older']} degraded={row['degraded']}")
        if summary:
            print("\nSUMMARY")
            print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
