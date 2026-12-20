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
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import wave
from array import array
from collections import OrderedDict
from typing import AsyncIterator, Protocol
from xml.sax.saxutils import escape

import httpx

from agent_runtime.resilience import CircuitBreaker
from agent_runtime.telemetry import METRICS
from core.redaction import redact_secrets

TARGET_RATE = 16_000
FRAME_BYTES = 640  # 20 ms

# Sentinel for "no PCM yet but the stream may continue" across the ffmpeg
# reader thread boundary (queue.Empty cannot be returned from a thread call).
_IDLE = object()

try:
    import miniaudio as _miniaudio  # type: ignore
except ImportError:
    _miniaudio = None


def _strip_mp3_metadata(data: bytes) -> bytes:
    """Strip leading ID3v2 header so continuous MP3 piping stays frame-aligned."""
    if len(data) >= 10 and data[:3] == b"ID3":
        size = (
            ((data[6] & 0x7F) << 21)
            | ((data[7] & 0x7F) << 14)
            | ((data[8] & 0x7F) << 7)
            | (data[9] & 0x7F)
        )
        offset = 10 + size
        if 0 < offset < len(data):
            return data[offset:]
    return data


def _decode_mp3_miniaudio(mp3_bytes: bytes) -> bytes | None:
    """In-process C MP3 decode via miniaudio (zero OS subprocesses)."""
    if _miniaudio is None or not mp3_bytes:
        return None
    decoded = _miniaudio.decode(
        mp3_bytes,
        output_format=_miniaudio.SampleFormat.SIGNED16,
        nchannels=1,
        sample_rate=TARGET_RATE,
    )
    return bytes(decoded.samples)


