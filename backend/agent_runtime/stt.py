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


class BatchFallbackSTT:
    """Buffers the answer and uses the existing batch STT service."""

    provider = "batch"

    def __init__(self, transcribe=None, *, language: str = "en"):
        self._frames: list[bytes] = []
        self._transcribe = transcribe
        self._language = language

    async def send(self, pcm: bytes) -> None:
        self._frames.append(pcm)

    async def finish(self) -> str:
        pcm = b"".join(self._frames)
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
            text, _provider = await asyncio.to_thread(
                self._transcribe, path, language=self._language
            )
            return (text or "").strip()
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass

    async def cancel(self) -> None:
        self._frames.clear()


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
        self._frames: list[bytes] = []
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


class STTService:
    """Opens a resilient stream; the breaker decides primary vs fallback."""

    def __init__(self, primary_factory, fallback_factory, *, breaker: CircuitBreaker | None = None):
        self._primary_factory = primary_factory
        self._fallback_factory = fallback_factory
        self._breaker = breaker or CircuitBreaker("stt")

    @staticmethod
    async def _open_factory(factory, on_partial, language):
        """Pass language/on_partial only when the factory declares them.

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
        return await factory(**kwargs)

    async def open(self, on_partial: OnPartial | None = None, language: str | None = None) -> ResilientSTTStream:
        fallback = await self._open_factory(self._fallback_factory, None, language)
        if not self._breaker.allow():
            return ResilientSTTStream(fallback, fallback, self._breaker, degraded=True)
        try:
            primary = await self._open_factory(self._primary_factory, on_partial, language)
        except Exception:
            self._breaker.record_failure()
            return ResilientSTTStream(fallback, fallback, self._breaker, degraded=True)
        return ResilientSTTStream(primary, fallback, self._breaker)
