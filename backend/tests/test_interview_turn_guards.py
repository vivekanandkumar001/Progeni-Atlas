"""Guards that keep a noisy / no-VAD turn from stalling or polluting scores."""
from agent_runtime.transcript_guard import is_low_quality_transcript, is_non_answer_blip
from agent_runtime.turn import TurnAction, TurnManager, TurnState


def test_transcript_guard_accepts_normal_answers():
    assert is_low_quality_transcript("short answer") is False
    assert is_low_quality_transcript(
        "I would put a token bucket per tenant in Redis and use a Lua script so the refill "
        "and the decrement stay atomic across concurrent requests."
    ) is False


def test_transcript_guard_rejects_noise_hallucination():
    noise = (
        "When we did a time to see this in the morning, she came to her, and tried it till the evening. "
        "The last week, she came to the morning and the first day, she came to the morning to see the days of the late night. "
        "She came to our morning and went to the morning and was too late. The morning, the night and night, "
        "she came in to my room and my friends were first in"
    )
    assert is_low_quality_transcript(noise) is True
    stutter = " ".join(["the morning"] * 20)
    assert is_low_quality_transcript(stutter) is True


def test_non_answer_blips_do_not_advance_the_interview():
    assert is_non_answer_blip("Okay.") is True
    assert is_non_answer_blip(" thank you ") is True
    assert is_non_answer_blip("Hmm") is True
    assert is_non_answer_blip("I led the migration of our billing service to event sourcing") is False
    assert is_non_answer_blip("") is False


def test_transcript_guard_rejects_non_speech_markers():
    assert is_low_quality_transcript("[Music]") is True
    assert is_low_quality_transcript("♪ ♪ ♪") is True
    assert is_low_quality_transcript("(phone ringing)") is True
    assert is_low_quality_transcript("[Music] [Applause]") is True
    # A real answer that also contains a marker is kept.
    assert is_low_quality_transcript(
        "I would cache the tenant config in Redis with a short ttl. [Music]"
    ) is False


def test_question_narration_is_not_reported_as_listening():
    tm = TurnManager(clock=lambda: 0)
    tm.start_turn(question_id="q1", question="q", now_ms=0)
    assert tm.state is TurnState.LISTENING
    tm.on_question_start()
    assert tm.state is TurnState.QUESTION_SPEAKING
    tm.on_question_end()
    assert tm.state is TurnState.LISTENING


def test_candidate_speech_during_question_is_captured():
    tm = TurnManager(clock=lambda: 0)
    tm.start_turn(question_id="q1", question="q", now_ms=0)
    tm.on_question_start()
    tm.on_speech_start(now_ms=100)
    assert tm.state is TurnState.CANDIDATE_SPEAKING
    tm.on_question_end()
    assert tm.state is TurnState.CANDIDATE_SPEAKING


def test_max_utterance_forces_finalize_when_vad_never_ends():
    tm = TurnManager(clock=lambda: 0)
    tm.start_turn(question_id="q1", question="q", now_ms=0)
    tm.on_speech_start(now_ms=100)
    assert tm.state is TurnState.CANDIDATE_SPEAKING

    # VAD keeps saying "speaking" and no speech_end ever arrives.
    assert tm.tick(now_ms=50_000, vad_speaking=True, max_utterance_ms=100_000) == []
    events = tm.tick(now_ms=100_101, vad_speaking=True, max_utterance_ms=100_000)
    assert [e.action for e in events] == [TurnAction.FINALIZE_STT]
    assert tm.state is TurnState.STT_FINALIZING


def test_max_utterance_does_not_cut_normal_turns():
    tm = TurnManager(clock=lambda: 0)
    tm.start_turn(question_id="q1", question="q", now_ms=0)
    tm.on_speech_start(now_ms=100)
    assert tm.tick(now_ms=5_000, vad_speaking=True, max_utterance_ms=100_000) == []


