"""One competency taxonomy, one explicit turn-dimension mapping, stable numbers.

These are characterization tests: they lock the CURRENT scoring contract so a
future refactor cannot silently change hiring-visible numbers. Changing any
golden value here requires calibration data (backend/eval/quality/).
"""
from app.interview.core.competencies import (
    CANONICAL_COMPETENCIES,
    SCORING_KEY_TO_CANONICAL,
    normalize_competency,
)
from app.interview.core.scoring import (
    DEFAULT_WEIGHTS,
    STANDARD_COMPETENCIES,
    TURN_DIMENSION_TO_COMPETENCY,
    compute_recommendation,
    derive_scoring_breakdown,
)

CANONICAL_IDS = {row["id"] for row in CANONICAL_COMPETENCIES}


def test_every_scoring_competency_has_a_canonical_id():
    for row in STANDARD_COMPETENCIES:
        assert row["canonical"] in CANONICAL_IDS
        assert SCORING_KEY_TO_CANONICAL[row["name"]] == row["canonical"]


def test_normalizer_agrees_with_declared_mapping():
    for key, canonical in SCORING_KEY_TO_CANONICAL.items():
        assert normalize_competency(key)["id"] == canonical


def test_turn_dimension_mapping_is_complete_and_within_weights():
    assert set(TURN_DIMENSION_TO_COMPETENCY) == {"relevance", "depth", "correctness"}
    assert set(TURN_DIMENSION_TO_COMPETENCY.values()) <= set(DEFAULT_WEIGHTS)
    # systemArchitecture is a category-weighted blend, not a 1:1 dimension.
    assert "systemArchitecture" not in TURN_DIMENSION_TO_COMPETENCY.values()


def test_scoring_breakdown_golden_numbers_unchanged():
    turns = [
        {"relevance": 7.0, "depth": 8.0, "correctness": 6.0},
        {"relevance": 5.5, "depth": 6.5, "correctness": 9.0},
        {"scores": {"relevance": 8.0, "depth": 7.0, "correctness": 5.0}},
    ]
    out = derive_scoring_breakdown(turns, category="Backend")
    assert out["overallScore"] == 69.7
    assert out["recommendation"] == "LEAN_HIRE"
    assert out["breakdown"] == {
        "technicalDepth": 71.7,
        "systemArchitecture": 69.2,
        "communication": 68.3,
        "problemSolving": 66.7,
    }


def test_recommendation_thresholds_unchanged():
    values = (85, 84.9, 70, 69.9, 55, 54.9)
    assert [compute_recommendation(v) for v in values] == [
        "STRONG_HIRE",
        "HIRE",
        "HIRE",
        "LEAN_HIRE",
        "LEAN_HIRE",
        "REJECT",
    ]
