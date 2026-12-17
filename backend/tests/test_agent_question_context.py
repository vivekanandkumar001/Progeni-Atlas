"""Server-authoritative turn context for the realtime agent."""
import asyncio

import httpx

from agent_runtime.context_client import (
    build_turn_context,
    fetch_session_context,
    resolve_question_context,
)
from agent_runtime.stt import STTService
from agent_runtime.turn import TurnState
from agent_runtime.vad import EnergyVad
from agent_runtime.voice_loop import VoiceLoop


class FakeSTT:
    provider = "fake"

    async def send(self, pcm):
        pass

    async def finish(self):
        return ""

    async def cancel(self):
        pass


class FakeLLM:
    async def stream(self, system, user):
        yield "{}"

    async def complete(self, system, user):
        return "{}"


class RecordingTTS:
    name = "recording-tts"

    def __init__(self):
        self.texts = []

    async def stream(self, text, *, cancel):
        self.texts.append(text)
        for _ in range(2):
            if cancel.is_set():
                return
            yield b"\x00\x01" * 320


class BlockingQuestionTTS:
    name = "blocking-tts"

    def __init__(self):
        self.started = False

    async def stream(self, text, *, cancel):
        self.started = True
        yield b"\x00\x01" * 320
        while not cancel.is_set():
            await asyncio.sleep(0.005)


def _loop(resolver=None, tts=None) -> VoiceLoop:
    async def factory(on_partial=None, language=None):
        return FakeSTT()

    return VoiceLoop(
        vad=EnergyVad(),
        stt_service=STTService(factory, factory),
        llm=FakeLLM(),
        tts=tts,
        question_resolver=resolver,
    )


def test_start_question_uses_server_question_and_context():
    async def resolver(question_id):
        return {
            "question_id": question_id,
            "question": "SERVER QUESTION",
            "context": {"job_title": "Server Role", "turn_index": 4},
        }

    loop = _loop(resolver)
    asyncio.run(
        loop.start_question(
            question_id="q1",
            question="CLIENT QUESTION",
            context={"job_title": "Client Role"},
        )
    )

    assert loop.turn.question == "SERVER QUESTION"
    assert loop._context["job_title"] == "Server Role"
    assert loop.turn.state is TurnState.LISTENING


def test_start_question_rejects_mismatched_question_id():
    async def resolver(question_id):
        return {"question_id": "other", "question": "X", "context": {}}

    events = []
    loop = _loop(resolver)
    loop.set_emit(events.append)

    asyncio.run(loop.start_question(question_id="q1", question="CLIENT"))

    assert loop.turn.state is TurnState.IDLE
    assert events and events[0]["code"] == "QUESTION_STALE"
    assert "CLIENT" not in str(events)


def test_start_question_rejects_resolver_failure():
    async def resolver(question_id):
        raise RuntimeError("internal api down")

    events = []
    loop = _loop(resolver)
    loop.set_emit(events.append)

    asyncio.run(loop.start_question(question_id="q1", question="CLIENT"))

    assert loop.turn.state is TurnState.IDLE
    assert events and events[0]["code"] == "QUESTION_STALE"


def test_without_resolver_direct_api_still_works():
    loop = _loop(None)
    asyncio.run(loop.start_question(question_id="q1", question="DIRECT"))
    assert loop.turn.question == "DIRECT"
    assert loop.turn.state is TurnState.LISTENING


def test_build_turn_context_maps_contract():
    data = {
        "contract": {
            "question_id": "q3-f1", "question": "Probe?", "turn": 3, "total_turns": 6,
            "is_follow_up": True, "current_stage": "Technical Core",
            "phase": {"id": "technical_core"}, "language": "hi",
        },
        "config": {"job_role": "Backend Engineer", "job_description": "JD"},
        "candidate_name": "Asha",
        "job_title": "Backend Engineer",
        "pending_probe": {"expected_concepts": ["index"]},
        "probe_counts": {"3": 1},
        "clarification_counts": {"3": 2},
        "difficulty_level": 4,
    }
    resolved = build_turn_context(data, "q3-f1")
    assert resolved["question"] == "Probe?"
    ctx = resolved["context"]
    assert ctx["is_follow_up"] is True
    assert ctx["probe_allowed"] is False
    assert ctx["expected_concepts"] == ["index"]
    assert ctx["clarifications_used"] == 2
    assert ctx["difficulty_level"] == 4
    assert ctx["is_last_turn"] is False
    assert build_turn_context(data, "q1") is None


def test_fetch_session_context_http_roundtrip():
    def handler(request):
        assert request.headers["X-Agent-Service-Token"] == "tok"
        return httpx.Response(200, json={"contract": {"question_id": "q1"}})

    async def run():
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        try:
            return await fetch_session_context(
                "s1", base_url="http://api", service_token="tok", client=client
            )
        finally:
            await client.aclose()

    data = asyncio.run(run())
    assert data["contract"]["question_id"] == "q1"


def test_question_speech_uses_server_text_and_records_first_audio():
    tts = RecordingTTS()

    async def resolver(question_id):
        return {"question_id": question_id, "question": "SERVER QUESTION", "context": {}}

    loop = _loop(resolver, tts)

    async def scenario():
        await loop.start_question(question_id="q1", question="CLIENT QUESTION")
        for _ in range(200):
            if tts.texts:
                break
            await asyncio.sleep(0)
        summary = loop.turn.metrics.summary()
        await loop.aclose()
        return summary

    summary = asyncio.run(scenario())
    assert tts.texts == ["SERVER QUESTION"]
    assert summary["question_first_audio_ms"] is not None
    assert summary["question_tts_ttfb_ms"] is not None


def test_interrupting_the_question_does_not_poison_the_reply_cancel():
    tts = BlockingQuestionTTS()
    loop = _loop(None, tts)
    loud = b"\x10\x27" * 320

    async def scenario():
        await loop.start_question(question_id="q1", question="A long question")
        for _ in range(5):
            await asyncio.sleep(0.001)
        assert tts.started
        for _ in range(6):  # candidate speaks over the question
            await loop.on_audio(loud, 0)
        for _ in range(50):
            if loop._question_cancel.is_set():
                break
            await asyncio.sleep(0.005)
        poisoned = loop._cancel_tts.is_set()
        await loop.aclose()
        return poisoned

    assert asyncio.run(scenario()) is False


def test_fetch_session_context_rejects_http_error():
    async def run():
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(403))
        )
        try:
            return await resolve_question_context(
                "s1", "q1", base_url="http://api", service_token="tok", client=client
            )
        finally:
            await client.aclose()

    assert asyncio.run(run()) is None
