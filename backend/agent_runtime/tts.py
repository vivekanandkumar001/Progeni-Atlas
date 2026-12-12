"""Streaming TTS adapters that yield PCM16 16 kHz mono.

One contract for every provider::

    async for pcm in adapter.stream(text, cancel=event):
        ...

* ``EdgeTTSAdapter``   - edge-tts MP3 piped through ffmpeg (free tier).
* ``GeminiTTSAdapter`` - Gemini TTS WAV decoded/resampled in-process.
* ``OpenAITTSAdapter`` - OpenAI MP3 piped through ffmpeg.
* ``FallbackTTSAdapter`` - tries providers in order with circuit breakers.

Female-voice-only is enforced by ``validate_voice`` against an allow-list at
construction time: a misconfigured male voice fails fast instead of silently
speaking.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import shutil
import sys
import wave
from array import array
from collections import OrderedDict
from typing import AsyncIterator, Protocol
from xml.sax.saxutils import escape

import httpx

from agent_runtime.resilience import CircuitBreaker
from agent_runtime.telemetry import METRICS

TARGET_RATE = 16_000
FRAME_BYTES = 640  # 20 ms


class VoicePolicyError(Exception):
    """Configured voice is outside the approved female allow-list."""


class TTSUnavailable(Exception):
    """No TTS provider could produce audio."""


# Explicit allow-list - never infer gender from a voice name.
FEMALE_VOICES = frozenset({
    # edge-tts / Azure neural
    "en-US-AvaNeural",
    "en-US-JennyNeural",
    "en-US-AriaNeural",
    "en-US-MichelleNeural",
    "en-IN-NeerjaNeural",
    "en-GB-SoniaNeural",
    "en-AU-NatashaNeural",
    # Indic neural voices used by the 5-language rollout.
    "hi-IN-SwaraNeural",
    "te-IN-ShrutiNeural",
    "ta-IN-PallaviNeural",
    # Gemini TTS
    "Aoede",
    "Kore",
    # OpenAI
    "nova",
    "shimmer",
})


def validate_voice(voice: str, allowlist: frozenset[str] | None = None) -> str:
    allowed = allowlist or FEMALE_VOICES
    value = str(voice or "").strip()
    if value not in allowed:
        raise VoicePolicyError(
            f"voice {value!r} is not in the approved female voice allow-list"
        )
    return value


def pcm_duration_ms(pcm: bytes, sample_rate: int = TARGET_RATE) -> int:
    return int(len(pcm) / 2 / sample_rate * 1000)


def resample_pcm16(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
    """Linear-interpolation resampler for PCM16 mono."""
    if not pcm or src_rate == dst_rate:
        return pcm
    source = array("h")
    source.frombytes(pcm[: len(pcm) // 2 * 2])
    if sys.byteorder == "big":
        source.byteswap()
    count = len(source)
    if count == 0:
        return b""
    out_count = max(1, int(round(count * dst_rate / src_rate)))
    ratio = src_rate / dst_rate
    out = array("h", [0]) * out_count
    for i in range(out_count):
        position = i * ratio
        index = int(position)
        frac = position - index
        a = source[min(index, count - 1)]
        b = source[min(index + 1, count - 1)]
        out[i] = int(a + (b - a) * frac)
    if sys.byteorder == "big":
        out.byteswap()
    return out.tobytes()


def wav_to_pcm16(wav_bytes: bytes, target_rate: int = TARGET_RATE) -> bytes:
    """Decode 16-bit WAV (any channel count/rate) to mono PCM16 at target rate."""
    with wave.open(io.BytesIO(wav_bytes), "rb") as handle:
        channels = handle.getnchannels()
        width = handle.getsampwidth()
        rate = handle.getframerate()
        frames = handle.readframes(handle.getnframes())
    if width != 2:
        raise ValueError("only 16-bit WAV is supported")
    if channels > 1:
        samples = array("h")
        samples.frombytes(frames)
        if sys.byteorder == "big":
            samples.byteswap()
        mono = array(
            "h",
            [sum(samples[i:i + channels]) // channels for i in range(0, len(samples), channels)],
        )
        if sys.byteorder == "big":
            mono.byteswap()
        frames = mono.tobytes()
    return resample_pcm16(frames, rate, target_rate)


def extract_inline_audio(payload: dict) -> bytes:
    """Pull base64 audio from a Gemini generateContent response."""
    for candidate in payload.get("candidates") or []:
        for part in ((candidate or {}).get("content") or {}).get("parts") or []:
            if not isinstance(part, dict):
                continue
            inline = part.get("inlineData") or part.get("inline_data") or {}
            data = inline.get("data")
            if data:
                return base64.b64decode(data)
    raise TTSUnavailable("gemini response contained no audio")


class TTSAdapter(Protocol):
    name: str

    def stream(self, text: str, *, cancel: asyncio.Event) -> AsyncIterator[bytes]: ...


async def ffmpeg_decode_mp3(chunks: AsyncIterator[bytes], *, cancel: asyncio.Event) -> AsyncIterator[bytes]:
    """Pipe MP3 chunks through ffmpeg and yield raw PCM16 16 kHz."""
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise TTSUnavailable("ffmpeg is not installed")
    process = await asyncio.create_subprocess_exec(
        ffmpeg,
        "-hide_banner", "-loglevel", "error",
        "-f", "mp3", "-i", "pipe:0",
        "-f", "s16le", "-ac", "1", "-ar", str(TARGET_RATE),
        "pipe:1",
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
    )

    async def feed() -> None:
        try:
            async for chunk in chunks:
                if cancel.is_set():
                    break
                process.stdin.write(chunk)
                await process.stdin.drain()
        except Exception:
            pass
        finally:
            try:
                process.stdin.close()
            except Exception:
                pass

    feeder = asyncio.create_task(feed())
    try:
        while not cancel.is_set():
            data = await process.stdout.read(4096)
            if not data:
                break
            yield data
    finally:
        if cancel.is_set() and process.returncode is None:
            process.kill()
        await feeder
        await process.wait()


class EdgeTTSAdapter:
    name = "edge"

    LANGUAGE_VOICES = {
        "hinglish": "en-IN-NeerjaNeural",
        "hi": "hi-IN-SwaraNeural",
        "te": "te-IN-ShrutiNeural",
        "ta": "ta-IN-PallaviNeural",
    }

    def __init__(self, voice: str = "en-US-AvaNeural", rate: str = "-2%"):
        self._default_voice = validate_voice(voice)
        self._voice = self._default_voice
        self._rate = rate

    def set_language(self, language: str) -> None:
        """Pick the matching Indic voice; unknown languages keep the default."""
        voice = self.LANGUAGE_VOICES.get(str(language or "").strip().lower())
        self._voice = validate_voice(voice) if voice else self._default_voice

    async def _mp3(self, text: str, cancel: asyncio.Event) -> AsyncIterator[bytes]:
        import edge_tts

        communicate = edge_tts.Communicate(text, self._voice, rate=self._rate)
        async for chunk in communicate.stream():
            if cancel.is_set():
                return
            if chunk.get("type") == "audio" and chunk.get("data"):
                yield chunk["data"]

    async def stream(self, text: str, *, cancel: asyncio.Event) -> AsyncIterator[bytes]:
        async for pcm in ffmpeg_decode_mp3(self._mp3(text, cancel), cancel=cancel):
            yield pcm


class ElevenLabsTTSAdapter:
    """Premium natural voice. Requests raw PCM16 16 kHz, so no ffmpeg step.

    This is the "naturalness" tier: keep Edge as the free default and enable
    this with an approved voice id when the customer pays for it.
    """

    name = "elevenlabs"
    BASE = "https://api.elevenlabs.io/v1/text-to-speech"

    def __init__(
        self,
        api_key: str,
        voice_id: str,
        model_id: str = "eleven_multilingual_v2",
        *,
        client=None,
        output_format: str = "pcm_16000",
    ):
        if not str(api_key or "").strip():
            raise ValueError("ElevenLabs API key is required")
        if not str(voice_id or "").strip():
            raise ValueError("ElevenLabs voice id is required")
        self._api_key = str(api_key)
        self._voice_id = str(voice_id)
        self._model_id = str(model_id)
        self._client = client
        self._owns_client = client is None
        self._output_format = str(output_format)
        self._language = "en"

    def set_language(self, language: str) -> None:
        # The multilingual model detects the language from the text.
        self._language = str(language or "en")

    async def stream(self, text: str, *, cancel: asyncio.Event) -> AsyncIterator[bytes]:
        client = self._client or httpx.AsyncClient(timeout=30.0)
        try:
            response = await client.post(
                f"{self.BASE}/{self._voice_id}",
                params={"output_format": self._output_format},
                headers={"xi-api-key": self._api_key, "accept": "audio/pcm"},
                json={
                    "text": str(text)[:5000],
                    "model_id": self._model_id,
                    "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
                },
            )
            if response.status_code >= 400:
                raise TTSUnavailable(f"elevenlabs tts http {response.status_code}")
            pcm = response.content
        finally:
            if self._owns_client:
                await client.aclose()

        for offset in range(0, len(pcm), FRAME_BYTES):
            if cancel.is_set():
                return
            yield pcm[offset:offset + FRAME_BYTES]


class AzureTTSAdapter:
    """Official Azure Neural TTS REST adapter (same voices as Edge-TTS).

    Preferred when ``AZURE_SPEECH_KEY`` is configured: a supported endpoint
    with an SLA instead of the unofficial Edge websocket. Failures fall through
    to Edge/Gemini via ``FallbackTTSAdapter``.
    """

    name = "azure"
    URL_TEMPLATE = "https://{region}.tts.speech.microsoft.com/cognitiveservices/v1"
    OUTPUT_FORMAT = "audio-16khz-32kbitrate-mono-mp3"

    def __init__(self, api_key: str, region: str, voice: str = "en-US-AvaNeural", *, client=None):
        if not str(api_key or "").strip():
            raise ValueError("Azure Speech API key is required")
        if not str(region or "").strip():
            raise ValueError("Azure Speech region is required")
        self._api_key = str(api_key)
        self._region = str(region)
        self._default_voice = validate_voice(voice)
        self._voice = self._default_voice
        self._client = client
        self._owns_client = client is None

    def set_language(self, language: str) -> None:
        voice = EdgeTTSAdapter.LANGUAGE_VOICES.get(str(language or "").strip().lower())
        self._voice = validate_voice(voice) if voice else self._default_voice

    @staticmethod
    def _ssml(text: str, voice: str) -> str:
        parts = voice.split("-")
        lang = "-".join(parts[:2]) if len(parts) >= 2 else "en-US"
        return (
            f"<speak version='1.0' xml:lang='{escape(lang)}'>"
            f"<voice name='{escape(voice)}'>{escape(str(text)[:4096])}</voice>"
            "</speak>"
        )

    async def stream(self, text: str, *, cancel: asyncio.Event) -> AsyncIterator[bytes]:
        client = self._client or httpx.AsyncClient(timeout=20.0)
        try:
            response = await client.post(
                self.URL_TEMPLATE.format(region=self._region),
                headers={
                    "Ocp-Apim-Subscription-Key": self._api_key,
                    "Content-Type": "application/ssml+xml",
                    "X-Microsoft-OutputFormat": self.OUTPUT_FORMAT,
                },
                content=self._ssml(text, self._voice).encode("utf-8"),
            )
            if response.status_code >= 400:
                raise TTSUnavailable(f"azure tts http {response.status_code}")
            mp3 = response.content
        finally:
            if self._owns_client:
                await client.aclose()

        async def single() -> AsyncIterator[bytes]:
            yield mp3

        async for pcm in ffmpeg_decode_mp3(single(), cancel=cancel):
            yield pcm


class GeminiTTSAdapter:
    name = "gemini"
    URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-preview-tts:generateContent"

    def __init__(self, api_key: str, *, voice: str = "Aoede", client: httpx.AsyncClient | None = None):
        self._api_key = api_key
        self._voice = validate_voice(voice)
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=30.0)

    async def stream(self, text: str, *, cancel: asyncio.Event) -> AsyncIterator[bytes]:
        response = await self._client.post(
            f"{self.URL}?key={self._api_key}",
            json={
                "contents": [{"parts": [{"text": text[:4096]}]}],
                "generationConfig": {
                    "responseModalities": ["AUDIO"],
                    "speechConfig": {
                        "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": self._voice}}
                    },
                },
            },
        )
        response.raise_for_status()
        pcm = wav_to_pcm16(extract_inline_audio(response.json()))
        for offset in range(0, len(pcm), FRAME_BYTES):
            if cancel.is_set():
                return
            yield pcm[offset:offset + FRAME_BYTES]

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()


class OpenAITTSAdapter:
    name = "openai"

    def __init__(self, voice: str = "nova", model: str = "tts-1", api_key: str | None = None):
        self._voice = validate_voice(voice)
        self._model = model
        self._api_key = api_key

    async def stream(self, text: str, *, cancel: asyncio.Event) -> AsyncIterator[bytes]:
        from openai import OpenAI

        client = OpenAI(api_key=self._api_key) if self._api_key else OpenAI()

        def synthesize() -> bytes:
            response = client.audio.speech.create(
                model=self._model, voice=self._voice, input=text[:4096]
            )
            return response.read()

        mp3 = await asyncio.to_thread(synthesize)

        async def single() -> AsyncIterator[bytes]:
            yield mp3

        async for pcm in ffmpeg_decode_mp3(single(), cancel=cancel):
            yield pcm


class CachedTTSAdapter:
    """Bounded LRU cache of fully synthesized utterances (PCM16).

    Studio lines ("Got it", "Let's move on") repeat across every interview, so
    a cache hit removes both the provider call and its latency. Entries and
    bytes are capped; the oldest utterance is evicted first.
    """

    def __init__(
        self,
        inner: TTSAdapter,
        *,
        max_entries: int = 256,
        max_bytes: int = 200 * 1024 * 1024,
    ) -> None:
        self._inner = inner
        self.name = f"cache:{getattr(inner, 'name', 'tts')}"
        self._max_entries = max(1, int(max_entries))
        self._max_bytes = max(FRAME_BYTES, int(max_bytes))
        self._cache: OrderedDict[str, bytes] = OrderedDict()
        self._bytes = 0
        self._lock = asyncio.Lock()
        self._last_provider: str | None = None
        self.hits = 0
        self.misses = 0

    @property
    def last_provider(self) -> str | None:
        """Provider that actually synthesized the last utterance (None on a cache hit)."""
        return self._last_provider

    @staticmethod
    def _key(text: str) -> str:
        return hashlib.sha1(text.encode("utf-8")).hexdigest()

    async def _get(self, key: str) -> bytes | None:
        async with self._lock:
            item = self._cache.get(key)
            if item is None:
                self.misses += 1
                return None
            self._cache.move_to_end(key)
            self.hits += 1
            return item

    def set_language(self, language: str) -> None:
        setter = getattr(self._inner, "set_language", None)
        if callable(setter):
            setter(language)

    def prefer_free(self) -> None:
        setter = getattr(self._inner, "prefer_free", None)
        if callable(setter):
            setter()

    async def _put(self, key: str, pcm: bytes) -> None:
        if not pcm or len(pcm) > self._max_bytes:
            return
        async with self._lock:
            previous = self._cache.pop(key, None)
            if previous is not None:
                self._bytes -= len(previous)
            while self._cache and (
                len(self._cache) >= self._max_entries
                or self._bytes + len(pcm) > self._max_bytes
            ):
                _, evicted = self._cache.popitem(last=False)
                self._bytes -= len(evicted)
            self._cache[key] = pcm
            self._bytes += len(pcm)

    async def stream(self, text: str, *, cancel: asyncio.Event) -> AsyncIterator[bytes]:
        self._last_provider = None
        key = self._key(text)
        cached = await self._get(key)
        if cached is not None:
            for offset in range(0, len(cached), FRAME_BYTES):
                if cancel.is_set():
                    return
                yield cached[offset:offset + FRAME_BYTES]
            return
        chunks: list[bytes] = []
        async for pcm in self._inner.stream(text, cancel=cancel):
            chunks.append(pcm)
            yield pcm
        self._last_provider = getattr(self._inner, "last_provider", None)
        await self._put(key, b"".join(chunks))


class FallbackTTSAdapter:
    """Try providers in order; a breaker per provider skips known-bad ones."""

    name = "fallback"

    def __init__(self, adapters: list[TTSAdapter], breakers: list[CircuitBreaker] | None = None):
        if not adapters:
            raise ValueError("at least one TTS adapter is required")
        self._adapters = adapters
        self._breakers = breakers or [CircuitBreaker(f"tts:{a.name}") for a in adapters]
        self.last_provider: str | None = None
        self._free_only = False

    def prefer_free(self) -> None:
        """Budget exhausted: drop paid tiers when a free Edge tier exists."""
        if any("edge" in str(a.name).lower() for a in self._adapters):
            self._free_only = True

    def set_language(self, language: str) -> None:
        for adapter in self._adapters:
            setter = getattr(adapter, "set_language", None)
            if callable(setter):
                setter(language)

    async def stream(self, text: str, *, cancel: asyncio.Event) -> AsyncIterator[bytes]:
        errors: list[str] = []
        failures = 0
        self.last_provider = None
        for adapter, breaker in zip(self._adapters, self._breakers):
            if cancel.is_set():
                return
            if self._free_only and "edge" not in str(adapter.name).lower():
                continue
            if not breaker.allow():
                METRICS.inc("circuit_rejections", name=str(adapter.name))
                errors.append(f"{adapter.name}: circuit open")
                continue
            produced = False
            try:
                async for chunk in adapter.stream(text, cancel=cancel):
                    if not produced:
                        produced = True
                        breaker.record_success()
                        self.last_provider = str(adapter.name)
                        if failures:
                            METRICS.inc("tts_fallbacks", provider=str(adapter.name))
                    yield chunk
                if produced:
                    return
            except Exception as exc:  # provider failure -> next tier
                breaker.record_failure()
                failures += 1
                METRICS.inc("tts_provider_failures", provider=str(adapter.name))
                errors.append(f"{adapter.name}: {exc}")
                continue
        raise TTSUnavailable("; ".join(errors) or "no TTS provider available")
