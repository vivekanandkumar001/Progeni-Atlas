"""Streaming STT adapter layer with batch fallback and a circuit breaker.

Interfaces are deliberately small:

    STTStream.send(pcm)   -> feed one 20 ms frame
    STTStream.finish()    -> wait for the final transcript
    STTStream.cancel()    -> abandon the turn

``ResilientSTTStream`` buffers frames so a streaming-provider failure can
still produce a transcript through the existing batch service
(``core.stt_service``) instead of losing the answer.
"""
from __future__ import annotations

import asyncio
from collections import deque
import inspect
import io
import json
import os
import tempfile
import time
import wave
from dataclasses import dataclass
from typing import Callable, Protocol
from urllib.parse import urlencode

from agent_runtime.resilience import CircuitBreaker
from agent_runtime.telemetry import METRICS

OnPartial = Callable[[str], None]


@dataclass(frozen=True)
class STTEvent:
    kind: str  # "partial" | "final"
    text: str
    ts_ms: int


def pcm16_to_wav(pcm: bytes, sample_rate: int = 16_000) -> bytes:
    """Wrap raw PCM16 mono into a WAV container (for batch STT upload)."""
    out = io.BytesIO()
    with wave.open(out, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        handle.writeframes(pcm)
    return out.getvalue()


def parse_deepgram_message(payload: dict, *, ts_ms: int | None = None) -> list[STTEvent]:
    """Pure parser for Deepgram live ``Results`` messages."""
    if not isinstance(payload, dict):
        return []
    if payload.get("type") not in (None, "Results"):
        return []
    alternatives = (payload.get("channel") or {}).get("alternatives") or []
    if not alternatives:
        return []
    text = str((alternatives[0] or {}).get("transcript") or "").strip()
    if not text:
        return []
    kind = "final" if payload.get("is_final") else "partial"
    return [STTEvent(
        kind=kind,
        text=text,
        ts_ms=int(ts_ms if ts_ms is not None else time.time() * 1000),
    )]


class STTStream(Protocol):
    async def send(self, pcm: bytes) -> None: ...
    async def finish(self) -> str: ...
    async def cancel(self) -> None: ...


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default) or default)
    except (TypeError, ValueError):
        return default


