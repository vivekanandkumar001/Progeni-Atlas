"""Long-term memory ablation harness: pure metrics and arm construction."""
import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "eval_memory.py"


def _load():
    spec = importlib.util.spec_from_file_location("eval_memory", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _history(n=6):
    return [
        {
            "question": f"Question {i} about caching",
            "answer": f"Answer {i}",
            "missing_concepts": [f"gap-{i}"],
            "red_flags": [f"flag-{i}"] if i == 1 else [],
        }
        for i in range(1, n + 1)
    ]


def test_digest_keeps_older_context_but_not_recent_turns():
    mod = _load()
    digest = mod.build_digest(_history())
    assert "gap-1" in digest and "gap-3" in digest
    assert "gap-4" not in digest and "gap-6" not in digest
    assert "flag-1" in digest
    assert len(digest) <= 300


def test_arms_are_three_turns_and_treatment_ends_with_digest():
    mod = _load()
    history = _history()
    baseline = mod.arm_turns(history, "baseline")
    treatment = mod.arm_turns(history, "treatment")
    assert len(baseline) == len(treatment) == 3
    assert baseline[-1]["question"] == history[-1]["question"]
    assert treatment[-1]["question"].startswith("Earlier interview digest")
    assert "gap-1" in treatment[-1]["answer"]
    assert treatment[0]["question"] == history[-2]["question"]  # last 2 real + digest


def test_repeat_detection_and_summary_math():
    mod = _load()
    assert mod.repeats_question(
        "What happens when a hot cache key expires under load?",
        ["What happens when a hot key expires under load?"],
    )
    assert not mod.repeats_question(
        "How do you roll out a new cache prefix?",
        ["What happens when a hot cache key expires under load?"],
    )

    results = [
        {"id": "a", "arms": {
            "baseline": {"decision": "PASS", "score": 6.0, "repeats": True, "anchors_older": False, "degraded": False},
            "treatment": {"decision": "PASS", "score": 6.0, "repeats": False, "anchors_older": True, "degraded": False},
        }},
        {"id": "b", "arms": {
            "baseline": {"decision": "PASS", "score": 8.0, "repeats": False, "anchors_older": False, "degraded": False},
            "treatment": {"decision": "PROBE_FURTHER", "score": 8.0, "repeats": False, "anchors_older": True, "degraded": False},
        }},
    ]
    summary = mod.summarize(results)
    assert summary["cases"] == 2
    assert summary["baseline"]["repeat_rate"] == 0.5
    assert summary["treatment"]["repeat_rate"] == 0.0
    assert summary["repeat_delta"] == -0.5
    assert summary["anchor_delta"] == 1.0
    assert summary["score_delta"] == 0.0
