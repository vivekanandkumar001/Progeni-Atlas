"""Fairness regressions for interview evaluation.

Covers the two silent-bias sources fixed in this pass:
* head-only transcript truncation dropping the technical core of long interviews
* the heuristic fallback rewarding answer length
"""
from app.interview.core.scoring import confidence_band_90
from app.interview.policy import fallback_assessment
from app.services.llm_service import _head_tail
from core.calibration import compute_llm_human_calibration
from core.score_validation import compute_parity_slices, compute_threshold_analysis


def test_head_tail_keeps_both_ends_and_respects_limit():
    text = ("A" * 5000) + ("B" * 5000) + ("C" * 5000)
    out = _head_tail(text, 900)
    assert len(out) == 900
    assert out.startswith("A")
    assert out.endswith("C")
    assert "elided" in out


def test_head_tail_leaves_short_text_untouched():
    assert _head_tail("short", 100) == "short"
    assert _head_tail("", 100) == ""


def test_fallback_scores_do_not_reward_length():
    base = "cache invalidation uses a ttl and write-through invalidation on keys"
    short = fallback_assessment(question="q", answer=base, expected_concepts=["cache", "ttl"])
    long = fallback_assessment(question="q", answer=(base + " ") * 30, expected_concepts=["cache", "ttl"])
    assert (short.relevance, short.depth, short.correctness) == (
        long.relevance,
        long.depth,
        long.correctness,
    )


def test_fallback_is_capped_and_flagged_degraded():
    assessment = fallback_assessment(
        question="q",
        answer="token bucket per tenant with redis lua atomic refill and race condition handling",
        expected_concepts=["token bucket", "redis", "race condition"],
    )
    assert assessment.degraded is True
    assert max(assessment.relevance, assessment.depth, assessment.correctness) <= 7.0
    assert "human review" in assessment.notes.lower()


def test_confidence_band_degenerate_cases():
    assert confidence_band_90([]) is None
    single = confidence_band_90([70.0])
    assert single is not None
    assert single["half_width"] == 15.0
    assert single["evidence_turns"] == 1


def test_confidence_band_narrows_with_consistent_evidence():
    tight = confidence_band_90([70.0, 71.0, 69.0, 70.0])
    loose = confidence_band_90([20.0, 90.0, 40.0, 80.0])
    assert tight is not None and loose is not None
    assert tight["half_width"] < loose["half_width"]
    assert tight["low"] <= 70 <= tight["high"]


def _session(sid: str, human: float, llm_overall: float) -> dict:
    return {
        "id": sid,
        "rating_pass_a": {"overall": human},
        "rating_pass_b": {"overall": human},
        "scorecard": {"overall_score": llm_overall},
    }


def test_llm_human_calibration_detects_leniency():
    sessions = [_session(f"s{i}", 5.0, 90) for i in range(4)]
    report = compute_llm_human_calibration(sessions)
    assert report["paired_sessions"] == 4
    assert report["verdict"] == "LLM_LENIENT"
    assert report["overall_mean_delta_llm_minus_human"] == 4.0


def test_llm_human_calibration_needs_data():
    report = compute_llm_human_calibration([])
    assert report["paired_sessions"] == 0
    assert report["verdict"] == "INSUFFICIENT_DATA"


def _decided(score: float, decision: str, **extra) -> dict:
    return {"total_score": score, "hiring_status": decision, **extra}


def test_threshold_analysis_needs_enough_labels():
    report = compute_threshold_analysis([_decided(80, "selected")] * 5)
    assert report["verdict"] == "INSUFFICIENT_DATA"
    assert report["labeled_sessions"] == 5


def test_threshold_analysis_separates_labels():
    sessions = [_decided(s, "selected") for s in (85, 90, 80, 75, 88, 92, 78, 84, 86, 81)]
    sessions += [_decided(s, "rejected") for s in (20, 30, 25, 40, 35, 45, 15, 28, 33, 22)]
    report = compute_threshold_analysis(sessions)
    assert report["verdict"] == "SUFFICIENT_DATA"
    assert report["recommended_threshold_f1"] is not None
    best = [r for r in report["rows"] if r["threshold"] == report["recommended_threshold_f1"]][0]
    assert best["f1"] == 1.0
    assert best["precision"] == 1.0 and best["recall"] == 1.0


def test_parity_slices_flag_low_selection_group():
    sessions = []
    for _ in range(6):
        sessions.append(_decided(80, "selected", config={"language": "en"}))
        sessions.append(_decided(80, "rejected", config={"language": "hi"}))
    report = compute_parity_slices(sessions)
    rows = {r["group"]: r for r in report["slices"]["language"]}
    assert rows["en"]["selectionRate"] == 1.0
    assert rows["hi"]["selectionRate"] == 0.0
    assert rows["hi"]["adverseImpactFlagged"] is True
