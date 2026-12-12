"""P1 agent improvements: memory, second pass, Hinglish routing, fallback metrics.

All offline: fake STT/LLM/TTS adapters, in-memory event log, fake Mongo collections.
"""
import asyncio
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_runtime import metrics as agent_metrics  # noqa: E402
from agent_runtime import tts as agent_tts  # noqa: E402
from agent_runtime.main import _batch_language, _deepgram_language  # noqa: E402
from agent_runtime.resilience import CircuitBreaker  # noqa: E402
from agent_runtime.stt import ResilientSTTStream, STTService  # noqa: E402
from agent_runtime.telemetry import METRICS  # noqa: E402
from agent_runtime.tools import ToolDispatcher  # noqa: E402
from agent_runtime.vad import EnergyVad  # noqa: E402
from agent_runtime.voice_loop import VoiceLoop  # noqa: E402
from app.interview import agent_routes, worker  # noqa: E402
from core import cost_model  # noqa: E402
from routes import cost_routes  # noqa: E402

LOUD = (b"\x10\x27" * 320)
QUIET = (b"\x00\x00" * 320)


# --------------------------------------------------------------------------- #
# Fakes
# --------------------------------------------------------------------------- #

class FakeSTT:
    provider = "fake-stream"

    def __init__(self):
        self.on_partial = None
        self.frames = 0

    async def send(self, pcm):
        self.frames += 1
        if self.frames == 3 and self.on_partial:
            self.on_partial("I built a Redis cache")

    async def finish(self):
        return "I built a Redis cache with an LRU eviction policy."

    async def cancel(self):
        pass


class FakeStream:
    provider = "fake"

    async def send(self, pcm):
        pass

    async def finish(self):
        return ""

    async def cancel(self):
        pass


class CapturingLLM:
    """Returns one queued assessment per call and records every user prompt."""

    def __init__(self, *payloads):
        self.payloads = list(payloads)
        self.users = []

    async def stream(self, system, user):
        self.users.append(user)
        payload = self.payloads[min(len(self.users) - 1, len(self.payloads) - 1)]
        step = 7
        for i in range(0, len(payload), step):
            yield payload[i:i + step]

    async def complete(self, system, user):
        return "".join([chunk async for chunk in self.stream(system, user)])


class FakeTTS:
    name = "fake-tts"

    async def stream(self, text, *, cancel):
        yield b"\x00\x01" * 320
        yield b"\x00\x01" * 320


def make_stt_service():
    async def primary(on_partial):
        stream = FakeSTT()
        stream.on_partial = on_partial
        return stream

    async def fallback():
        return FakeStream()

    return STTService(primary, fallback)


async def run_turn(loop, ts, question="Tell me about caching.", question_id="q1"):
    events = []
    loop.set_emit(events.append)
    await loop.start_question(question_id=question_id, question=question)

    for _ in range(6):
        ts[0] += 20
        await loop.on_audio(LOUD, ts[0])
    for _ in range(70):
        ts[0] += 20
        await loop.on_audio(QUIET, ts[0])

    for _ in range(300):
        await asyncio.sleep(0)
        if any(event.get("type") == "turn_complete" for event in events):
            break
    return events


def make_loop(llm, *, tools=None):
    ts = [0]
    loop = VoiceLoop(
        vad=EnergyVad(),
        stt_service=make_stt_service(),
        llm=llm,
        tts=FakeTTS(),
        tools=tools,
        clock=lambda: ts[0],
    )
    return loop, ts


# --------------------------------------------------------------------------- #
# Memory
# --------------------------------------------------------------------------- #

PASS_JSON = '{"interviewer_line": "Got it.", "decision": "PASS", "relevance": 7, "depth": 6, "correctness": 7}'


def test_memory_carries_previous_turn_into_the_next_prompt():
    async def run():
        llm = CapturingLLM(PASS_JSON)
        loop, ts = make_loop(llm)
        await run_turn(loop, ts, question="Tell me about caching.", question_id="q1")
        await run_turn(loop, ts, question="How would you measure hit rate?", question_id="q2")
        await loop.aclose()

        second_prompt = llm.users[1]
        assert "Tell me about caching." in second_prompt
        assert "I built a Redis cache" in second_prompt
        assert "Tell me about caching." in second_prompt

    asyncio.run(run())


