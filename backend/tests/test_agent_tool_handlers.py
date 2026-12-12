"""Production agent tool handlers: one commit per turn through the internal API."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_runtime.agent_tools import AgentToolHandlers  # noqa: E402
from agent_runtime.tools import decide_tool_calls  # noqa: E402


class FakeTurn:
    question_id = "q1"
    transcript = "I built a Redis cache with a stampede lock."
    turn_id = 3


class FakeLoop:
    def __init__(self):
        self.turn = FakeTurn()


class FakeResponse:
    def __init__(self, status_code=200, payload=None, text=""):
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text

    def json(self):
        return self._payload


class FakeClient:
    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.calls = []

    async def post(self, url, json=None, headers=None):
        self.calls.append({"url": url, "json": json, "headers": headers})
        return self.responses.pop(0) if self.responses else FakeResponse()


def _setup(responses=None, token="service-token"):
    client = FakeClient(responses)
    handlers = AgentToolHandlers("s1", service_token=token, client=client)
    handlers.attach(FakeLoop())
    return handlers, handlers.dispatcher(), client


def _score(decision="PASS"):
    return {
        "turn_id": 3,
        "intent": "answer",
        "relevance": 8,
        "depth": 7,
        "correctness": 6,
        "notes": "solid",
        "missing_concepts": ["failure mode"],
        "red_flags": [],
        "decision": decision,
        "interviewer_line": "Nice, the lock choice makes sense.",
    }


def test_score_turn_buffers_then_probe_commits_exactly_once():
    async def run():
        handlers, dispatcher, client = _setup([FakeResponse(payload={"outcome": "FOLLOW_UP"})])
        scored = await dispatcher.dispatch("score_turn", _score())
        assert scored.ok and scored.detail == {"buffered": True}
        assert client.calls == []

        probed = await dispatcher.dispatch("probe", {
            "turn_id": 3,
            "question": "What happens when the lock itself fails?",
            "dimension": "depth",
            "anchored_on": "the stampede lock",
            "rationale": "verifies failure handling",
        })
        assert probed.ok, probed.error
        assert len(client.calls) == 1
        call = client.calls[0]
        assert call["url"].endswith("/api/internal/agent/turn/s1")
        assert call["headers"]["X-Agent-Service-Token"] == "service-token"
        payload = call["json"]
        assert payload["question_id"] == "q1"
        assert payload["answer"].startswith("I built a Redis cache")
        assert payload["decision"] == "PROBE_FURTHER"
        assert payload["probe"]["question"].startswith("What happens")
        assert payload["scores"] == {"relevance": 8.0, "depth": 7.0, "correctness": 6.0}
        assert payload["interviewer_line"].startswith("Nice")
        assert payload["idempotency_key"] == "agent:s1:turn:3:commit"

    asyncio.run(run())


def test_next_question_commits_the_bridge():
    async def run():
        _, dispatcher, client = _setup([FakeResponse(payload={"finished": False})])
        await dispatcher.dispatch("score_turn", _score())
        result = await dispatcher.dispatch("next_question", {
            "turn_id": 3,
            "next_turn_index": 4,
            "bridged_text": "Let us move to how you would measure it.",
        })
        assert result.ok
        payload = client.calls[0]["json"]
        assert payload["decision"] == "PASS"
        assert payload["next_question_text"].startswith("Let us move")
        assert payload["finished"] is False

    asyncio.run(run())


def test_clarification_is_not_committed_as_a_turn():
    async def run():
        _, dispatcher, client = _setup()
        await dispatcher.dispatch("score_turn", _score(decision="CLARIFY"))
        result = await dispatcher.dispatch("next_question", {
            "turn_id": 3, "next_turn_index": 3, "bridged_text": None,
        })
        assert result.ok
        assert result.detail == {"skipped": "clarification"}
        assert client.calls == []

    asyncio.run(run())


def test_end_interview_marks_the_turn_finished():
    async def run():
        _, dispatcher, client = _setup([FakeResponse(payload={"finished": True})])
        await dispatcher.dispatch("score_turn", _score())
        result = await dispatcher.dispatch("end_interview", {"turn_id": 3, "reason": "completed"})
        assert result.ok
        assert client.calls[0]["json"]["finished"] is True
        assert result.detail["finished"] is True

    asyncio.run(run())


def test_record_proctoring_posts_the_disclosed_event():
    async def run():
        _, dispatcher, client = _setup([FakeResponse(payload={"warningCount": 2, "flagged": False})])
        result = await dispatcher.dispatch("record_proctoring", {
            "event_type": "tab_switch",
            "severity": "low",
            "detail": "left the tab",
            "ts_ms": 1234,
        })
        assert result.ok
        assert client.calls[0]["url"].endswith("/api/internal/agent/proctoring/s1")
        assert client.calls[0]["json"]["event_type"] == "tab_switch"
        assert result.detail == {"warningCount": 2, "flagged": False}

    asyncio.run(run())


def test_http_error_is_a_tool_failure_not_a_crash():
    async def run():
        _, dispatcher, _ = _setup([FakeResponse(status_code=409, text="QUESTION_STALE")])
        await dispatcher.dispatch("score_turn", _score())
        result = await dispatcher.dispatch("probe", {
            "turn_id": 3, "question": "What broke?", "anchored_on": "the lock",
        })
        assert result.ok is False
        assert "http_error" in (result.error or "")

    asyncio.run(run())


def test_missing_service_token_fails_closed():
    async def run():
        _, dispatcher, client = _setup(token="")
        await dispatcher.dispatch("score_turn", _score())
        result = await dispatcher.dispatch("probe", {
            "turn_id": 3, "question": "What broke?", "anchored_on": "the lock",
        })
        assert result.ok is False
        assert "not_configured" in (result.error or "")
        assert client.calls == []

    asyncio.run(run())


def test_decide_tool_calls_carries_the_spoken_line():
    calls = decide_tool_calls(
        {"decision": "PASS", "interviewer_line": "Nice, that trade-off is clear."},
        turn_id=1,
        next_turn_index=2,
        is_last_turn=False,
        probe_allowed=True,
    )
    assert calls[0][0] == "score_turn"
    assert calls[0][1]["interviewer_line"] == "Nice, that trade-off is clear."