class PersistentFFmpegDecoder:
    """Long-lived ffmpeg MP3->PCM16 worker reused across utterances (no per-chunk spawn)."""

    def __init__(self, ffmpeg_bin: str | None = None) -> None:
        self._ffmpeg_bin = ffmpeg_bin or shutil.which("ffmpeg")
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._out_q: queue.Queue[bytes | None] = queue.Queue()
        self._reader_thread: threading.Thread | None = None
        self._silent_trailer: bytes | None = None
        self.spawn_count = 0

    def _build_silent_trailer(self) -> bytes:
        if self._silent_trailer is not None:
            return self._silent_trailer
        if not self._ffmpeg_bin:
            return b""
        res = subprocess.run(
            [
                self._ffmpeg_bin,
                "-hide_banner",
                "-loglevel",
                "error",
                "-f",
                "s16le",
                "-ar",
                "24000",
                "-ac",
                "1",
                "-i",
                "pipe:0",
                "-f",
                "mp3",
                "-write_xing",
                "0",
                "-id3v2_version",
                "0",
                "-b:a",
                "48k",
                "pipe:1",
            ],
            input=b"\x00" * 4800,
            capture_output=True,
            timeout=5,
        )
        self._silent_trailer = res.stdout or b""
        return self._silent_trailer

    def _ensure_proc(self) -> subprocess.Popen:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        if not self._ffmpeg_bin:
            raise TTSUnavailable("ffmpeg is not installed")
        self._out_q = queue.Queue()
        self._proc = subprocess.Popen(
            [
                self._ffmpeg_bin,
                "-hide_banner",
                "-loglevel",
                "error",
                "-probesize",
                "128",
                "-analyzeduration",
                "0",
                "-fflags",
                "+nobuffer+flush_packets",
                "-f",
                "mp3",
                "-i",
                "pipe:0",
                "-flush_packets",
                "1",
                "-f",
                "s16le",
                "-ac",
                "1",
                "-ar",
                str(TARGET_RATE),
                "pipe:1",
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
        self.spawn_count += 1
        stdout_fd = self._proc.stdout.fileno()
        out_q = self._out_q

        def _reader() -> None:
            try:
                while True:
                    chunk = os.read(stdout_fd, 4096)
                    if not chunk:
                        break
                    out_q.put(chunk)
            except OSError:
                pass
            finally:
                out_q.put(None)

        self._reader_thread = threading.Thread(
            target=_reader, name="tts-ffmpeg-decoder", daemon=True
        )
        self._reader_thread.start()
        return self._proc

    def decode(self, mp3_bytes: bytes, *, idle_timeout: float = 0.08) -> bytes:
        """Decode one MP3 buffer on the persistent ffmpeg worker without respawning."""
        if not mp3_bytes:
            return b""
        clean = _strip_mp3_metadata(mp3_bytes)
        trailer = self._build_silent_trailer()
        with self._lock:
            # Drain any leftover trailing bytes before writing the next utterance.
            while not self._out_q.empty():
                try:
                    self._out_q.get_nowait()
                except queue.Empty:
                    break
            proc = self._ensure_proc()
            try:
                assert proc.stdin is not None
                proc.stdin.write(clean + trailer)
                proc.stdin.flush()
            except OSError:
                self.close()
                proc = self._ensure_proc()
                assert proc.stdin is not None
                proc.stdin.write(clean + trailer)
                proc.stdin.flush()

            buf = bytearray()
            first_deadline = time.monotonic() + 2.0
            while True:
                wait = idle_timeout if buf else max(0.05, first_deadline - time.monotonic())
                try:
                    item = self._out_q.get(timeout=wait)
                except queue.Empty:
                    break
                if item is None:
                    self._proc = None
                    break
                buf.extend(item)
            return bytes(buf)

    def available(self) -> bool:
        return bool(self._ffmpeg_bin)

    def _drain_nowait(self) -> list[bytes]:
        out: list[bytes] = []
        while True:
            try:
                item = self._out_q.get_nowait()
            except queue.Empty:
                break
            if item is None:
                self._proc = None
                break
            out.append(item)
        return out

    def _write(self, proc: subprocess.Popen, data: bytes) -> None:
        assert proc.stdin is not None
        proc.stdin.write(data)
        proc.stdin.flush()

    def _read_timeout(self, timeout: float):
        try:
            return self._out_q.get(timeout=timeout)
        except queue.Empty:
            return _IDLE

    async def decode_stream(self, chunks, *, cancel, echo_buffer: list[bytes] | None = None):
        """Feed MP3 chunks as they arrive and yield PCM as ffmpeg produces it.

        The persistent worker is reused; PCM is yielded incrementally instead of
        waiting for the whole sentence. ``echo_buffer`` (optional) collects the
        raw MP3 so the caller can fall back to a full-buffer decode if ffmpeg
        produced nothing.
        """
        if not self._ffmpeg_bin:
            return
        await asyncio.to_thread(self._lock.acquire)
        try:
            self._drain_nowait()
            proc = await asyncio.to_thread(self._ensure_proc)
            trailer = self._build_silent_trailer()
            first = True
            pending = bytearray()
            wrote = False
            async for chunk in chunks:
                if echo_buffer is not None and chunk:
                    echo_buffer.append(chunk)
                if cancel.is_set():
                    break
                if not chunk:
                    continue
                pending.extend(_strip_mp3_metadata(chunk) if first else chunk)
                first = False
                if len(pending) >= 1024:
                    try:
                        await asyncio.to_thread(self._write, proc, bytes(pending))
                    except OSError:
                        return
                    pending.clear()
                    wrote = True
                    for item in self._drain_nowait():
                        yield item
            if pending:
                try:
                    await asyncio.to_thread(self._write, proc, bytes(pending))
                except OSError:
                    return
                wrote = True
            if not wrote:
                return
            # Trailer flushes ffmpeg's internal buffer; drain the tail.
            try:
                await asyncio.to_thread(self._write, proc, trailer)
            except OSError:
                return
            first_tail = True
            while not cancel.is_set():
                item = await asyncio.to_thread(self._read_timeout, 1.0 if first_tail else 0.08)
                first_tail = False
                if item is _IDLE:
                    break
                if item is None:
                    self._proc = None
                    break
                yield item
        finally:
            self._lock.release()

    def close(self) -> None:
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except OSError:
                pass
            try:
                proc.kill()
                proc.wait(timeout=1)
            except Exception:
                pass


_PERSISTENT_DECODER = PersistentFFmpegDecoder()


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
    "en-IN-NeerjaExpressiveNeural",
    "en-US-AvaMultilingualNeural",
    "en-US-EmmaMultilingualNeural",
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


# ---------------------------------------------------------------------------
# Hinglish routing + prosody profiles (Edge voices, no paid provider)
# ---------------------------------------------------------------------------
# Latin-script Hindi words the English voice would pronounce with an English
# accent. Deliberately small and unambiguous: a wrong entry hurts more than a
# missing one ("main" is excluded because it is also an English word).
HINGLISH_LEXICON = frozenset({
    "accha", "acha", "aap", "aapka", "aapki", "arre", "arrey", "bhai", "bilkul",
    "batao", "bataiye", "chalo", "haan", "hain", "kya", "kyun", "kyu", "matlab",
    "mera", "meri", "nahi", "nahin", "namaste", "samajh", "suniye", "theek",
    "thik", "yaar", "zaroor",
})

# Latin Hinglish spelled the way the Hindi voice should pronounce it. English
# stays the primary voice; only these occasional words switch.
HINGLISH_DEVANAGARI = {
    "accha": "अच्छा", "acha": "अच्छा", "aap": "आप", "aapka": "आपका", "aapki": "आपकी",
    "arre": "अरे", "arrey": "अरे", "bhai": "भाई", "bilkul": "बिल्कुल", "batao": "बताओ",
    "bataiye": "बताइए", "chalo": "चलो", "haan": "हाँ", "hain": "हैं", "kya": "क्या",
    "kyun": "क्यों", "kyu": "क्यों", "matlab": "मतलब", "mera": "मेरा", "meri": "मेरी",
    "nahi": "नहीं", "nahin": "नहीं", "namaste": "नमस्ते", "samajh": "समझ",
    "suniye": "सुनिए", "theek": "ठीक", "thik": "ठीक", "yaar": "यार", "zaroor": "ज़रूर",
}

_HI_SCRIPT = re.compile(r"[\u0900-\u097F]+")
_HAS_CONTENT = re.compile(r"[0-9A-Za-z\u0900-\u097F]")
_HINGLISH_WORD = re.compile(
    r"\b(?:" + "|".join(sorted((re.escape(w) for w in HINGLISH_LEXICON), key=len, reverse=True)) + r")\b",
    re.IGNORECASE,
)


def _hindi_span_ranges(text: str) -> list[tuple[int, int]]:
    spans = [(m.start(), m.end()) for m in _HI_SCRIPT.finditer(text)]
    spans.extend((m.start(), m.end()) for m in _HINGLISH_WORD.finditer(text))
    return sorted(spans)


def split_code_mixed(text: str) -> list[tuple[str, str]]:
    """Split Hinglish into ``(span, language)`` segments.

    Devanagari runs and known Hinglish words are spoken by the Hindi voice;
    everything else stays on the configured English voice. Segments of the
    same language are merged so we make as few TTS calls as possible.
    """
    raw = str(text or "")
    # Spell known Hinglish words in Devanagari so the Hindi voice pronounces
    # them correctly instead of reading Latin letters with an English accent.
    raw = _HINGLISH_WORD.sub(
        lambda m: HINGLISH_DEVANAGARI.get(m.group(0).lower(), m.group(0)), raw
    )
    spans = _hindi_span_ranges(raw)
    if not spans:
        return [(raw, "en")] if raw else []
    out: list[tuple[str, str]] = []
    cursor = 0
    for start, end in spans:
        if start < cursor:
            continue
        if start > cursor:
            out.append((raw[cursor:start], "en"))
        out.append((raw[start:end], "hi"))
        cursor = end
    if cursor < len(raw):
        out.append((raw[cursor:], "en"))

    merged: list[tuple[str, str]] = []
    pending_prefix = ""
    for span, lang in out:
        if not _HAS_CONTENT.search(span):
            # Punctuation/space only: edge-tts returns no audio for it, so glue
            # it to the neighbouring speech instead of speaking it separately.
            if merged:
                prev_text, prev_lang = merged[-1]
                merged[-1] = (prev_text + span, prev_lang)
            else:
                pending_prefix += span
            continue
        if merged and merged[-1][1] == lang:
            prev_text, prev_lang = merged[-1]
            merged[-1] = (prev_text + span, prev_lang)
        else:
            merged.append((pending_prefix + span, lang))
            pending_prefix = ""
    if pending_prefix and merged:
        merged[-1] = (merged[-1][0] + pending_prefix, merged[-1][1])
    return merged


def prosody_for(text: str) -> dict[str, str]:
    """Small, honest prosody profiles: questions crisp, short acknowledgements
    warm and slightly slower, long explanations slower but neutral."""
    clean = str(text or "").strip()
    if clean.endswith("?"):
        return {"rate": "-2%", "pitch": "+0Hz"}
    if len(clean) <= 90:
        return {"rate": "-4%", "pitch": "+2Hz"}
    return {"rate": "-3%", "pitch": "+0Hz"}


def pcm_duration_ms(pcm: bytes, sample_rate: int = TARGET_RATE) -> int:
    return int(len(pcm) / 2 / sample_rate * 1000)


def resample_pcm16(pcm: bytes, src_rate: int, dst_rate: int) -> bytes:
    """Linear-interpolation resampler for PCM16 mono (NumPy-vectorized when available)."""
    if not pcm or src_rate == dst_rate:
        return pcm
    aligned_len = len(pcm) // 2 * 2
    if aligned_len == 0:
        return b""
    try:
        import numpy as np

        samples = np.frombuffer(pcm[:aligned_len], dtype="<i2").astype(np.float32)
        count = samples.size
        if count == 0:
            return b""
        out_count = max(1, int(round(count * dst_rate / src_rate)))
        x_old = np.arange(count, dtype=np.float32)
        x_new = np.arange(out_count, dtype=np.float32) * (src_rate / dst_rate)
        resampled = np.interp(x_new, x_old, samples)
        return np.clip(np.rint(resampled), -32768, 32767).astype("<i2").tobytes()
    except ImportError:
        source = array("h")
        source.frombytes(pcm[:aligned_len])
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
    """Decode MP3 chunks incrementally as they arrive.

    Streaming through the persistent ffmpeg worker means the first PCM frame is
    playable while the rest of the sentence is still being synthesized; the old
    path buffered the entire sentence before decoding anything.
    """
    decoder = _PERSISTENT_DECODER
    buffered: list[bytes] = []

    if decoder.available():
        produced = False
        stream = decoder.decode_stream(chunks, cancel=cancel, echo_buffer=buffered)
        try:
            async for pcm in stream:
                if not pcm:
                    continue
                produced = True
                for offset in range(0, len(pcm), FRAME_BYTES):
                    if cancel.is_set():
                        return
                    yield pcm[offset:offset + FRAME_BYTES]
        finally:
            await stream.aclose()
        if produced or cancel.is_set():
            return
        # ffmpeg produced nothing - fall through with the buffered MP3.
    else:
        async for chunk in chunks:
            if cancel.is_set():
                return
            if chunk:
                buffered.append(chunk)

    mp3_bytes = b"".join(buffered)
    if not mp3_bytes or cancel.is_set():
        return

    pcm = await asyncio.to_thread(_decode_mp3_miniaudio, mp3_bytes)
    if pcm is None:
        pcm = await asyncio.to_thread(decoder.decode, mp3_bytes)
    for offset in range(0, len(pcm), FRAME_BYTES):
        if cancel.is_set():
            return
        yield pcm[offset:offset + FRAME_BYTES]


class EdgeTTSAdapter:
    name = "edge"

    LANGUAGE_VOICES = {
        "hinglish": "en-IN-NeerjaExpressiveNeural",
        "hi": "hi-IN-SwaraNeural",
        "te": "te-IN-ShrutiNeural",
        "ta": "ta-IN-PallaviNeural",
    }

    def __init__(self, voice: str = "en-US-AvaNeural", rate: str | None = None):
        self._default_voice = validate_voice(voice)
        self._voice = self._default_voice
        self._language = "en"
        # None means "use the per-utterance prosody profile"; env can pin it.
        self._rate = rate or (os.environ.get("EDGE_TTS_RATE") or "").strip() or None
        self._pitch = (os.environ.get("EDGE_TTS_PITCH") or "").strip() or None

    @property
    def current_voice(self) -> str:
        return self._voice

    @property
    def current_language(self) -> str:
        return self._language

    def set_language(self, language: str) -> None:
        """Pick the matching Indic voice; unknown languages keep the default."""
        clean = str(language or "").strip().lower() or "en"
        self._language = clean
        voice = self.LANGUAGE_VOICES.get(clean)
        self._voice = validate_voice(voice) if voice else self._default_voice

    async def _mp3(
        self, text: str, cancel: asyncio.Event, *, voice: str | None = None
    ) -> AsyncIterator[bytes]:
        import edge_tts

        prosody = prosody_for(text)
        communicate = edge_tts.Communicate(
            text,
            voice or self._voice,
            rate=self._rate or prosody["rate"],
            pitch=self._pitch or prosody["pitch"],
        )
        async for chunk in communicate.stream():
            if cancel.is_set():
                return
            if chunk.get("type") == "audio" and chunk.get("data"):
                yield chunk["data"]

    async def stream(self, text: str, *, cancel: asyncio.Event) -> AsyncIterator[bytes]:
        # 80/20 English-Hinglish: English stays on the primary Indian-English
        # voice; only actual Hindi spans switch to the Hindi voice. Pure English
        # text is a single segment, so nothing changes for it.
        segments = split_code_mixed(text)
        hindi_voice = self.LANGUAGE_VOICES.get("hi")
        for segment, lang in segments:
            voice = self._voice
            if lang == "hi" and hindi_voice:
                voice = validate_voice(hindi_voice)
            async for pcm in ffmpeg_decode_mp3(
                self._mp3(segment, cancel, voice=voice), cancel=cancel
            ):
                yield pcm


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
        self._language = "en"
        self._client = client
        self._owns_client = client is None

    @property
    def current_voice(self) -> str:
        return self._voice

    @property
    def current_language(self) -> str:
        return self._language

    def set_language(self, language: str) -> None:
        clean = str(language or "").strip().lower() or "en"
        self._language = clean
        voice = EdgeTTSAdapter.LANGUAGE_VOICES.get(clean)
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

    async def aclose(self) -> None:
        if self._owns_client and self._client is not None:
            await self._client.aclose()
class GeminiTTSAdapter:
    name = "gemini"
    URL = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash-preview-tts:generateContent"

    def __init__(self, api_key: str, *, voice: str = "Aoede", client: httpx.AsyncClient | None = None):
        self._api_key = api_key
        self._voice = validate_voice(voice)
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=30.0)

    async def stream(self, text: str, *, cancel: asyncio.Event) -> AsyncIterator[bytes]:
        try:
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
        except Exception as exc:
            # httpx errors embed the request URL (which carries the API key).
            raise TTSUnavailable(f"gemini tts request failed ({type(exc).__name__})") from None
        if response.status_code >= 400:
            raise TTSUnavailable(f"gemini tts http {response.status_code}")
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
        self._client = None

    def _get_client(self):
        if self._client is None:
            from openai import OpenAI

            self._client = (
                OpenAI(api_key=self._api_key, timeout=30.0)
                if self._api_key
                else OpenAI(timeout=30.0)
            )
        return self._client

    async def stream(self, text: str, *, cancel: asyncio.Event) -> AsyncIterator[bytes]:
        client = self._get_client()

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


_TTS_CACHE_TTL_SECONDS = 7 * 24 * 3600
_TTS_REDIS_FAIL_COOLDOWN_SEC = 60.0
_tts_redis_state: dict = {"client": None, "resolved": False, "fail_until": 0.0}


def _tts_redis_client():
    """Lazy Redis client for the shared TTS cache (None when unavailable)."""
    state = _tts_redis_state
    if os.environ.get("TESTING"):
        return None
    if time.monotonic() < float(state.get("fail_until") or 0.0):
        return None
    if state.get("resolved"):
        return state.get("client")
    state["resolved"] = True
    uri = (os.environ.get("REDIS_URL") or os.environ.get("RATE_LIMIT_STORAGE_URI") or "").strip()
    if not uri.startswith(("redis://", "rediss://", "valkey://", "valkeys://")):
        return None
    try:
        import redis  # lazy: only when a Redis URL is configured

        state["client"] = redis.Redis.from_url(
            uri, socket_connect_timeout=0.5, socket_timeout=0.5, protocol=2
        )
    except Exception:
        state["client"] = None
    return state.get("client")


class SharedTTSCache:
    """PCM16 cache keyed by (voice, language, sha1(text)) with a Redis tier.

    Redis shares synthesized audio across every worker/process
    (``tts_cache:*``, 7-day TTL); the in-process LRU is the fast first tier and
    the fallback when Redis is unavailable.
    """

    KEY_PREFIX = "tts_cache"

    def __init__(self, *, max_entries: int = 256, max_bytes: int = 200 * 1024 * 1024) -> None:
        self._max_entries = max(1, int(max_entries))
        self._max_bytes = max(FRAME_BYTES, int(max_bytes))
        self._cache: OrderedDict[str, bytes] = OrderedDict()
        self._bytes = 0
        self._lock = asyncio.Lock()
        self.hits = 0
        self.misses = 0
        # Keys this worker already missed in Redis (short TTL): skips pointless
        # GETs for text that is not shared anyway.
        self._redis_negative: dict[str, float] = {}
        self._redis_tasks: set = set()
        self._redis_negative_ttl = 60.0
        self._redis_negative_max = 512

    @staticmethod
    def build_key(text: str, *, voice: str = "", language: str = "") -> str:
        text_sha1 = hashlib.sha1(str(text).encode("utf-8")).hexdigest()
        return (
            f"{SharedTTSCache.KEY_PREFIX}:{str(voice or '').strip()}:"
            f"{str(language or '').strip().lower()}:{text_sha1}"
        )

    def _remember_locked(self, key: str, pcm: bytes) -> None:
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

    async def _redis_get(self, key: str) -> bytes | None:
        client = _tts_redis_client()
        if client is None:
            return None
        try:
            raw = await asyncio.to_thread(client.get, key)
        except Exception:
            _tts_redis_state["fail_until"] = time.monotonic() + _TTS_REDIS_FAIL_COOLDOWN_SEC
            return None
        if isinstance(raw, str):
            raw = raw.encode("latin-1")
        return raw or None

    async def _redis_set(self, key: str, pcm: bytes) -> None:
        client = _tts_redis_client()
        if client is None:
            return
        try:
            await asyncio.to_thread(client.setex, key, _TTS_CACHE_TTL_SECONDS, pcm)
        except Exception:
            _tts_redis_state["fail_until"] = time.monotonic() + _TTS_REDIS_FAIL_COOLDOWN_SEC

    async def get(self, key: str) -> bytes | None:
        async with self._lock:
            item = self._cache.get(key)
            if item is not None:
                self._cache.move_to_end(key)
                self.hits += 1
                return item

        now = time.monotonic()
        missed_at = self._redis_negative.get(key)
        if missed_at is not None and now - missed_at < self._redis_negative_ttl:
            shared = None
        else:
            self._redis_negative.pop(key, None)
            shared = await self._redis_get(key)
        if shared:
            async with self._lock:
                self._remember_locked(key, shared)
                self.hits += 1
            return shared
        if shared is None and _tts_redis_client() is not None:
            if len(self._redis_negative) >= self._redis_negative_max:
                self._redis_negative.pop(next(iter(self._redis_negative)), None)
            self._redis_negative[key] = now

        async with self._lock:
            self.misses += 1
        return None

    async def put(self, key: str, pcm: bytes) -> None:
        if not pcm or len(pcm) > self._max_bytes:
            return
        async with self._lock:
            self._remember_locked(key, pcm)
        self._redis_negative.pop(key, None)
        if _tts_redis_client() is None:
            return
        # Fire-and-forget: a slow Redis must never delay the spoken reply.
        task = asyncio.create_task(self._redis_set(key, pcm))
        self._redis_tasks.add(task)
        task.add_done_callback(self._redis_tasks.discard)


class CachedTTSAdapter:
    """LRU cache wrapper around a TTSAdapter, optionally sharing a process-wide SharedTTSCache."""

    def __init__(
        self,
        inner: TTSAdapter,
        *,
        max_entries: int = 256,
        max_bytes: int = 200 * 1024 * 1024,
        cache_store: SharedTTSCache | None = None,
    ) -> None:
        self._inner = inner
        self.name = f"cache:{getattr(inner, 'name', 'tts')}"
        self._store = cache_store or SharedTTSCache(max_entries=max_entries, max_bytes=max_bytes)
        self._language = str(getattr(inner, "current_language", "") or "en").lower()
        self._last_provider: str | None = None

    @property
    def hits(self) -> int:
        return self._store.hits

    @property
    def misses(self) -> int:
        return self._store.misses

    @property
    def last_provider(self) -> str | None:
        """Provider that actually synthesized the last utterance (None on a cache hit)."""
        return self._last_provider

    def _voice_language(self) -> tuple[str, str]:
        voice = str(getattr(self._inner, "current_voice", "") or getattr(self._inner, "_voice", "") or "").strip()
        language = str(getattr(self._inner, "current_language", "") or self._language or "en").strip().lower()
        return voice, language

    def _key(self, text: str) -> str:
        voice, language = self._voice_language()
        return SharedTTSCache.build_key(text, voice=voice, language=language)

    async def _get(self, key: str) -> bytes | None:
        return await self._store.get(key)

    def set_language(self, language: str) -> None:
        self._language = str(language or "").strip().lower() or "en"
        setter = getattr(self._inner, "set_language", None)
        if callable(setter):
            setter(self._language)

    def prefer_free(self) -> None:
        setter = getattr(self._inner, "prefer_free", None)
        if callable(setter):
            setter()

    async def _put(self, key: str, pcm: bytes) -> None:
        await self._store.put(key, pcm)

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

    async def aclose(self) -> None:
        closer = getattr(self._inner, "aclose", None)
        if callable(closer):
            res = closer()
            if hasattr(res, "__await__"):
                await res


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
        self._language = "en"

    @property
    def current_voice(self) -> str:
        for adapter in self._adapters:
            if self._free_only and "edge" not in str(adapter.name).lower():
                continue
            return str(getattr(adapter, "current_voice", "") or getattr(adapter, "_voice", "") or "")
        return ""

    @property
    def current_language(self) -> str:
        return self._language

    def prefer_free(self) -> None:
        """Budget exhausted: drop paid tiers when a free Edge tier exists."""
        if any("edge" in str(a.name).lower() for a in self._adapters):
            self._free_only = True

    def set_session_tier(self, tier: str) -> None:
        """₹5 'standard' tier is margin-locked: never try paid TTS providers.

        This guarantee keeps variable cost under ₹1.00/interview: Edge TTS is
        free, so a standard-tier session can never fall back to Azure/OpenAI/
        Gemini TTS and silently spend rupees per character.
        """
        if str(tier or "").strip().lower() == "standard":
            self.prefer_free()

    def set_language(self, language: str) -> None:
        self._language = str(language or "").strip().lower() or "en"
        for adapter in self._adapters:
            setter = getattr(adapter, "set_language", None)
            if callable(setter):
                setter(self._language)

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
                # Provider exceptions can embed request URLs / credentials.
                errors.append(f"{adapter.name}: {redact_secrets(str(exc))}")
                continue
        raise TTSUnavailable("; ".join(errors) or "no TTS provider available")

    async def aclose(self) -> None:
        for adapter in self._adapters:
            closer = getattr(adapter, "aclose", None)
            if callable(closer):
                res = closer()
                if hasattr(res, "__await__"):
                    await res
