"""The agent turn-commit boundary catches shape drift without breaking callers."""
import pytest
from pydantic import ValidationError

from app.interview.services.agent_payloads import AgentTurnPayload


def test_minimal_payload_is_valid():
    payload = AgentTurnPayload.model_validate({})
    assert payload.scores is None
    assert payload.probe is None
    assert payload.missing_concepts == []


def test_full_payload_is_valid_and_preserves_extra_keys():
    payload = AgentTurnPayload.model_validate({
        "idempotency_key": "turn-7-abc",
        "question_id": "q3",
        "answer": "I would shard by tenant id.",
        "decision": "PROBE_FURTHER",
        "scores": {"relevance": 8, "depth": 7.5, "correctness": 6, "relevance_score": 8},
        "probe": {"question": "How do you rebalance shards?", "dimension": "depth"},
        "missing_concepts": ["rebalancing"],
        "red_flags": [],
        "finished": False,
    })
    assert payload.scores.relevance == 8.0
    # extra keys survive so nothing the route stored is lost
    assert payload.scores.model_dump()["relevance_score"] == 8
    assert payload.probe.question == "How do you rebalance shards?"


def test_scores_sent_as_a_list_is_rejected():
    # This used to be silently treated as "no scores" and lost the evidence.
    with pytest.raises(ValidationError):
        AgentTurnPayload.model_validate({"scores": [8, 7, 6]})


def test_probe_sent_as_a_string_is_rejected():
    with pytest.raises(ValidationError):
        AgentTurnPayload.model_validate({"probe": "ask about caching"})


def test_missing_concepts_must_be_a_list():
    with pytest.raises(ValidationError):
        AgentTurnPayload.model_validate({"missing_concepts": "caching"})


def test_unknown_top_level_fields_are_ignored_for_forward_compatibility():
    payload = AgentTurnPayload.model_validate({"future_field": {"nested": True}})
    assert payload.scores is None
