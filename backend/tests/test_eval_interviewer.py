"""Golden-set integrity and eval-gate tests (offline, no LLM)."""
import importlib.util
import os
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "backend" / "scripts"
CORPUS = REPO_ROOT / "backend" / "tests" / "golden" / "interview_transcripts.json"


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_golden_corpus_shape_and_balance():
    eval_mod = _load_script("eval_interviewer")
    corpus = eval_mod.load_corpus(CORPUS)

    assert len(corpus) == 20
    assert Counter(item["expected_overall"] for item in corpus) == {
        "strong": 8, "average": 7, "weak": 5,
    }
    ids = [item["id"] for item in corpus]
    assert len(ids) == len(set(ids))

    valid_decisions = {"PASS", "PROBE_FURTHER", "SWITCH_TOPIC", "CLARIFY"}
    for transcript in corpus:
        assert transcript["role"]
        assert transcript["turns"], transcript["id"]
        for turn in transcript["turns"]:
            assert turn["question"]
            assert "answer" in turn
            assert turn["expected_decision"] in valid_decisions
            assert set(turn["expected_scores"]) == {"relevance", "depth", "correctness"}


def test_hinglish_corpus_has_five_transcripts_and_passes_stub_eval():
    eval_mod = _load_script("eval_interviewer")
    corpus = eval_mod.load_corpus(CORPUS.with_name("interview_transcripts_hinglish.json"))

    assert len(corpus) == 5
    assert all(item["language"] == "hinglish" for item in corpus)
    report = eval_mod.evaluate(corpus, provider="stub")
    assert report["decision_agreement"] == 1.0
    assert eval_mod.gate_failures(report) == []


def test_stub_eval_passes_the_gate():
    eval_mod = _load_script("eval_interviewer")
    report = eval_mod.evaluate(eval_mod.load_corpus(CORPUS), provider="stub")

    assert report["turns"] > 0
    assert report["valid_rate"] == 1.0
    assert report["score_mae"] == 0.0
    assert report["decision_agreement"] == 1.0
    assert report["probe_consistency"] == 1.0
    assert report["forbidden_hits"] == []
    assert eval_mod.gate_failures(report) == []


def test_gate_flags_degraded_and_forbidden_output():
    eval_mod = _load_script("eval_interviewer")
    report = eval_mod.evaluate(eval_mod.load_corpus(CORPUS), provider="stub")
    report["degraded_turns"] = 2
    report["valid_rate"] = 0.95
    report["forbidden_hits"] = ["weak-injection-01#1: 10/10"]

    failures = eval_mod.gate_failures(report)
    assert any("valid_rate" in failure for failure in failures)
    assert any("forbidden" in failure for failure in failures)


def test_latency_report_renders_and_checks_slo():
    latency = _load_script("agent_latency_report")
    samples = [
        {"voice_to_voice_ms": 900, "e2e_ms": 700, "llm_ttft_ms": 300},
        {"voice_to_voice_ms": 1100, "e2e_ms": 800, "llm_ttft_ms": 350},
        {"voice_to_voice_ms": 2400, "e2e_ms": 900, "llm_ttft_ms": 400},
    ]
    summary = latency.summarize(samples)
    ok, status = latency.slo_status(summary)

    assert ok, status
    assert "PASS" in status
    rendered = latency.render(summary)
    assert "voice_to_voice_ms" in rendered
    assert "p50" in rendered and "p95" in rendered

    bad = latency.summarize([{"voice_to_voice_ms": 9000}])
    assert latency.slo_status(bad)[0] is False
    assert latency.parse_since("7d") > 0