class BatchFallbackSTT:
    """Buffers the answer and uses the existing batch STT service.

    Batch providers emit no partials, which blinds semantic endpointing and the
    live transcript. While the candidate speaks, a throttled interim pass
    transcribes only the last few seconds, so a partial signal exists at a
    negligible cost (short window, capped count per utterance).
    """

    provider = "batch"

    def __init__(
        self,
        transcribe=None,
        *,
        language: str = "en",
        prompt: str | None = None,
        on_partial=None,
        partial_interval_ms: int | None = None,
        partial_window_ms: int | None = None,
        max_partials: int | None = None,
    ):
        # Bounded ring (3 min at 20 ms/frame): a stuck VAD must not grow memory
        # or turn the final STT upload into a multi-minute WAV.
        self._frames: deque[bytes] = deque(maxlen=9000)
        self._transcribe = transcribe
        self._language = language
        self._prompt = (prompt or "").strip() or None
        self._on_partial = on_partial
        self._partial_interval_ms = max(
            0, int(partial_interval_ms if partial_interval_ms is not None else _env_int("AGENT_BATCH_PARTIAL_MS", 2000))
        )
        self._partial_window_ms = max(
            400, int(partial_window_ms if partial_window_ms is not None else _env_int("AGENT_BATCH_PARTIAL_WINDOW_MS", 3000))
        )
        self._max_partials = max(
            0, int(max_partials if max_partials is not None else _env_int("AGENT_BATCH_MAX_PARTIALS", 6))
        )
        self._audio_ms = 0
        self._next_partial_ms = self._partial_interval_ms
        self._partial_count = 0
        self._partial_tasks: set = set()
        self._closed = False

    async def send(self, pcm: bytes) -> None:
        self._frames.append(pcm)
        self._audio_ms += max(1, len(pcm) // 32)  # 16 kHz PCM16: 32 bytes = 1 ms
        if (
            self._on_partial is None
            or self._closed
            or self._partial_interval_ms <= 0
            or self._partial_count >= self._max_partials
            or self._audio_ms < self._next_partial_ms
        ):
            return
        self._next_partial_ms += self._partial_interval_ms
        self._partial_count += 1
        window_frames = max(1, self._partial_window_ms // 20)  # 20 ms frames
        window = b"".join(list(self._frames)[-window_frames:])
        task = asyncio.create_task(self._emit_partial(window))
        self._partial_tasks.add(task)
        task.add_done_callback(self._partial_tasks.discard)

    async def _emit_partial(self, pcm: bytes) -> None:
        try:
            text = await self._transcribe_pcm(pcm)
        except Exception:
            return
        if self._closed or not text or self._on_partial is None:
            return
        try:
            self._on_partial(text)
        except Exception:
            return

    async def _transcribe_pcm(self, pcm: bytes) -> str:
        if not pcm:
            return ""
        if self._transcribe is None:
            from core.stt_service import transcribe_file

            self._transcribe = transcribe_file
        handle = tempfile.NamedTemporaryFile(suffix=".wav", delete=False)
        path = handle.name
        try:
            handle.write(pcm16_to_wav(pcm))
            handle.close()
            kwargs = {"language": self._language}
            try:
                sig = inspect.signature(self._transcribe)
                if "prompt" in sig.parameters and self._prompt:
                    kwargs["prompt"] = self._prompt
            except (TypeError, ValueError):
                pass
            text, _provider = await asyncio.to_thread(self._transcribe, path, **kwargs)
            return (text or "").strip()
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass

    async def finish(self) -> str:
        self._closed = True
        # In-flight interim passes must never overwrite the final transcript.
        for task in list(self._partial_tasks):
            task.cancel()
        if self._partial_tasks:
            await asyncio.gather(*self._partial_tasks, return_exceptions=True)
            self._partial_tasks.clear()
        pcm = b"".join(self._frames)
        self._frames.clear()
        return await self._transcribe_pcm(pcm)

    async def cancel(self) -> None:
        self._closed = True
        for task in list(self._partial_tasks):
            task.cancel()
        self._partial_tasks.clear()
        self._frames.clear()


def build_stt_hotwords(context: dict | None, *, max_chars: int = 500) -> str:
    """Build technical prompt/hotword string from resume skills and JD context."""
    ctx = context if isinstance(context, dict) else {}
    terms: list[str] = []
    seen: set[str] = set()

    def _add(raw: str) -> None:
        clean = str(raw or "").strip()
        key = clean.lower()
        if clean and key not in seen:
            seen.add(key)
            terms.append(clean)

    _add(ctx.get("job_title") or "")
    for field in ("resume_skills", "skills", "expected_concepts"):
        values = ctx.get(field)
        if isinstance(values, (list, tuple)):
            for item in values:
                _add(str(item))
    if not terms:
        return ""
    joined = ", ".join(terms)
    return joined[:max_chars].rstrip(", ")


class DeepgramSTT:
    """Deepgram live streaming adapter (English, PCM16 16 kHz).

    The network connection is not exercised by unit tests; ``parse_deepgram_message``
    is the tested part. Requires ``DEEPGRAM_API_KEY``.
    """

    provider = "deepgram"

    URL = "wss://api.deepgram.com/v1/listen"

    def __init__(
        self,
        api_key: str,
        *,
        language: str = "en-US",
        on_partial: OnPartial | None = None,
        connect=None,
        url: str | None = None,
    ):
        self._api_key = api_key
        self._language = language
        self._on_partial = on_partial
        self._connect = connect
        self._url = url or self.URL
        self._ws = None
        self._reader: asyncio.Task | None = None
        self._finals: list[str] = []
        self._final_event = asyncio.Event()

    async def start(self) -> None:
        query = urlencode({
            "encoding": "linear16",
            "sample_rate": 16000,
            "channels": 1,
            "language": self._language,
            "interim_results": "true",
            "punctuate": "true",
            "smart_format": "true",
            "endpointing": 300,
        })
        connect = self._connect
        if connect is None:
            import websockets

            connect = websockets.connect
        headers = {"Authorization": f"Token {self._api_key}"}
        try:
            self._ws = await connect(f"{self._url}?{query}", additional_headers=headers)
        except TypeError:  # websockets < 14
            self._ws = await connect(f"{self._url}?{query}", extra_headers=headers)
        self._reader = asyncio.create_task(self._read_loop())

    async def _read_loop(self) -> None:
        try:
            async for raw in self._ws:
                if isinstance(raw, bytes):
                    continue
                try:
                    payload = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                for event in parse_deepgram_message(payload):
                    if event.kind == "partial" and self._on_partial:
                        self._on_partial(event.text)
                    elif event.kind == "final":
                        self._finals.append(event.text)
                        self._final_event.set()
        except Exception:
            return

    async def send(self, pcm: bytes) -> None:
        if self._ws is None:
            raise RuntimeError("deepgram stream is not started")
        await self._ws.send(pcm)

    async def finish(self) -> str:
        if self._ws is not None:
            await self._ws.send(json.dumps({"type": "CloseStream"}))
        try:
            await asyncio.wait_for(self._final_event.wait(), timeout=2.0)
        except asyncio.TimeoutError:
            pass
        return " ".join(part for part in self._finals if part).strip()

    async def cancel(self) -> None:
        if self._reader:
            self._reader.cancel()
            self._reader = None
        if self._ws is not None:
            await self._ws.close()
            self._ws = None


class ResilientSTTStream:
    """Primary streaming STT with batch fallback and breaker accounting."""

    def __init__(
        self,
        primary: STTStream,
        fallback: STTStream,
        breaker: CircuitBreaker,
        *,
        degraded: bool = False,
    ):
        self._primary = primary
        self._fallback = fallback
        self._breaker = breaker
        self._degraded = degraded
        self._fallback_active = degraded
        # Cap fallback audio ring (~10s at 20ms/frame) instead of buffering unbounded utterances.
        self._frames: deque[bytes] = deque(maxlen=500)
        self.provider = getattr(fallback if degraded else primary, "provider", "unknown")

    async def send(self, pcm: bytes) -> None:
        self._frames.append(pcm)
        if self._fallback_active:
            await self._fallback.send(pcm)
            return
        try:
            await self._primary.send(pcm)
        except Exception:
            await self._switch_to_fallback("send_error")

    async def _switch_to_fallback(self, reason: str = "unknown") -> None:
        if self._fallback_active:
            return
        previous = getattr(self._primary, "provider", "unknown")
        self._breaker.record_failure()
        self._fallback_active = True
        ensure = getattr(self._fallback, "ensure_open", None)
        if callable(ensure):
            await ensure()
        self.provider = getattr(self._fallback, "provider", "fallback")
        METRICS.inc(
            "stt_provider_switches",
            previous=str(previous),
            current=str(self.provider),
            reason=str(reason),
        )
        for frame in self._frames:
            await self._fallback.send(frame)

    async def finish(self) -> tuple[str, str]:
        if self._fallback_active:
            return (await self._fallback.finish()).strip(), self.provider
        try:
            text = await self._primary.finish()
            self._breaker.record_success()
            return (text or "").strip(), self.provider
        except Exception:
            await self._switch_to_fallback("finish_error")
            return (await self._fallback.finish()).strip(), self.provider

    async def cancel(self) -> None:
        try:
            await self._primary.cancel()
        finally:
            if self._fallback_active:
                await self._fallback.cancel()


class LazySTTStream:
    """Opens the fallback STT only when it is actually needed.

    The fallback used to be opened (and paid for) on every utterance before the
    primary, even when the primary never failed.
    """

    def __init__(self, factory, on_partial, language, prompt=None):
        self._factory = factory
        self._on_partial = on_partial
        self._language = language
        self._prompt = prompt
        self._inner = None
        self.provider = "lazy-fallback"

    async def ensure_open(self):
        if self._inner is None:
            self._inner = await STTService._open_factory(
                self._factory, self._on_partial, self._language, self._prompt
            )
            self.provider = getattr(self._inner, "provider", "fallback")
        return self._inner

    async def send(self, pcm: bytes) -> None:
        await (await self.ensure_open()).send(pcm)

    async def finish(self) -> str:
        return await (await self.ensure_open()).finish()

    async def cancel(self) -> None:
        if self._inner is not None:
            await self._inner.cancel()


class STTService:
    """Opens a resilient stream; the breaker decides primary vs fallback."""

    def __init__(self, primary_factory, fallback_factory, *, breaker: CircuitBreaker | None = None):
        self._primary_factory = primary_factory
        self._fallback_factory = fallback_factory
        self._breaker = breaker or CircuitBreaker("stt")

    @staticmethod
    async def _open_factory(factory, on_partial, language, prompt=None):
        """Pass language/on_partial/prompt only when the factory declares them.

        Factories are small closures (tests use ``async def primary(on_partial)``),
        so introspecting the signature keeps old callables working unchanged.
        """
        try:
            params = inspect.signature(factory).parameters
        except (TypeError, ValueError):
            params = {}
        kwargs = {}
        if "on_partial" in params:
            kwargs["on_partial"] = on_partial
        if "language" in params:
            kwargs["language"] = language
        if "prompt" in params:
            kwargs["prompt"] = prompt
        return await factory(**kwargs)

    async def open(
        self,
        on_partial: OnPartial | None = None,
        language: str | None = None,
        *,
        prompt: str | None = None,
    ) -> ResilientSTTStream:
        if not self._breaker.allow():
            fallback = await self._open_factory(self._fallback_factory, on_partial, language, prompt)
            return ResilientSTTStream(fallback, fallback, self._breaker, degraded=True)
        try:
            primary = await self._open_factory(self._primary_factory, on_partial, language, prompt)
        except Exception:
            self._breaker.record_failure()
            fallback = await self._open_factory(self._fallback_factory, on_partial, language, prompt)
            return ResilientSTTStream(fallback, fallback, self._breaker, degraded=True)
        return ResilientSTTStream(
            primary,
            LazySTTStream(self._fallback_factory, on_partial, language, prompt),
            self._breaker,
        )
