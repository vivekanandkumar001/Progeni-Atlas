"""Per-turn usage metering and INR cost estimates for the agent runtime.

Prices are the Dec-2026 public list prices (see the P1 cost analysis):
Gemini Flash $0.30/$2.50 per 1M tokens, Groq Whisper $0.00067/min,
Deepgram streaming $0.0048/min, Edge TTS free. Token counts are estimated
from characters (4 chars ≈ 1 token), so these are estimates for guardrails,
not an invoice.
"""
from __future__ import annotations

from dataclasses import dataclass

USD_TO_INR = 92.5
LLM_INPUT_USD_PER_1M = 0.30
LLM_OUTPUT_USD_PER_1M = 2.50
# Per-character list prices. ElevenLabs is ~10x the neural-voice tier, which
# is why it must never sit on the default ₹5 path.
TTS_USD_PER_CHAR = {
    "elevenlabs": 0.00015,
    "azure": 0.000016,
    "gemini": 0.000016,
    "openai": 0.000015,
}
DEFAULT_TTS_USD_PER_CHAR = 0.000016
STT_USD_PER_MIN = {"deepgram": 0.0048, "batch": 0.00067, "groq": 0.00067}
DEFAULT_STT_USD_PER_MIN = 0.00067
CHARS_PER_TOKEN = 4


@dataclass
class UsageMeter:
    llm_input_chars: int = 0
    llm_output_chars: int = 0
    # Provider-reported tokens override the char estimate when available.
    llm_input_tokens_actual: int | None = None
    llm_output_tokens_actual: int | None = None
    stt_audio_ms: int = 0
    tts_chars: int = 0
    tts_paid_chars: int = 0
    stt_provider: str = ""
    tts_provider: str = ""

    def add_llm(self, *, input_chars: int = 0, output_chars: int = 0) -> None:
        self.llm_input_chars += max(0, int(input_chars))
        self.llm_output_chars += max(0, int(output_chars))

    def set_llm_tokens(self, input_tokens: int, output_tokens: int) -> None:
        """Use provider-reported usage instead of the character estimate."""
        self.llm_input_tokens_actual = max(0, int(input_tokens))
        self.llm_output_tokens_actual = max(0, int(output_tokens))

    def _llm_tokens(self) -> tuple[float, float, bool]:
        if self.llm_input_tokens_actual is not None and self.llm_output_tokens_actual is not None:
            return (
                float(self.llm_input_tokens_actual),
                float(self.llm_output_tokens_actual),
                True,
            )
        return (
            self.llm_input_chars / CHARS_PER_TOKEN,
            self.llm_output_chars / CHARS_PER_TOKEN,
            False,
        )

    def add_stt(self, audio_ms: int, provider: str | None = None) -> None:
        self.stt_audio_ms += max(0, int(audio_ms))
        if provider:
            self.stt_provider = str(provider)

    def add_tts(self, chars: int, provider: str | None = None) -> None:
        count = max(0, int(chars))
        self.tts_chars += count
        if provider:
            self.tts_provider = str(provider)
        if provider and "edge" not in str(provider).lower():
            self.tts_paid_chars += count

    def llm_cost_inr(self) -> float:
        input_tokens, output_tokens, _ = self._llm_tokens()
        usd = (
            input_tokens / 1_000_000 * LLM_INPUT_USD_PER_1M
            + output_tokens / 1_000_000 * LLM_OUTPUT_USD_PER_1M
        )
        return usd * USD_TO_INR

    def stt_cost_inr(self) -> float:
        minutes = self.stt_audio_ms / 60_000
        rate = STT_USD_PER_MIN.get(self.stt_provider, DEFAULT_STT_USD_PER_MIN)
        return minutes * rate * USD_TO_INR

    def tts_cost_inr(self) -> float:
        rate = TTS_USD_PER_CHAR.get(
            str(self.tts_provider or "").lower(), DEFAULT_TTS_USD_PER_CHAR
        )
        return self.tts_paid_chars * rate * USD_TO_INR

    def cost_inr(self) -> float:
        return self.llm_cost_inr() + self.stt_cost_inr() + self.tts_cost_inr()

    def snapshot(self) -> dict:
        input_tokens, output_tokens, reported = self._llm_tokens()
        return {
            "llm_input_chars": self.llm_input_chars,
            "llm_output_chars": self.llm_output_chars,
            "llm_input_tokens_est": round(self.llm_input_chars / CHARS_PER_TOKEN),
            "llm_output_tokens_est": round(self.llm_output_chars / CHARS_PER_TOKEN),
            "llm_input_tokens": round(input_tokens),
            "llm_output_tokens": round(output_tokens),
            "llm_token_source": "provider" if reported else "estimated",
            "stt_audio_ms": self.stt_audio_ms,
            "tts_chars": self.tts_chars,
            "tts_paid_chars": self.tts_paid_chars,
            "stt_provider": self.stt_provider,
            "tts_provider": self.tts_provider,
            "llm_inr": round(self.llm_cost_inr(), 4),
            "stt_inr": round(self.stt_cost_inr(), 4),
            "tts_inr": round(self.tts_cost_inr(), 4),
            "cost_inr": round(self.cost_inr(), 4),
        }
