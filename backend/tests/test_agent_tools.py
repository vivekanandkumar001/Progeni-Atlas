"""Phase 4 - in-loop tool schemas, dispatcher and decision matrix."""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_runtime.tools import (  # noqa: E402
    ToolDispatcher,
    ToolError,
    decide_tool_calls,
    parse_arguments,
    stable_key,
)


def test_parse_arguments_validates_and_clamps():
    args = parse_arguments("score_turn", {"turn_id": 1, "relevance": 7, "depth": 6, "correctness": 8})
    assert args.relevance == 7
    with pytest.raises(ToolError) as exc:
        parse_arguments("score_turn", {"turn_id": 1, "relevance": 99})
    assert exc.value.code == "invalid_args"
    with pytest.raises(ToolError) as exc:
        parse_arguments("score_turn", {})
    assert exc.value.code == "invalid_args"
    with pytest.raises(ToolError) as exc:
        parse_arguments("does_not_exist", {})
    assert exc.value.code == "unknown_tool"


def test_stable_key_is_deterministic_and_scoped():
    assert stable_key("answer", "s1", 2) == stable_key("answer", "s1", 2)
    assert stable_key("answer", "s1", 2) != stable_key("answer", "s1", 3)


def test_dispatcher_executes_and_memoises():
    async def handler(args):
        return {"turn_id": args.turn_id, "runs": 1}

    async def scenario():
        dispatcher = ToolDispatcher({"score_turn": handler})
        first = await dispatcher.dispatch("score_turn", {"turn_id": 3}, idempotency_key="k1")
        second = await dispatcher.dispatch("score_turn", {"turn_id": 3}, idempotency_key="k1")
        return first, second

    first, second = asyncio.run(scenario())
    assert first.ok and first.detail["turn_id"] == 3
    assert second.cached is True
    assert second.detail == first.detail


def test_dispatcher_captures_handler_failure_and_missing_handler():
    async def boom(args):
        raise RuntimeError("db down")

    async def scenario():
        dispatcher = ToolDispatcher({"score_turn": boom})
        failed = await dispatcher.dispatch("score_turn", {"turn_id": 1})
        missing = await dispatcher.dispatch("probe", {"turn_id": 1, "question": "Why this index?"})
        return failed, missing

    failed, missing = asyncio.run(scenario())
    assert failed.ok is False and "db down" in failed.error
    assert missing.ok is False and missing.error == "no_handler"


def test_decision_matrix_pass_advances():
    calls = decide_tool_calls(
        {"decision": "PASS", "relevance": 7},
        turn_id=2, next_turn_index=3, is_last_turn=False, probe_allowed=True,
    )
    names = [name for name, _ in calls]
    assert names == ["score_turn", "next_question"]
    assert calls[1][1]["next_turn_index"] == 3


def test_decision_matrix_probe_only_when_allowed_and_valid():
    assessment = {
        "decision": "PROBE_FURTHER",
        "follow_up": {"question": "How does the queue drain when the consumer dies?", "dimension": "depth"},
    }
    allowed = decide_tool_calls(assessment, turn_id=2, next_turn_index=3, is_last_turn=False, probe_allowed=True)
    assert [name for name, _ in allowed] == ["score_turn", "probe"]
    blocked = decide_tool_calls(assessment, turn_id=2, next_turn_index=3, is_last_turn=False, probe_allowed=False)
    assert [name for name, _ in blocked] == ["score_turn", "next_question"]
    no_question = decide_tool_calls(
        {"decision": "PROBE_FURTHER", "follow_up": {"dimension": "depth"}},
        turn_id=2, next_turn_index=3, is_last_turn=False, probe_allowed=True,
    )
    assert [name for name, _ in no_question] == ["score_turn", "next_question"]


def test_decision_matrix_last_turn_ends():
    calls = decide_tool_calls(
        {"decision": "PASS", "bridged_next_question": "ignored"},
        turn_id=6, next_turn_index=6, is_last_turn=True, probe_allowed=True,
    )
    assert [name for name, _ in calls] == ["score_turn", "end_interview"]
