"""Explicit turn state machine for the voice loop.

The manager is synchronous and side-effect free: it consumes lifecycle events
and returns ``TurnEvent`` actions that the async orchestrator executes. That
keeps every transition unit-testable without audio, providers or a clock.

States::

    LISTENING -> CANDIDATE_SPEAKING -> ENDPOINT_PENDING -> STT_FINALIZING
              -> THINKING -> SPEAKING -> LISTENING
                        (barge-in) -> INTERRUPTED -> CANDIDATE_SPEAKING
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum

from agent_runtime.endpointing import EndpointDecision, EndpointPolicy
from agent_runtime.metrics import TurnMetrics


class TurnState(str, Enum):
    IDLE = "IDLE"
    LISTENING = "LISTENING"
    CANDIDATE_SPEAKING = "CANDIDATE_SPEAKING"
    ENDPOINT_PENDING = "ENDPOINT_PENDING"
    STT_FINALIZING = "STT_FINALIZING"
    THINKING = "THINKING"
    SPEAKING = "SPEAKING"
    # Reading the question aloud. Distinct from SPEAKING so existing barge-in
    # handling stays scoped to reply audio, while the client still sees that the
    # interviewer is talking rather than listening.
    QUESTION_SPEAKING = "QUESTION_SPEAKING"
    INTERRUPTED = "INTERRUPTED"


class TurnAction(str, Enum):
    START_STT = "start_stt"
    FINALIZE_STT = "finalize_stt"
    REQUEST_LLM = "request_llm"
    CANCEL_LLM = "cancel_llm"
    CANCEL_TTS = "cancel_tts"
    FLUSH_PLAYBACK = "flush_playback"
    TRIM_CONTEXT = "trim_context"
    TURN_COMPLETE = "turn_complete"
    FALLBACK_LINE = "fallback_line"
    SILENCE_REPROMPT = "silence_reprompt"
    SILENCE_WRAPUP = "silence_wrapup"


@dataclass(frozen=True)
class TurnEvent:
    action: TurnAction
    turn_id: int
    detail: dict = field(default_factory=dict)


def _now_ms() -> int:
    return int(time.time() * 1000)


class TurnManager:
    def __init__(self, *, endpoint_policy: EndpointPolicy | None = None, clock=_now_ms):
        self._clock = clock
        self._policy = endpoint_policy or EndpointPolicy()
        self.state = TurnState.IDLE
        self.turn_id = 0
        self.question_id: str | None = None
        self.question: str | None = None
        self._speech_end_ms: int | None = None
        self._speech_start_ms: int | None = None
        self._finals: list[str] = []
        self._partial = ""
        self._stt_started = False
        self._metrics: TurnMetrics | None = None
        self._last_activity_ms: int | None = None
        self._silence_level = 0

    # ------------------------------------------------------------------ #
    # Introspection
    # ------------------------------------------------------------------ #
    @property
    def metrics(self) -> TurnMetrics | None:
        return self._metrics

    @property
    def transcript(self) -> str:
        return " ".join(part for part in [" ".join(self._finals), self._partial] if part).strip()

    def snapshot(self) -> dict:
        return {
            "state": self.state.value,
            "turn_id": self.turn_id,
            "question_id": self.question_id,
            "transcript": self.transcript,
            "metrics": self._metrics.summary() if self._metrics else None,
        }

    # ------------------------------------------------------------------ #
    # Turn lifecycle
    # ------------------------------------------------------------------ #
    def start_turn(self, *, question_id: str, question: str, now_ms: int | None = None) -> list[TurnEvent]:
        now = int(now_ms if now_ms is not None else self._clock())
        self.turn_id += 1
        self.question_id = question_id
        self.question = question
        self.state = TurnState.LISTENING
        self._speech_end_ms = None
        self._speech_start_ms = None
        self._finals = []
        self._partial = ""
        self._stt_started = False
        self._metrics = TurnMetrics(turn_id=self.turn_id, started_ms=now)
        self._metrics.mark("turn_start", now)
        self._metrics.mark("question_ready", now)
        self._last_activity_ms = now
        self._silence_level = 0
        return []

    def on_question_start(self) -> list[TurnEvent]:
        """Question narration began: the interviewer is talking, not listening."""
        if self.state is TurnState.LISTENING:
            self.state = TurnState.QUESTION_SPEAKING
        return []

    def on_question_end(self) -> list[TurnEvent]:
        """Question narration finished (or was cancelled): back to listening."""
        if self.state is TurnState.QUESTION_SPEAKING:
            self.state = TurnState.LISTENING
        return []

    def on_speech_start(self, now_ms: int | None = None) -> list[TurnEvent]:
        now = int(now_ms if now_ms is not None else self._clock())
        events: list[TurnEvent] = []
        if self.state is TurnState.SPEAKING:
            events.extend(self.on_barge_in(now))
        # QUESTION_SPEAKING bhi include: warna question ke dauraan shuru hua
        # answer state change na hone se STT tak pahunchta hi nahi.
        if self.state in (TurnState.LISTENING, TurnState.INTERRUPTED, TurnState.QUESTION_SPEAKING):
            self.state = TurnState.CANDIDATE_SPEAKING
            self._speech_start_ms = now
            self._last_activity_ms = now
            self._silence_level = 0
            if self._metrics:
                self._metrics.mark("speech_start", now)
            if not self._stt_started:
                self._stt_started = True
                events.append(self._event(TurnAction.START_STT))
        return events

    def on_speech_end(self, now_ms: int | None = None) -> list[TurnEvent]:
        now = int(now_ms if now_ms is not None else self._clock())
        if self.state is not TurnState.CANDIDATE_SPEAKING:
            return []
        self.state = TurnState.ENDPOINT_PENDING
        self._speech_end_ms = now
        self._last_activity_ms = now
        if self._metrics:
            self._metrics.mark("speech_end", now)
        return []

    def tick(
        self,
        now_ms: int | None = None,
        *,
        vad_speaking: bool = False,
        max_wait_ms: int | None = None,
        max_utterance_ms: int | None = None,
    ) -> list[TurnEvent]:
        """Drive the endpoint decision while waiting after a speech pause."""
        now = int(now_ms if now_ms is not None else self._clock())
        if self.state is TurnState.CANDIDATE_SPEAKING:
            # Noisy rooms can keep VAD "speaking" forever: cap one utterance so
            # the turn always advances (and the STT upload stays bounded).
            if (
                max_utterance_ms
                and self._speech_start_ms is not None
                and now - self._speech_start_ms >= int(max_utterance_ms)
            ):
                self.state = TurnState.STT_FINALIZING
                return [self._event(TurnAction.FINALIZE_STT, {"forced": "max_utterance_ms"})]
            return []
        if self.state is not TurnState.ENDPOINT_PENDING:
            return []
        decision = self._policy.decide(
            now_ms=now,
            speech_end_ms=self._speech_end_ms,
            transcript=self.transcript,
            vad_speaking=vad_speaking,
            max_wait_ms=max_wait_ms,
        )
        if decision is EndpointDecision.RESUME:
            self.state = TurnState.CANDIDATE_SPEAKING
            return []
        if decision is EndpointDecision.FINALIZE:
            self.state = TurnState.STT_FINALIZING
            return [self._event(TurnAction.FINALIZE_STT)]
        return []

    def on_stt_partial(self, text: str) -> None:
        self._partial = str(text or "").strip()

    def on_stt_final(self, text: str, now_ms: int | None = None) -> list[TurnEvent]:
        now = int(now_ms if now_ms is not None else self._clock())
        if self.state not in (TurnState.STT_FINALIZING, TurnState.ENDPOINT_PENDING):
            return []
        final = str(text or "").strip()
        if final:
            self._finals.append(final)
        self._partial = ""
        if self._metrics:
            self._metrics.mark("stt_final", now)
        if not self.transcript:
            self.state = TurnState.LISTENING
            return [self._event(TurnAction.FALLBACK_LINE)]
        self.state = TurnState.THINKING
        if self._metrics:
            self._metrics.mark("llm_request", now)
        return [self._event(TurnAction.REQUEST_LLM)]

    def on_llm_first_token(self, now_ms: int | None = None) -> list[TurnEvent]:
        now = int(now_ms if now_ms is not None else self._clock())
        if self._metrics and self.state is TurnState.THINKING:
            self._metrics.mark("llm_first_token", now)
        return []

    def on_tts_request(self, now_ms: int | None = None) -> list[TurnEvent]:
        now = int(now_ms if now_ms is not None else self._clock())
        if self._metrics:
            self._metrics.mark("tts_request", now)
        return []

    def on_tts_chunk(self, now_ms: int | None = None) -> list[TurnEvent]:
        now = int(now_ms if now_ms is not None else self._clock())
        if self.state is TurnState.THINKING:
            self.state = TurnState.SPEAKING
            if self._metrics:
                self._metrics.mark("tts_first_byte", now)
        return []

    def on_question_tts_request(self, now_ms: int | None = None) -> list[TurnEvent]:
        """Mark the start of the question being spoken (before any answer)."""
        now = int(now_ms if now_ms is not None else self._clock())
        if self._metrics:
            self._metrics.mark("question_tts_request", now)
        return []

    def on_question_tts_chunk(self, now_ms: int | None = None) -> list[TurnEvent]:
        """First PCM chunk of the question -> first-audio latency for B1."""
        now = int(now_ms if now_ms is not None else self._clock())
        if self._metrics:
            self._metrics.mark("question_first_audio", now)
        return []

    def on_playback_ack(self, ack_seq: int, last_sent_seq: int, now_ms: int | None = None) -> list[TurnEvent]:
        """Record client-confirmed playback without changing the turn state.

        ``playback_start`` is the first ack (the candidate is actually hearing
        audio); ``playback_end`` is the ack that covers every frame sent so far.
        Marks are first-write-wins, so later acks are harmless.
        """
        now = int(now_ms if now_ms is not None else self._clock())
        if self._metrics:
            self._metrics.mark("playback_start", now)
            if int(ack_seq) >= int(last_sent_seq):
                self._metrics.mark("playback_end", now)
        return []

    def on_playback_done(self, now_ms: int | None = None) -> list[TurnEvent]:
        now = int(now_ms if now_ms is not None else self._clock())
        if self.state is not TurnState.SPEAKING:
            return []
        self.state = TurnState.LISTENING
        self._last_activity_ms = now
        self._silence_level = 0
        if self._metrics:
            self._metrics.mark("turn_complete", now)
        return [self._event(TurnAction.TURN_COMPLETE, {"metrics": self._metrics.summary() if self._metrics else {}})]

    def on_barge_in(self, now_ms: int | None = None) -> list[TurnEvent]:
        now = int(now_ms if now_ms is not None else self._clock())
        if self.state is not TurnState.SPEAKING:
            return []
        self.state = TurnState.INTERRUPTED
        # The interrupted utterance needs its own STT stream and its text is
        # discarded: the next speech is a fresh answer to the same question.
        self._stt_started = False
        self._finals = []
        self._partial = ""
        if self._metrics:
            self._metrics.count("barge_ins")
            self._metrics.count("discarded_utterances")
            self._metrics.mark("barge_in", now)
        return [
            self._event(TurnAction.CANCEL_TTS),
            self._event(TurnAction.FLUSH_PLAYBACK),
            self._event(TurnAction.TRIM_CONTEXT),
        ]

    def on_silence(
        self,
        now_ms: int | None = None,
        *,
        reprompt_after_ms: int = 8000,
        wrapup_after_ms: int = 8000,
    ) -> list[TurnEvent]:
        """Nudge a silent candidate; the second nudge asks to wrap up."""
        if self.state is not TurnState.LISTENING or self._last_activity_ms is None:
            return []
        now = int(now_ms if now_ms is not None else self._clock())
        elapsed = now - self._last_activity_ms
        if self._silence_level == 0 and elapsed >= reprompt_after_ms:
            self._silence_level = 1
            self._last_activity_ms = now
            if self._metrics:
                self._metrics.count("silence_reprompts")
            return [self._event(TurnAction.SILENCE_REPROMPT, {"level": 1})]
        if self._silence_level == 1 and elapsed >= wrapup_after_ms:
            self._silence_level = 2
            self._last_activity_ms = now
            if self._metrics:
                self._metrics.count("silence_wrapups")
            return [self._event(TurnAction.SILENCE_WRAPUP, {"level": 2})]
        return []

    def on_error(self, reason: str = "", now_ms: int | None = None) -> list[TurnEvent]:
        now = int(now_ms if now_ms is not None else self._clock())
        if self._metrics:
            self._metrics.count("errors")
            self._metrics.mark("error", now)
        self.state = TurnState.LISTENING
        return [
            self._event(TurnAction.CANCEL_LLM, {"reason": reason}),
            self._event(TurnAction.CANCEL_TTS),
            self._event(TurnAction.FLUSH_PLAYBACK),
            self._event(TurnAction.FALLBACK_LINE),
        ]

    def force_complete(self, now_ms: int | None = None, *, reason: str = "forced") -> list[TurnEvent]:
        """End the turn after a failed/empty reply so the client always advances.

        Idempotent: a turn that already emitted TURN_COMPLETE returns nothing.
        Used by the fallback line and by a reply that produced no TTS audio.
        """
        now = int(now_ms if now_ms is not None else self._clock())
        if self._metrics and "turn_complete" in self._metrics.marks:
            return []
        if self._metrics:
            self._metrics.count("forced_completions")
        self.state = TurnState.LISTENING
        self._last_activity_ms = now
        if self._metrics:
            self._metrics.mark("turn_complete", now)
        return [self._event(
            TurnAction.TURN_COMPLETE,
            {"metrics": self._metrics.summary() if self._metrics else {}, "forced_reason": reason},
        )]

    def _event(self, action: TurnAction, detail: dict | None = None) -> TurnEvent:
        return TurnEvent(action=action, turn_id=self.turn_id, detail=detail or {})