def test_context_seeds_memory_after_reconnect():
    async def run():
        llm = CapturingLLM(PASS_JSON)
        loop, ts = make_loop(llm)
        loop.set_emit(lambda event: None)
        await loop.start_question(
            question_id="q5",
            question="Next question",
            context={
                "recent_turns": [
                    {"question": "Old question", "answer": "Old answer"},
                    {"question": "Q4", "answer": "A4"},
                    {"question": "Q3", "answer": "A3"},
                    {"question": "Q2", "answer": "A2"},
                ],
                "asked_questions": ["Q1", "Q2"],
                "language": "hinglish",
            },
        )
        for _ in range(6):
            ts[0] += 20
            await loop.on_audio(LOUD, ts[0])
        for _ in range(70):
            ts[0] += 20
            await loop.on_audio(QUIET, ts[0])
        for _ in range(300):
            await asyncio.sleep(0)
            if llm.users:
                break
        await loop.aclose()

        prompt = llm.users[0]
        assert "Old question" not in prompt          # capped to the last 3
        assert "Q4" in prompt and "A4" in prompt
        assert "Candidate language: hinglish" in prompt

    asyncio.run(run())


# --------------------------------------------------------------------------- #
# Second pass
# --------------------------------------------------------------------------- #

def test_second_pass_triggers_only_on_suspicious_turns():
    reason = VoiceLoop._second_pass_reason
    assert reason(None) == "invalid_json"
    assert reason({"decision": "PASS", "relevance": 7, "depth": 6, "correctness": 6}) == ""
    assert reason({"decision": "PROBE_FURTHER", "follow_up": None}) == "probe_without_anchor"
    assert reason({"decision": "PASS", "red_flags": ["claims prod experience"]}) == "red_flags"
    assert reason({"decision": "PASS", "depth": 9, "correctness": 2}) == "score_conflict"
    assert reason({
        "decision": "PROBE_FURTHER",
        "follow_up": {"question": "What broke?", "anchored_on": "the retry loop"},
    }) == ""


def test_second_pass_merge_never_raises_scores_and_rejects_unanchored_probe():
    merged = VoiceLoop._merge_second_pass(
        {"relevance": 8, "depth": 8, "correctness": 8, "decision": "PASS"},
        {
            "relevance": 9, "depth": 9, "correctness": 9,
            "decision": "PROBE_FURTHER",
            "follow_up": {"question": "Why?", "anchored_on": ""},
        },
    )
    assert merged["relevance"] == 8
    assert merged["depth"] == 8
    assert merged["correctness"] == 8
    assert merged["decision"] == "PASS"
    assert merged["follow_up"] is None


def test_second_pass_recovers_scores_when_the_first_json_was_invalid():
    merged = VoiceLoop._merge_second_pass(
        {},
        {"relevance": 8, "depth": 7, "correctness": 9, "decision": "PASS"},
    )
    assert merged["relevance"] == 8
    assert merged["depth"] == 7
    assert merged["correctness"] == 9


def test_second_pass_is_skipped_when_latency_budget_or_session_cap_is_hit():
    async def run():
        llm = CapturingLLM(PASS_JSON)
        loop, ts = make_loop(llm)
        await loop.start_question(question_id="q1", question="Q")
        loop._turn.metrics.mark("llm_request", 0)
        ts[0] = 3000  # 3s already spent on this turn
        assert await loop._run_second_pass({}, loop._turn.turn_id) is None
        assert llm.users == []

        loop._second_pass_used = 2
        ts[0] = 10
        assert await loop._run_second_pass({}, loop._turn.turn_id) is None
        assert llm.users == []
        await loop.aclose()

    asyncio.run(run())


def test_memory_control_message_roundtrip():
    from agent_runtime import protocol as proto

    raw = proto.dump_control(proto.MemoryMsg(memory={"language": "hi", "recent_turns": []}))
    parsed = proto.parse_control(raw)
    assert isinstance(parsed, proto.MemoryMsg)
    assert parsed.memory == {"language": "hi", "recent_turns": []}