def test_silero_model_path_defaults_to_checked_out_model():
    import os

    from agent_runtime.config import _default_silero_path

    models_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "models")
    expected = os.path.join(models_dir, "silero_vad.onnx")
    resolved = _default_silero_path()
    if os.path.exists(expected):
        assert os.path.normcase(resolved) == os.path.normcase(expected)
    else:
        assert resolved == ""


def test_silero_requires_sustained_speech_and_hangover():
    import numpy as np

    from agent_runtime.vad import SileroVad, VadEventType

    probability = {"v": 0.9}

    class _Session:
        def run(self, _inputs, _feeds):
            return (
                np.array([[probability["v"]]], dtype="float32"),
                np.zeros((2, 1, 128), dtype="float32"),
            )

    vad = SileroVad(session=_Session(), threshold=0.5)
    frame = np.zeros(320, dtype="<i2").tobytes()  # 20 ms; 2 frames = one 512-sample window

    # One high-probability window is not enough (onset 150 ms).
    assert all(vad.process(frame, i * 20) is None for i in range(2))
    assert vad.in_speech is False

    opened = False
    for i in range(10):
        event = vad.process(frame, (i + 2) * 20)
        if event is not None and event.type is VadEventType.SPEECH_START:
            opened = True
    assert opened is True
    assert vad.in_speech is True

    # A short silence does not end the turn (hangover 600 ms).
    probability["v"] = 0.0
    ended = False
    for i in range(5):
        event = vad.process(frame, (i + 20) * 20)
        if event is not None and event.type is VadEventType.SPEECH_END:
            ended = True
    assert ended is False
    assert vad.in_speech is True

    # Sustained silence ends it.
    for i in range(40):
        event = vad.process(frame, (i + 40) * 20)
        if event is not None and event.type is VadEventType.SPEECH_END:
            ended = True
    assert ended is True
    assert vad.in_speech is False


def test_thinking_budget_is_capability_gated():
    """Only verified models get the optional thinkingConfig parameter."""
    from agent_runtime.llm import GeminiStreamingLLM

    llm = GeminiStreamingLLM.__new__(GeminiStreamingLLM)
    llm._thinking_rejected = False

    llm._model = "gemini-2.5-flash"  # verified: accepts thinkingBudget 0
    assert llm._thinking_budget() == 0
    llm._model = "gemini-3.5-flash-lite"  # verified: 400 INVALID_ARGUMENT
    assert llm._thinking_budget() is None
    llm._model = "gemini-2.0-flash"
    assert llm._thinking_budget() is None

    # A rejection permanently disables it for this process.
    llm._thinking_rejected = True
    llm._model = "gemini-2.5-flash"
    assert llm._thinking_budget() is None


def test_llm_retries_without_thinking_when_model_rejects_it():
    """A model that 400s on thinkingConfig must still answer (regression guard)."""
    import asyncio

    import httpx

    from agent_runtime.llm import GeminiStreamingLLM

    class _FakeResponse:
        def __init__(self, status: int):
            self.status_code = status

        async def aiter_lines(self):
            for line in []:
                yield line

        def raise_for_status(self):
            if self.status_code >= 400:
                req = httpx.Request("POST", "http://test")
                raise httpx.HTTPStatusError(
                    "bad request", request=req, response=httpx.Response(self.status_code, request=req)
                )

    class _FakeClient:
        def __init__(self):
            self.bodies = []

        def stream(self, method, url, json=None, timeout=None):
            self.bodies.append(json)
            outer = self

            class _Ctx:
                async def __aenter__(self):
                    return _FakeResponse(400 if len(outer.bodies) == 1 else 200)

                async def __aexit__(self, *args):
                    return False

            return _Ctx()

    client = _FakeClient()
    llm = GeminiStreamingLLM("key", model="gemini-2.5-flash", client=client, enable_context_cache=False)

    async def run():
        return [chunk async for chunk in llm.stream("sys", "user")]

    assert asyncio.run(run()) == []
    assert len(client.bodies) == 2
    assert "thinkingConfig" in client.bodies[0]["generationConfig"]
    assert "thinkingConfig" not in client.bodies[1]["generationConfig"]
    assert llm._thinking_rejected is True
