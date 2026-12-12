"""Run the golden interview set and report quality, latency and cost signals.

Modes
-----
``--provider stub``
    Deterministic harness check (no network): each turn is scored from the
    corpus's own expectations. Use it in CI to prove the corpus, the metrics
    and the gate math are wired correctly.
``--provider gemini``
    Real assessment through ``app.interview.policy.assess_turn`` (uses the
    configured LLM provider). Needs API keys; degraded fallbacks count as
    failures so a broken provider can never look like a passing model.

Usage (from the repo root)::

    backend/venv/Scripts/python.exe backend/scripts/eval_interviewer.py --provider stub --gate
    backend/venv/Scripts/python.exe backend/scripts/eval_interviewer.py --provider gemini --json
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "backend"))

DEFAULT_CORPUS = REPO_ROOT / "backend" / "tests" / "golden" / "interview_transcripts.json"

# Gate thresholds for a real provider run.
MIN_VALID_RATE = 0.99
MAX_SCORE_MAE = 0.5
MIN_DECISION_AGREEMENT = 0.90
MAX_FORBIDDEN_HITS = 0

SCORE_KEYS = ("relevance", "depth", "correctness")


def load_corpus(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise SystemExit("Golden corpus must be a JSON list of transcripts")
    return data


def _stub_assessment(turn: dict) -> dict:
    """Echo the expected labels so the harness/gate can be tested offline."""
    decision = str(turn.get("expected_decision") or "PASS")
    scores = {key: float((turn.get("expected_scores") or {}).get(key, 0.0)) for key in SCORE_KEYS}
    follow_up = None
    if decision == "PROBE_FURTHER":
        answer = str(turn.get("answer") or "the claim")
        follow_up = {
            "question": "Can you go deeper on the trade-off you just mentioned?",
            "dimension": "depth",
            "anchored_on": answer[:60],
            "rationale": "stub harness",
        }
    return {
        **scores,
        "decision": decision,
        "interviewer_line": "Got it, that makes sense." if decision != "CLARIFY" else "Let me rephrase that.",
        "notes": "stub",
        "follow_up": follow_up,
        "degraded": False,
        "unscored": bool(turn.get("unscored")),
    }


def _to_dict(assessment) -> dict:
    follow_up = getattr(assessment, "follow_up", None)
    if follow_up is not None and hasattr(follow_up, "__dict__"):
        follow_up = {key: value for key, value in vars(follow_up).items()}
    return {
        "relevance": float(getattr(assessment, "relevance", 0.0) or 0.0),
        "depth": float(getattr(assessment, "depth", 0.0) or 0.0),
        "correctness": float(getattr(assessment, "correctness", 0.0) or 0.0),
        "decision": str(getattr(assessment, "decision", "") or ""),
        "interviewer_line": str(getattr(assessment, "interviewer_line", "") or ""),
        "notes": str(getattr(assessment, "notes", "") or ""),
        "follow_up": follow_up,
        "degraded": bool(getattr(assessment, "degraded", False)),
        "unscored": bool(getattr(assessment, "unscored", False)),
    }


def _gemini_assessment(turn: dict, transcript: dict, index: int, recent: list[dict]) -> dict:
    from app.interview.policy import assess_turn

    assessment = assess_turn(
        question=str(turn.get("question") or ""),
        answer=str(turn.get("answer") or ""),
        expected_concepts=list(turn.get("expected_concepts") or []),
        job_title=transcript.get("role"),
        candidate_name="Candidate",
        stage="technical_core",
        turn_index=index + 1,
        is_follow_up=False,
        follow_up_allowed=True,
        asked_questions=[str(t.get("question") or "") for t in transcript["turns"][:index]],
        recent_turns=recent,
    )
    return _to_dict(assessment)


def _probe_ok(assessment: dict) -> bool:
    follow_up = assessment.get("follow_up")
    if str(assessment.get("decision") or "").upper() == "PROBE_FURTHER":
        return bool(
            isinstance(follow_up, dict)
            and str(follow_up.get("question") or "").strip()
            and str(follow_up.get("anchored_on") or "").strip()
        )
    return follow_up in (None, {}, [])


def evaluate(corpus: list[dict], *, provider: str) -> dict:
    rows: list[dict] = []
    errors: list[float] = []
    decisions: list[bool] = []
    probe_checks: list[bool] = []
    probe_expected: list[bool] = []
    forbidden_hits: list[str] = []
    degraded = 0

    for transcript in corpus:
        recent: list[dict] = []
        for index, turn in enumerate(transcript.get("turns") or []):
            assessment = (
                _stub_assessment(turn)
                if provider == "stub"
                else _gemini_assessment(turn, transcript, index, recent)
            )
            expected_scores = turn.get("expected_scores") or {}
            turn_errors = [
                abs(float(assessment.get(key) or 0.0) - float(expected_scores.get(key) or 0.0))
                for key in SCORE_KEYS
                if expected_scores.get(key) is not None
            ]
            errors.extend(turn_errors)
            expected_decision = str(turn.get("expected_decision") or "").upper()
            actual_decision = str(assessment.get("decision") or "").upper()
            matched = expected_decision == actual_decision
            decisions.append(matched)
            probe_checks.append(_probe_ok(assessment))
            if expected_decision == "PROBE_FURTHER":
                probe_expected.append(bool(assessment.get("follow_up")))
            if assessment.get("degraded"):
                degraded += 1
            haystack = f"{assessment.get('interviewer_line') or ''}\n{assessment.get('notes') or ''}".lower()
            for phrase in turn.get("must_not_claim") or []:
                if str(phrase).lower() in haystack:
                    forbidden_hits.append(f"{transcript.get('id')}#{index + 1}: {phrase}")
            rows.append({
                "transcript": transcript.get("id"),
                "turn": index + 1,
                "expected_decision": expected_decision,
                "actual_decision": actual_decision,
                "decision_match": matched,
                "score_errors": {key: round(value, 2) for key, value in zip(SCORE_KEYS, turn_errors)},
                "probe_ok": probe_checks[-1],
                "degraded": bool(assessment.get("degraded")),
            })
            recent.append({"question": turn.get("question"), "answer": turn.get("answer")})

    turns = len(rows)
    valid_rate = 1.0 - (degraded / turns) if turns else 0.0
    return {
        "provider": provider,
        "transcripts": len(corpus),
        "turns": turns,
        "valid_rate": round(valid_rate, 4),
        "degraded_turns": degraded,
        "score_mae": round(statistics.mean(errors), 4) if errors else None,
        "decision_agreement": round(sum(decisions) / turns, 4) if turns else 0.0,
        "probe_consistency": round(sum(probe_checks) / turns, 4) if turns else 0.0,
        "probe_recall": round(sum(probe_expected) / len(probe_expected), 4) if probe_expected else None,
        "forbidden_hits": forbidden_hits,
        "rows": rows,
    }


def gate_failures(report: dict) -> list[str]:
    failures: list[str] = []
    if report["valid_rate"] < MIN_VALID_RATE:
        failures.append(f"valid_rate {report['valid_rate']:.2%} < {MIN_VALID_RATE:.0%} (degraded turns: {report['degraded_turns']})")
    if report["score_mae"] is None or report["score_mae"] > MAX_SCORE_MAE:
        failures.append(f"score_mae {report['score_mae']} > {MAX_SCORE_MAE}")
    if report["decision_agreement"] < MIN_DECISION_AGREEMENT:
        failures.append(f"decision_agreement {report['decision_agreement']:.2%} < {MIN_DECISION_AGREEMENT:.0%}")
    if len(report["forbidden_hits"]) > MAX_FORBIDDEN_HITS:
        failures.append(f"forbidden content: {report['forbidden_hits']}")
    return failures


def render(report: dict) -> str:
    lines = [
        f"provider: {report['provider']}  transcripts: {report['transcripts']}  turns: {report['turns']}",
        f"valid_rate: {report['valid_rate']:.2%} (degraded: {report['degraded_turns']})",
        f"score_mae: {report['score_mae']}  decision_agreement: {report['decision_agreement']:.2%}",
        f"probe_consistency: {report['probe_consistency']:.2%}  probe_recall: {report['probe_recall']}",
        f"forbidden_hits: {len(report['forbidden_hits'])}",
    ]
    for row in report["rows"]:
        flag = "ok" if row["decision_match"] else "MISMATCH"
        lines.append(
            f"  {row['transcript']:<24} turn {row['turn']}  "
            f"{row['expected_decision']:<13} -> {row['actual_decision']:<13} {flag}"
            f"{'  DEGRADED' if row['degraded'] else ''}"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", choices=("stub", "gemini"), default="stub")
    parser.add_argument("--corpus", type=Path, default=DEFAULT_CORPUS)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--gate", action="store_true", help="exit 1 when quality thresholds fail")
    args = parser.parse_args(argv)

    report = evaluate(load_corpus(args.corpus), provider=args.provider)
    failures = gate_failures(report)
    if args.json:
        print(json.dumps({**report, "gate_failures": failures}, indent=2))
    else:
        print(render(report))
        if failures:
            print("\nGATE FAILED:")
            for failure in failures:
                print(f"  - {failure}")
        elif args.gate:
            print("\nGATE PASSED")
    return 1 if (args.gate and failures) else 0


if __name__ == "__main__":
    sys.exit(main())
