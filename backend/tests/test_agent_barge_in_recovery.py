"""B3/B5 regression: after a barge-in the next answer must still get a reply.

Policy chosen for B5: an interrupted utterance is *explicitly discarded*
(``turn_discarded`` event, transcript reset) and never scored. The candidate's
next speech is a fresh answer to the same question.
"""
import asyncio

from agent_runtime.stt import STTService
from agent_runtime.vad import EnergyVad
from agent_runtime.voice_loop import VoiceLoop

LOUD = b"\x10\x27" * 320
QUIET = b"\x00\x00" * 320


class CountingSTT:
    provider = "counting"

    def __init__(self):
        self.calls = 0

    async def send(self, pcm):
        pass

    async def finish(self):
        self.calls += 1
        return f"answer {self.calls}"

    async def cancel(self):
        pass


class FakeLLM:
    async def stream(self, system, user):
        yield (
            '{"interviewer_line": "Got it, let us dig into that.", '
            '"decision": "PASS", "relevance": 7, "depth": 6, "correctness": 7}'
        )

    async def complete(self, system, user):
        return ""


class PhaseTTS:
    """Question audio finishes immediately; reply audio blocks until cancelled."""

    name = "phase-tts"

    def __init__(self):
        self.texts = []

    async def stream(self, text, *, cancel):
        self.texts.append(text)
        yield b"\x00\x01" * 320
        if text.startswith("QUESTION"):
            return
        while not cancel.is_set():
            await asyncio.sleep(0.005)


def _stt_service(stream):
    async def primary(on_partial=None, language=None):
        return stream

    async def fallback():
        return stream

    return STTService(primary, fallback)


def test_barge_in_then_second_answer_gets_a_reply():
    async def scenario():
        events = []
        ts = [0]
        stt = CountingSTT()
        tts = PhaseTTS()
        loop = VoiceLoop(
            vad=EnergyVad(),
            stt_service=_stt_service(stt),
            llm=FakeLLM(),
            tts=tts,
            clock=lambda: ts[0],
        )
        loop.set_emit(events.append)

        await loop.start_question(
            question_id="q1", question="QUESTION: tell me about caching."
        )

        async def frames(count, pcm):
            for _ in range(count):
                ts[0] += 20
                await loop.on_audio(pcm, ts[0])
                await asyncio.sleep(0)

        await frames(6, LOUD)      # speech start (also stops question audio)
        await frames(200, QUIET)   # hangover + endpoint cap -> first reply
        for _ in range(400):
            if len(tts.texts) >= 2:
                break
            await asyncio.sleep(0.005)
        assert len(tts.texts) >= 2, "first reply never started"

        await frames(6, LOUD)      # barge-in while the reply is speaking
        await asyncio.sleep(0.02)
        await frames(200, QUIET)   # endpoint the second answer -> second reply
        for _ in range(400):
            if len(tts.texts) >= 3:
                break
            await asyncio.sleep(0.005)

        discarded = any(e.get("type") == "turn_discarded" for e in events)
        transcript = loop.turn.transcript
        cancel_poisoned = loop._cancel_tts.is_set()
        await loop.aclose()
        return tts.texts, discarded, transcript, cancel_poisoned

    texts, discarded, transcript, cancel_poisoned = asyncio.run(scenario())
    assert len(texts) >= 3, f"second reply missing after barge-in: {texts}"
    assert discarded, "interrupted utterance was not explicitly discarded"
    assert transcript == "answer 2", f"old answer leaked into the new turn: {transcript!r}"
    assert cancel_poisoned is False