def test_memory_prompt_stays_within_budget():
    from app.interview.policy import _build_user_message

    message = _build_user_message(
        question="Q" * 120,
        expected_concepts=["a", "b", "c"],
        answer="A" * 2000,
        job_title="Backend Engineer",
        job_description="J" * 1200,
        candidate_name="Ravi",
        stage="technical_core",
        turn_index=6,
        is_follow_up=False,
        follow_up_allowed=True,
        asked_questions=["q" * 60] * 6,
        recent_turns=[{"question": "q" * 120, "answer": "a" * 2000}] * 3,
        clarifications_used=0,
        language="hinglish",
    )
    assert "Candidate language: hinglish" in message
    # Worst case: 2,000-char answer + 3 memory turns + 5 asked questions + JD.
    assert len(message) < 5500


def test_second_pass_runs_and_feeds_corrected_probe_to_tools():
    first = '{"interviewer_line": "Got it.", "decision": "PROBE_FURTHER", "relevance": 7, "depth": 7, "correctness": 7}'
    corrected = (
        '{"interviewer_line": "Got it.", "decision": "PROBE_FURTHER", "relevance": 7, "depth": 7, '
        '"correctness": 7, "follow_up": {"question": "What happens on a stampede?", "dimension": "depth", '
        '"anchored_on": "the cache miss path", "rationale": "verifies concurrency"}}'
    )

    async def run():
        probes = []

        async def record_probe(args):
            probes.append(args.question)
            return {"ok": True}

        async def record_score(args):
            return {"ok": True}

        dispatcher = ToolDispatcher({
            "score_turn": record_score,
            "probe": record_probe,
            "next_question": record_score,
        })
        llm = CapturingLLM(first, corrected)
        loop, ts = make_loop(llm, tools=dispatcher)
        events = await run_turn(loop, ts)
        await loop.aclose()
        assert len(llm.users) == 2, "second pass should run exactly once"
        assert probes == ["What happens on a stampede?"]
        assert any(e.get("type") == "tool_result" and e.get("tool") == "probe" for e in events)

    asyncio.run(run())


# --------------------------------------------------------------------------- #
# Hinglish routing
# --------------------------------------------------------------------------- #

def test_language_routing_helpers():
    assert _deepgram_language("en") == "en-US"
    assert _deepgram_language("hinglish") == "multi"
    assert _deepgram_language("hi") == "multi"
    assert _deepgram_language("te") == "multi"
    assert _deepgram_language("Tamil") == "multi"
    assert _batch_language("en") == "en"
    assert _batch_language("hinglish") == "hi"
    assert _batch_language("te") == "te"
    assert _batch_language("ta") == "ta"
    assert _batch_language(None) == "en"


def test_edge_tts_switches_to_matching_indic_voice():
    adapter = agent_tts.EdgeTTSAdapter("en-US-AvaNeural")
    assert adapter.LANGUAGE_VOICES == {
        "hinglish": "en-IN-NeerjaNeural",
        "hi": "hi-IN-SwaraNeural",
        "te": "te-IN-ShrutiNeural",
        "ta": "ta-IN-PallaviNeural",
    }
    adapter.set_language("hinglish")
    assert adapter._voice == "en-IN-NeerjaNeural"
    adapter.set_language("hi")
    assert adapter._voice == "hi-IN-SwaraNeural"
    adapter.set_language("te")
    assert adapter._voice == "te-IN-ShrutiNeural"
    adapter.set_language("ta")
    assert adapter._voice == "ta-IN-PallaviNeural"
    adapter.set_language("en")
    assert adapter._voice == "en-US-AvaNeural"


def test_stt_service_passes_language_only_when_factory_accepts_it():
    async def run():
        seen = {}

        async def modern(on_partial, language=None):
            seen["language"] = language
            return FakeStream()

        async def legacy(on_partial):
            seen["legacy_called"] = True
            return FakeStream()

        async def fallback():
            return FakeStream()

        await STTService(modern, fallback).open(language="hinglish")
        assert seen["language"] == "hinglish"
        await STTService(legacy, fallback).open(language="hinglish")
        assert seen["legacy_called"] is True

    asyncio.run(run())


# --------------------------------------------------------------------------- #
# Fallback metrics
# --------------------------------------------------------------------------- #

