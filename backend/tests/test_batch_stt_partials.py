"""Batch STT emits throttled interim partials so endpointing has a signal."""
import asyncio

from agent_runtime.stt import BatchFallbackSTT


def test_batch_stt_emits_capped_partials_and_keeps_final():
    partials = []
    calls = {"n": 0}

    def fake_transcribe(path, **kwargs):
        calls["n"] += 1
        return f"partial {calls['n']}", "groq"

    stream = BatchFallbackSTT(
        transcribe=fake_transcribe,
        on_partial=partials.append,
        partial_interval_ms=1000,
        partial_window_ms=2000,
        max_partials=2,
    )

    async def run():
        frame = b"\x00" * 640  # 20 ms
        for _ in range(200):  # 4 s of audio
            await stream.send(frame)
        await asyncio.sleep(0.05)  # let interim tasks complete
        return await stream.finish()

    final = asyncio.run(run())
    assert final == "partial 3"  # the final pass covers the full buffer
    assert partials == ["partial 1", "partial 2"]  # capped, in order
    assert calls["n"] == 3


def test_batch_stt_without_callback_does_no_interim_calls():
    calls = {"n": 0}

    def fake_transcribe(path, **kwargs):
        calls["n"] += 1
        return "x", "groq"

    stream = BatchFallbackSTT(transcribe=fake_transcribe)

    async def run():
        for _ in range(200):
            await stream.send(b"\x00" * 640)
        return await stream.finish()

    asyncio.run(run())
    assert calls["n"] == 1  # only the final transcription