def test_stt_switch_increments_provider_metric():
    class Failing:
        provider = "primary"

        async def send(self, pcm):
            raise RuntimeError("down")

        async def finish(self):
            return ""

        async def cancel(self):
            pass

    class Ok:
        provider = "fallback"

        async def send(self, pcm):
            pass

        async def finish(self):
            return "ok"

        async def cancel(self):
            pass

    async def run():
        stream = ResilientSTTStream(Failing(), Ok(), CircuitBreaker("t"))
        before = METRICS.value(
            "stt_provider_switches", previous="primary", current="fallback", reason="send_error"
        )
        await stream.send(b"frame")
        after = METRICS.value(
            "stt_provider_switches", previous="primary", current="fallback", reason="send_error"
        )
        assert after - before == 1

    asyncio.run(run())


def test_tts_fallback_increments_provider_metrics():
    class BadTTS:
        name = "bad"

        async def stream(self, text, *, cancel):
            raise RuntimeError("tts down")
            yield b""  # pragma: no cover

    class GoodTTS:
        name = "good"

        async def stream(self, text, *, cancel):
            yield b"pcm"

    async def run():
        adapter = agent_tts.FallbackTTSAdapter([BadTTS(), GoodTTS()])
        before_fail = METRICS.value("tts_provider_failures", provider="bad")
        before_fb = METRICS.value("tts_fallbacks", provider="good")
        out = b"".join([chunk async for chunk in adapter.stream("hi", cancel=asyncio.Event())])
        assert out == b"pcm"
        assert METRICS.value("tts_provider_failures", provider="bad") - before_fail == 1
        assert METRICS.value("tts_fallbacks", provider="good") - before_fb == 1

    asyncio.run(run())


# --------------------------------------------------------------------------- #
# Async scorecard worker
# --------------------------------------------------------------------------- #

class FakeJobsCollection:
    def __init__(self):
        self.docs = []
        self.indexes = []

    def create_index(self, keys, name=None):
        self.indexes.append((keys, name))
        return name

    def update_one(self, query, update, upsert=False):
        if "idempotency_key" in query:
            for doc in self.docs:
                if doc.get("idempotency_key") == query["idempotency_key"]:
                    return SimpleNamespace(upserted_id=None)
            doc = {"_id": f"job-{len(self.docs)}", **(update.get("$setOnInsert") or {})}
            self.docs.append(doc)
            return SimpleNamespace(upserted_id=doc["_id"])
        for doc in self.docs:
            if doc.get("_id") == query.get("_id"):
                doc.update(update.get("$set") or {})
                return SimpleNamespace(modified_count=1)
        return SimpleNamespace(modified_count=0)

    def find_one_and_update(self, query, update, sort=None, return_document=None):
        for doc in sorted(self.docs, key=lambda item: str(item.get("created_at") or "")):
            if doc.get("status") == query.get("status"):
                doc.update(update.get("$set") or {})
                for key, value in (update.get("$inc") or {}).items():
                    doc[key] = doc.get(key, 0) + value
                return dict(doc)
        return None


class FakeDB:
    def __init__(self):
        self.jobs = FakeJobsCollection()

    def __getitem__(self, name):
        assert name == worker.COLLECTION
        return self.jobs


def test_worker_index_enqueue_claim_retry_and_dead_letter():
    db = FakeDB()
    worker.ensure_indexes(db)
    assert db.jobs.indexes == [([("status", 1), ("created_at", 1)], "status_created")]

    worker.enqueue_scorecard_job(db, "session-1")
    worker.enqueue_scorecard_job(db, "session-1")
    assert len(db.jobs.docs) == 1  # idempotent by session

    job = worker.claim_next_job(db)
    assert job["status"] == "running" and job["attempts"] == 1
    assert worker.finish_job(db, job, ok=False, error="boom") == "pending"

    job = worker.claim_next_job(db)
    assert worker.finish_job(db, job, ok=False, error="boom") == "pending"

    job = worker.claim_next_job(db)
    assert worker.finish_job(db, job, ok=False, error="boom") == "dead"


def test_async_scorecard_flag(monkeypatch):
    monkeypatch.setenv("AGENT_ASYNC_SCORECARD", "true")
    assert agent_routes.async_scorecard_enabled() is True
    monkeypatch.setenv("AGENT_ASYNC_SCORECARD", "0")
    assert agent_routes.async_scorecard_enabled() is False


# --------------------------------------------------------------------------- #
# Cost model truth
# --------------------------------------------------------------------------- #

def test_cost_model_uses_current_fx_rate():
    assert cost_model.USD_TO_INR == 92.5
    assert cost_routes.USD_TO_INR == 92.5
