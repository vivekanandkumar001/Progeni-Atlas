"""Async voice-loop orchestrator.

Wires the tested pieces together for one interview session:

    VAD -> TurnManager (endpointing) -> STT -> LLM stream
        -> partial-JSON extraction -> sentence chunker -> TTS -> emitted PCM

Adapters are injected, so the loop runs end to end with fakes in tests and
with real providers in production. Emission is a plain callback: the owning
``InterviewAgent`` turns ``audio_out`` events into binary frames and forwards
control events to the client.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import time
from collections import deque
from typing import Any, Callable

from agent_runtime.chunker import SentenceChunker
from agent_runtime.endpointing import EndpointPolicy
from agent_runtime.llm import LLMAdapter
from agent_runtime.partial_json import extract_string_field
from agent_runtime.stt import STTService, ResilientSTTStream, build_stt_hotwords
from agent_runtime.transcript_guard import is_low_quality_transcript, is_non_answer_blip
from agent_runtime.tools import ToolDispatcher, decide_tool_calls
from agent_runtime.tts import TTSAdapter
from agent_runtime.turn import TurnAction, TurnEvent, TurnManager, TurnState
from agent_runtime.usage import UsageMeter
from agent_runtime.vad import VadEventType
from core.redaction import redact_secrets

Emit = Callable[[dict], None]

logger = logging.getLogger("progeni_atlas.agent_voice_loop")


def _now_ms() -> int:
    return int(time.time() * 1000)


FALLBACK_LINE = "Sorry, I didn't catch that. Could you say a bit more?"
SILENCE_PROMPT_LINE = "Are you there? Take your time - I'm listening."


class VoiceLoop:
    def __init__(
        self,
        *,
        vad,
        stt_service: STTService,
        llm: LLMAdapter,
        tts: TTSAdapter,
        turn_manager: TurnManager | None = None,
        tools: ToolDispatcher | None = None,
        clock: Callable[[], int] = _now_ms,
        question_deadline_ms: int = 120_000,
        session_budget_inr: float = 5.0,
        question_resolver: Callable[[str], Any] | None = None,
        http_client: Any = None,
    ) -> None:
        self._vad = vad
        self._stt_service = stt_service
        self._llm = llm
        self._tts = tts
        self._turn = turn_manager or TurnManager(
            endpoint_policy=EndpointPolicy(
                min_wait_ms=max(0, int(os.environ.get("AGENT_ENDPOINT_MIN_WAIT_MS", "300"))),
                # Semantic rules finalize complete thoughts at ~min_wait; the cap
                # only bounds odd/incomplete endings. 1.8s (was 2.5s) trims the
                # worst-case turn latency without changing normal turns.
                max_wait_ms=max(500, int(os.environ.get("AGENT_ENDPOINT_MAX_WAIT_MS", "1800"))),
            )
        )
        self._tools = tools
        self._http_client = http_client
        self._clock = clock
        self._question_deadline_ms = int(question_deadline_ms)
        # When set, the server (not the browser) is the source of the active
        # question and its grading context.
        self._question_resolver = question_resolver
        self._emit_fn: Emit = lambda event: None
        self._capability_reporter: Callable[[str, str, str], None] | None = None
        self._stt: ResilientSTTStream | None = None
        self._stt_open_lock = asyncio.Lock()
        self._stt_preopen_task: asyncio.Task | None = None
        self._resolved_questions: dict[str, dict] = {}
        # Sustained-speech frames needed before noise can steal question audio.
        self._question_barge_frames = 0
        self._reply_task: asyncio.Task | None = None
        self._cancel_tts = asyncio.Event()
        self._context: dict[str, Any] = {}
        self._question_deadline_at: int | None = None
        self._deadline_reported = False
        self._utterance_id = 0
        self._spoken_line = ""
        self._generated_line = ""
        # Cross-turn memory: survives start_question() so turn 5 knows what
        # turn 2 said. Seeded from the Flask contract after a reconnect.
        self._recent_turns: list[dict] = []
        self._asked_questions: list[str] = []
        self._language = "en"
        self._second_pass_used = 0
        self._usage = UsageMeter()
        self._stt_provider = ""
        # Provider-token accounting for the current turn.
        self._llm_calls = 0
        self._provider_llm_calls = 0
        self._provider_input_tokens = 0
        self._provider_output_tokens = 0
        self._routing_model = ""
        self._routing_arm = ""
        self._routing_escalated = False
        self._routing_reason = ""
        # Cost guardrail: once the session budget is spent, stop escalating and
        # stop the verification pass. The interview itself keeps going.
        self._budget_inr = max(0.0, float(session_budget_inr))
        self._session_cost_inr = 0.0
        self._budget_exhausted = False
        # 300 ms of pre-interruption audio so barge-in does not lose the first words.
        self._preroll: deque[bytes] = deque(maxlen=15)
        self._attached_code: str = ""
        self._attached_whiteboard: str = ""
        # Question speech has its own cancel token so interrupting the question
        # can never poison the next reply's cancel event.
        self._question_task: asyncio.Task | None = None
        self._question_cancel = asyncio.Event()

    # ------------------------------------------------------------------ #
    # Wiring
    # ------------------------------------------------------------------ #
    def set_emit(self, emit: Emit) -> None:
        self._emit_fn = emit

    def set_capability_reporter(
        self, reporter: Callable[[str, str, str], None] | None
    ) -> None:
        """Receive (capability, status, reason) health reports for the gate."""
        self._capability_reporter = reporter

    def _report_capability(self, capability: str, status: str, reason: str = "") -> None:
        if self._capability_reporter is None:
            return
        try:
            self._capability_reporter(capability, status, reason)
        except Exception:
            logger.debug("capability reporter failed", exc_info=True)

    def _emit(self, event: dict) -> None:
        self._emit_fn(event)

    @property
    def turn(self) -> TurnManager:
        return self._turn

    # ------------------------------------------------------------------ #
    # Question lifecycle
    # ------------------------------------------------------------------ #
    async def start_question(
        self,
        *,
        question_id: str,
        question: str,
        context: dict | None = None,
        now_ms: int | None = None,
    ) -> None:
        now = int(now_ms if now_ms is not None else self._clock())
        if self._question_resolver is not None:
            # Server-authoritative: the browser-supplied question/context is
            # ignored for assessment. A question_id the server does not
            # consider active is rejected instead of graded.
            cached = self._resolved_questions.get(str(question_id))
            if cached is not None:
                resolved = cached
            else:
                try:
                    resolved = self._question_resolver(question_id)
                    if inspect.isawaitable(resolved):
                        resolved = await resolved
                except Exception:
                    resolved = None
                if (
                    isinstance(resolved, dict)
                    and str(resolved.get("question_id") or "") == str(question_id)
                    and str(resolved.get("question") or "").strip()
                ):
                    # Cache per question_id: reconnects and retries never pay
                    # the resolver round-trip again.
                    self._resolved_questions[str(question_id)] = resolved
                    while len(self._resolved_questions) > 20:
                        self._resolved_questions.pop(next(iter(self._resolved_questions)))
            if (
                not isinstance(resolved, dict)
                or str(resolved.get("question_id") or "") != str(question_id)
                or not str(resolved.get("question") or "").strip()
            ):
                logger.warning("question context rejected for question_id=%s", question_id)
                self._emit({
                    "type": "error",
                    "code": "QUESTION_STALE",
                    "message": "The active question could not be verified. Reload the interview and retry.",
                    "retryable": True,
                    "user_message": "This question is no longer active. Please reload the interview.",
                })
                return
            question = str(resolved.get("question") or "")
            context = dict(resolved.get("context") or {})
        self._cancel_tts = asyncio.Event()
        self._context = dict(context or {})
        self._language = str(self._context.get("language") or "en").strip().lower() or "en"
        # The contract is authoritative when it sends memory (reconnect / fresh
        # page load); otherwise the loop keeps its own rolling window.
        seeded_turns = self._context.get("recent_turns")
        if isinstance(seeded_turns, list):
            self._recent_turns = [
                turn for turn in seeded_turns if isinstance(turn, dict)
            ][-3:]
        seeded_questions = self._context.get("asked_questions")
        if isinstance(seeded_questions, list):
            self._asked_questions = [str(q) for q in seeded_questions if q][-6:]
        setter = getattr(self._tts, "set_language", None)
        if callable(setter):
            setter(self._language)
        self._spoken_line = ""
        self._generated_line = ""
        self._question_barge_frames = 0
        self._llm_calls = 0
        self._provider_llm_calls = 0
        self._provider_input_tokens = 0
        self._provider_output_tokens = 0
        self._preroll.clear()
        self._deadline_reported = False
        self._question_deadline_at = now + self._question_deadline_ms
        self._vad.reset()
        # Pre-open STT while the question is narrated: the provider handshake
        # then leaves the speech-start critical path.
        if self._stt is None and (self._stt_preopen_task is None or self._stt_preopen_task.done()):
            self._stt_preopen_task = asyncio.create_task(self._preopen_stt())
        await self._handle(self._turn.start_turn(question_id=question_id, question=question, now_ms=now))
        if self._tts is not None:
            # Speak the SERVER-resolved question text (never the client copy)
            # without blocking the audio receive loop.
            self._question_cancel = asyncio.Event()
            self._question_task = asyncio.create_task(
                self._speak_question_safe(question, self._turn.turn_id)
            )
            # The greeting/question is the interviewer talking. Without this the
            # client shows "Listening" from the very first second.
            self._turn.on_question_start()
        self._emit({
            "type": "state",
            "state": self._turn.state.value,
            "turn_id": self._turn.turn_id,
            "question_id": question_id,
        })

    async def on_audio(self, pcm: bytes, ts_ms: int) -> None:
        self._preroll.append(pcm)
        was_speaking = self._turn.state is TurnState.SPEAKING
        vad_event = self._vad.process(pcm, ts_ms)
        if vad_event is not None:
            # Frame ts_ms comes from the browser clock; turn timing must use
            # the same server clock as started_ms or the metrics mix epochs.
            server_now = self._clock()
            if vad_event.type is VadEventType.SPEECH_START:
                # Barge-in is confirmed after sustained speech (see below): a
                # single noise blip must not steal the interviewer's question.
                await self._handle(self._turn.on_speech_start(server_now))
                if was_speaking and self._stt is not None:
                    # Barge-in lookback: replay the audio leading up to the
                    # interruption so the first words are not lost.
                    for frame in list(self._preroll):
                        try:
                            await self._stt.send(frame)
                        except Exception:
                            break
                    self._preroll.clear()
            else:
                await self._handle(self._turn.on_speech_end(server_now))
                self._preroll.clear()

        # Noise guard: cancel question narration only after sustained speech
        # (~400 ms), so ambient noise cannot steal the intro/question audio.
        if (
            self._question_task is not None
            and not self._question_task.done()
            and getattr(self._vad, "in_speech", False)
        ):
            self._question_barge_frames += 1
            if self._question_barge_frames >= max(1, int(os.environ.get("AGENT_BARGE_CONFIRM_FRAMES", "20"))):
                self._cancel_question_speech()
                self._question_barge_frames = 0
        else:
            self._question_barge_frames = 0

        if self._stt is not None and self._turn.state in (
            TurnState.CANDIDATE_SPEAKING,
            TurnState.ENDPOINT_PENDING,
        ):
            # Strict VAD silence gating: never stream silence frames to STT.
            if getattr(self._vad, "in_speech", False):
                try:
                    await self._stt.send(pcm)
                    # 16 kHz mono PCM16: 32 bytes per millisecond.
                    self._usage.add_stt(len(pcm) // 32)
                except Exception:
                    pass

        if self._turn.state in (TurnState.ENDPOINT_PENDING, TurnState.CANDIDATE_SPEAKING):
            await self._handle(self._turn.tick(
                ts_ms,
                vad_speaking=self._vad.in_speech,
                max_wait_ms=self._endpoint_wait_cap_ms(),
                max_utterance_ms=self._max_utterance_ms(),
            ))

        if self._turn.state is TurnState.LISTENING:
            await self._handle(self._turn.on_silence(ts_ms))

        if (
            self._question_deadline_at is not None
            and ts_ms >= self._question_deadline_at
            and not self._deadline_reported
            and self._turn.state not in (TurnState.IDLE,)
        ):
            self._deadline_reported = True
            await self._handle(self._turn.on_error("question_timeout", ts_ms))

    async def aclose(self) -> None:
        self._cancel_tts.set()
        self._cancel_question_speech()
        if self._stt_preopen_task is not None and not self._stt_preopen_task.done():
            self._stt_preopen_task.cancel()
            await asyncio.gather(self._stt_preopen_task, return_exceptions=True)
            self._stt_preopen_task = None
        if self._reply_task is not None:
            self._reply_task.cancel()
            await asyncio.gather(self._reply_task, return_exceptions=True)
            self._reply_task = None
        if self._stt is not None:
            await self._stt.cancel()
            self._stt = None
        for resource in (self._llm, self._tts, self._http_client):
            closer = getattr(resource, "aclose", None)
            if callable(closer):
                try:
                    res = closer()
                    if inspect.isawaitable(res):
                        await res
                except Exception:
                    pass

    # ------------------------------------------------------------------ #
    # Action handling
    # ------------------------------------------------------------------ #
    async def _handle(self, events: list[TurnEvent]) -> None:
        cancel_armed = False
        for event in events:
            if event.turn_id != self._turn.turn_id:
                continue
            action = event.action
            if action is TurnAction.START_STT:
                await self._start_stt()
            elif action is TurnAction.FINALIZE_STT:
                await self._finalize_stt()
            elif action is TurnAction.REQUEST_LLM:
                self._cancel_question_speech()
                self._reply_task = asyncio.create_task(self._run_reply(event.turn_id))
            elif action in (TurnAction.CANCEL_LLM, TurnAction.CANCEL_TTS):
                if not cancel_armed:
                    # Stop the running stream, then arm a fresh token for the
                    # next utterance. The running stream holds the old token,
                    # so it stays cancelled while the next reply is not.
                    self._cancel_tts.set()
                    if self._reply_task is not None and not self._reply_task.done():
                        self._reply_task.cancel()
                    self._cancel_tts = asyncio.Event()
                    cancel_armed = True
            elif action is TurnAction.FLUSH_PLAYBACK:
                self._emit({"type": "cancel_audio", "reason": "barge_in"})
            elif action is TurnAction.TRIM_CONTEXT:
                # B5 policy: the interrupted utterance is explicitly discarded
                # (never scored); the next speech is a fresh answer.
                self._emit({"type": "turn_discarded", "reason": "barge_in", "turn_id": event.turn_id})
                self._emit({
                    "type": "context_trim",
                    "heard_chars": len(self._spoken_line),
                    "discarded_chars": max(0, len(self._generated_line) - len(self._spoken_line)),
                })
            elif action is TurnAction.SILENCE_REPROMPT:
                self._cancel_tts = asyncio.Event()
                self._reply_task = asyncio.create_task(
                    self._speak_line(SILENCE_PROMPT_LINE, event.turn_id)
                )
            elif action is TurnAction.SILENCE_WRAPUP:
                self._emit({"type": "silence_wrapup", "turn_id": event.turn_id})
            elif action is TurnAction.TURN_COMPLETE:
                self._remember_turn()
                # A completed turn is proof the voice pipeline recovered.
                self._report_capability("voice", "healthy", "turn_complete")
                summary = dict(event.detail.get("metrics") or {})
                if self._llm_calls and self._provider_llm_calls == self._llm_calls:
                    # Every call reported provider usage: replace the estimate.
                    self._usage.set_llm_tokens(
                        self._provider_input_tokens, self._provider_output_tokens
                    )
                usage = self._usage.snapshot()
                summary["usage"] = usage
                summary["cost_inr"] = usage["cost_inr"]
                self._accumulate_cost(usage["cost_inr"])
                summary["session_cost_inr"] = round(self._session_cost_inr, 4)
                summary["budget_exhausted"] = self._budget_exhausted
                summary["model_used"] = self._routing_model
                summary["routing_arm"] = self._routing_arm
                summary["routing_escalated"] = self._routing_escalated
                summary["routing_reason"] = self._routing_reason
                self._usage = UsageMeter()
                self._observe_turn_metrics(summary)
                self._routing_model = ""
                self._routing_arm = ""
                self._routing_escalated = False
                self._routing_reason = ""
                self._emit({"type": "turn_complete", "metrics": summary})
            elif action is TurnAction.FALLBACK_LINE:
                # A prior CANCEL_TTS event may have set the old cancellation
                # event; the fallback line needs a fresh one so it can speak.
                self._cancel_tts = asyncio.Event()
                self._reply_task = asyncio.create_task(self._speak_fallback(event.turn_id))
            self._emit({
                "type": "state",
                "state": self._turn.state.value,
                "turn_id": self._turn.turn_id,
            })

    def _max_utterance_ms(self) -> int:
        """Cap one utterance; noise-only 'speech' is cut much earlier.

        If the STT has produced no text at all after a short window, the VAD is
        almost certainly reacting to ambient noise, not to an answer: finalize
        early so the interviewer can re-prompt instead of waiting a full minute.
        """
        hard_cap = max(10, int(os.environ.get("AGENT_MAX_UTTERANCE_SEC", "60"))) * 1000
        no_text_cap = max(5, int(os.environ.get("AGENT_MAX_UTTERANCE_NO_TEXT_SEC", "20"))) * 1000
        has_text = bool((self._turn.transcript or "").strip())
        return hard_cap if has_text else no_text_cap

    def _endpoint_wait_cap_ms(self) -> int | None:
        """Batch STT emits no partials, so semantic endpointing is blind to the
        answer text: cap the wait instead of always burning the full budget."""
        provider = str(getattr(self._stt, "provider", "") or "").lower()
        if "deepgram" in provider:
            return None
        # 2.2s: candidates pause to think mid-answer. At 1.2s the turn was
        # finalized on the first pause and the rest of the answer was lost.
        return max(0, int(os.environ.get("AGENT_ENDPOINT_BATCH_MAX_WAIT_MS", "2200")))

    async def _preopen_stt(self) -> None:
        """Open the STT stream ahead of speech; failures surface at speech start."""
        try:
            await self._start_stt()
        except asyncio.CancelledError:
            raise
        except Exception:
            pass

    async def _start_stt(self) -> None:
        # Idempotent: a pre-open at question start and the turn's START_STT can
        # race, and only one provider handshake may happen.
        async with self._stt_open_lock:
            if self._stt is not None:
                return
            hotwords = build_stt_hotwords(self._context)
            try:
                params = inspect.signature(self._stt_service.open).parameters
            except (TypeError, ValueError):
                params = {}
            try:
                if "prompt" in params:
                    self._stt = await self._stt_service.open(
                        on_partial=self._on_partial,
                        language=self._language,
                        prompt=hotwords or None,
                    )
                else:
                    self._stt = await self._stt_service.open(
                        on_partial=self._on_partial, language=self._language
                    )
            except Exception as exc:
                self._report_capability("voice", "failed", f"stt_open_failed: {exc}")
                raise

    def memory_snapshot(self) -> dict:
        """Small, Mongo-safe memory image for resume across pods."""
        return {
            "recent_turns": list(self._recent_turns),
            "asked_questions": list(self._asked_questions),
            "language": self._language,
            "attached_code": self._attached_code,
            "attached_whiteboard": self._attached_whiteboard,
        }

    def restore_memory(self, memory) -> None:
        if not isinstance(memory, dict):
            return
        turns = memory.get("recent_turns")
        if isinstance(turns, list):
            self._recent_turns = [turn for turn in turns if isinstance(turn, dict)][-3:]
        questions = memory.get("asked_questions")
        if isinstance(questions, list):
            self._asked_questions = [str(q) for q in questions if q][-6:]
        language = memory.get("language")
        if language:
            self._language = str(language)
        if isinstance(memory.get("attached_code"), str):
            self._attached_code = memory["attached_code"][:4000]
        if isinstance(memory.get("attached_whiteboard"), str):
            self._attached_whiteboard = memory["attached_whiteboard"][:4000]

    def _remember_turn(self) -> None:
        """Fold the finished turn into the rolling window used by later turns."""
        question = str(self._turn.question or "").strip()
        answer = str(self._turn.transcript or "").strip()
        if question and answer:
            self._recent_turns.append({"question": question, "answer": answer})
            self._recent_turns = self._recent_turns[-3:]
        if question and question not in self._asked_questions:
            self._asked_questions.append(question)
            self._asked_questions = self._asked_questions[-6:]

    def _on_partial(self, text: str) -> None:
        self._turn.on_stt_partial(text)
        self._emit({"type": "partial_transcript", "text": text})

    async def _finalize_stt(self) -> None:
        stream = self._stt
        self._stt = None
        if stream is None:
            return
        text, provider = await stream.finish()
        self._stt_provider = str(provider or "")
        self._usage.add_stt(0, provider=self._stt_provider)
        rejected = False
        if is_low_quality_transcript(text):
            # Noise hallucination: never score it as an answer.
            rejected = True
            if self._turn.metrics is not None:
                self._turn.metrics.count("stt_low_quality_rejected")
            text = ""
        elif is_non_answer_blip(text):
            # "Okay." from 800 ms of noise is not an answer: empty text makes
            # the turn re-open the mic and reprompt instead of moving on.
            rejected = True
            if self._turn.metrics is not None:
                self._turn.metrics.count("stt_non_answer_rejected")
            text = ""
        self._emit({
            "type": "final_transcript",
            "text": text,
            "provider": provider,
            **({"rejected": True} if rejected else {}),
        })
        await self._handle(self._turn.on_stt_final(text, self._clock()))

    # ------------------------------------------------------------------ #
    # Reply generation
    # ------------------------------------------------------------------ #
    async def _run_reply(self, turn_id: int) -> None:
        from app.interview.policy import _build_user_message
        from app.interview.core.rules import interviewer_system_prompt

        try:
            job_title = self._context.get("job_title")
            system = interviewer_system_prompt(
                job_title=job_title,
                candidate_name=self._context.get("candidate_name") or "the candidate",
                include_bridge=True,
            )
            user = _build_user_message(
                question=self._turn.question or "",
                expected_concepts=self._context.get("expected_concepts") or [],
                answer=self._turn.transcript,
                job_title=job_title,
                job_description=self._context.get("job_description"),
                candidate_name=self._context.get("candidate_name") or "the candidate",
                stage=self._context.get("stage"),
                turn_index=self._turn.turn_id,
                is_follow_up=False,
                follow_up_allowed=True,
                asked_questions=self._asked_questions,
                recent_turns=self._recent_turns,
                clarifications_used=0,
                language=self._language,
            )
            if self._attached_code:
                user += f"\n\n[Attached Candidate Code]\n{self._attached_code[:2000]}"
            if self._attached_whiteboard:
                user += f"\n\n[Attached Architecture Whiteboard]\n{self._attached_whiteboard[:2000]}"
            self._usage.add_llm(input_chars=len(system) + len(user))
            setter = getattr(self._llm, "set_turn_context", None)
            if callable(setter):
                setter({
                    "turn_index": self._context.get("turn_index") or self._turn.turn_id,
                    "is_follow_up": bool(self._context.get("is_follow_up")),
                    "difficulty_level": self._context.get("difficulty_level"),
                    "red_flags": self._context.get("red_flags"),
                    "pending_probe": self._context.get("pending_probe"),
                    "budget_exhausted": self._budget_exhausted,
                })
            chunker = SentenceChunker(min_chars=40, max_chars=180, first_min_chars=12)
            buffer = ""
            heard = ""
            first_token = True
            # Decouple synthesis from generation: the LLM stream keeps filling
            # the chunker while a single consumer speaks the chunks in order.
            speak_queue: asyncio.Queue = asyncio.Queue()
            speak_errors: list[BaseException] = []

            async def _tts_consumer() -> None:
                try:
                    while True:
                        item = await speak_queue.get()
                        if item is None:
                            return
                        await self._speak(item, turn_id)
                except asyncio.CancelledError:
                    raise
                except BaseException as exc:  # surfaced after the stream ends
                    speak_errors.append(exc)

            speak_task = asyncio.create_task(_tts_consumer())
            aborted = False
            stream_failed = False
            self._llm_calls += 1
            try:
                async for delta in self._llm.stream(system, user):
                    if turn_id != self._turn.turn_id or self._cancel_tts.is_set():
                        aborted = True
                        break
                    if first_token:
                        first_token = False
                        await self._handle(self._turn.on_llm_first_token(self._clock()))
                    buffer += delta
                    self._usage.add_llm(output_chars=len(delta))
                    line = extract_string_field(buffer, "interviewer_line")
                    if line and len(line) > len(heard):
                        self._generated_line = line
                        self._spoken_line = line
                        new_text = line[len(heard):]
                        heard = line
                        for chunk in chunker.push(new_text):
                            await speak_queue.put(chunk)
                if not aborted:
                    self._capture_provider_usage()
                    self._capture_routing_decision()
                    tail = chunker.flush()
                    if tail:
                        await speak_queue.put(tail)
            except BaseException:
                stream_failed = True
                raise
            finally:
                await speak_queue.put(None)
                if aborted or stream_failed:
                    await speak_task

            if aborted:
                return

            assessment = self._parse_assessment(buffer)
            second_task = None
            if self._second_pass_reason(assessment):
                # Overlap the verification call with the remaining speech drain
                # instead of blocking the turn after it.
                second_task = asyncio.create_task(self._run_second_pass(assessment, turn_id))

            await speak_task
            if speak_errors:
                if second_task is not None:
                    second_task.cancel()
                raise speak_errors[0]
            if second_task is not None:
                corrected = await second_task
                if corrected is not None:
                    assessment = corrected
            await self._dispatch_tools(assessment, turn_id)
            if not heard.strip():
                if self._turn.metrics is not None:
                    self._turn.metrics.count("llm_no_line")
                await self._speak(FALLBACK_LINE, turn_id)
            if self._turn.state is TurnState.SPEAKING:
                await self._handle(self._turn.on_playback_done(self._clock()))
            elif self._turn.state is TurnState.THINKING and turn_id == self._turn.turn_id:
                # TTS produced no audio at all (provider returned nothing). End
                # the turn instead of leaving the interview stuck in THINKING.
                await self._handle(self._turn.force_complete(self._clock(), reason="no_tts_audio"))
        except asyncio.CancelledError:
            return
        except Exception as exc:
            self._report_capability("voice", "degraded", f"reply_failed: {exc}")
            await self._handle(self._turn.on_error(str(exc), self._clock()))

    def _accumulate_cost(self, cost: float) -> None:
        self._session_cost_inr += max(0.0, float(cost or 0))
        if not self._budget_exhausted and self._session_cost_inr >= self._budget_inr:
            self._budget_exhausted = True
            # Stop paying for premium TTS once the session budget is spent.
            prefer_free = getattr(self._tts, "prefer_free", None)
            if callable(prefer_free):
                prefer_free()
            self._emit({
                "type": "budget_capped",
                "session_cost_inr": round(self._session_cost_inr, 4),
                "budget_inr": self._budget_inr,
            })
            try:
                from agent_runtime.telemetry import METRICS

                METRICS.inc("agent_budget_exhausted")
            except Exception:
                pass

    def _capture_provider_usage(self) -> None:
        usage = getattr(self._llm, "last_usage", None)
        if not isinstance(usage, dict):
            return
        self._provider_llm_calls += 1
        self._provider_input_tokens += int(usage.get("input_tokens") or 0)
        self._provider_output_tokens += int(usage.get("output_tokens") or 0)

    def _capture_routing_decision(self) -> None:
        """Record the router's decision for the LLM call that just finished.

        Counted per call (main reply + verification pass) with the full
        arm/model/escalated/reason label set, so an A/B ramp can be analysed
        from /metrics alone. The turn summary keeps the LAST decision, which is
        the model that produced the final assessment the client sees.
        """
        decision = getattr(self._llm, "last_decision", None)
        if decision is None:
            return
        arm = str(getattr(decision, "arm", "") or "")
        model = str(getattr(decision, "model", "") or "")
        escalated = bool(getattr(decision, "escalated", False))
        reason = str(getattr(decision, "reason", "") or "")
        self._routing_model = model
        self._routing_arm = arm
        self._routing_escalated = self._routing_escalated or escalated
        if reason:
            self._routing_reason = (
                reason if not self._routing_reason else f"{self._routing_reason}+{reason}"
            )
        try:
            from agent_runtime.telemetry import METRICS

            METRICS.inc(
                "agent_routing_decision",
                arm=arm or "unknown",
                model=model or "unknown",
                escalated=str(escalated).lower(),
                reason=reason or "none",
            )
        except Exception:
            pass

    def on_playback_ack(self, ack_seq: int, last_sent_seq: int) -> None:
        """Client told us what it actually played; feed the turn metrics."""
        self._turn.on_playback_ack(ack_seq, last_sent_seq, self._clock())

    @staticmethod
    def _observe_turn_metrics(summary) -> None:
        if not isinstance(summary, dict):
            return
        from agent_runtime.telemetry import METRICS

        if summary.get("model_used"):
            METRICS.inc("agent_model_used", model=str(summary["model_used"]))
        if summary.get("routing_arm"):
            METRICS.inc("agent_routing_arm", arm=str(summary["routing_arm"]))
        for key in (
            "vad_end_ms",
            "cost_inr",
            "stt_final_ms",
            "llm_ttft_ms",
            "tts_ttfb_ms",
            "question_tts_ttfb_ms",
            "question_first_audio_ms",
            "e2e_ms",
            "playback_start_ms",
            "playback_end_ms",
            "voice_to_voice_ms",
            "turn_total_ms",
        ):
            value = summary.get(key)
            if not isinstance(value, (int, float)):
                continue
            if key == "cost_inr":
                # Rupee buckets, not millisecond buckets.
                METRICS.observe(
                    "agent_cost_inr", float(value), buckets=(0.5, 1, 2, 3, 5, 10, 20, 50, 100)
                )
            else:
                METRICS.observe(f"agent_{key}", float(value))

    def interrupt(self) -> None:
        """Cancel in-flight speech (barge-in / proctoring pause)."""
        self._cancel_tts.set()
        if self._reply_task is not None and not self._reply_task.done():
            self._reply_task.cancel()
        self._cancel_tts = asyncio.Event()

    def announce(self, text: str) -> None:
        """Queue a short system line without changing the turn state."""
        self._cancel_tts = asyncio.Event()
        self._reply_task = asyncio.create_task(self._speak_line(text, self._turn.turn_id))

    @staticmethod
    def _parse_assessment(buffer: str) -> dict | None:
        try:
            data = json.loads(buffer)
        except (TypeError, ValueError):
            return None
        return data if isinstance(data, dict) else None

    @staticmethod
    def _valid_probe(follow_up) -> bool:
        return bool(
            isinstance(follow_up, dict)
            and str(follow_up.get("question") or "").strip()
            and str(follow_up.get("anchored_on") or "").strip()
        )

    @classmethod
    def _second_pass_reason(cls, assessment: dict | None) -> str:
        """Cheap trigger: only verify turns that could carry a wrong decision."""
        if not isinstance(assessment, dict):
            return "invalid_json"
        decision = str(assessment.get("decision") or "").upper()
        if decision == "PROBE_FURTHER" and not cls._valid_probe(assessment.get("follow_up")):
            return "probe_without_anchor"
        if assessment.get("red_flags"):
            return "red_flags"
        try:
            relevance = float(assessment.get("relevance") or 0)
            depth = float(assessment.get("depth") or 0)
            correctness = float(assessment.get("correctness") or 0)
        except (TypeError, ValueError):
            return "invalid_scores"
        if (depth >= 8 and correctness <= 3) or (correctness >= 8 and depth <= 3) or (relevance >= 8 and correctness <= 2):
            return "score_conflict"
        return ""

    async def _run_second_pass(self, first: dict | None, turn_id: int) -> dict | None:
        """One bounded verification call. Never raises scores, never unbounded."""
        metrics = self._turn.metrics
        if self._budget_exhausted:
            if metrics is not None:
                metrics.count("second_pass_skipped_budget")
            return None
        if self._second_pass_used >= 2:
            return None
        if metrics is not None:
            requested_at = metrics.marks.get("llm_request")
            if requested_at is not None and self._clock() - requested_at > 1800:
                metrics.count("second_pass_skipped_latency")
                return None
            metrics.count("second_pass_requests")
        self._second_pass_used += 1
        # Verification is exactly where the cheap model is most likely to be
        # wrong: route this one call to the escalation model.
        setter = getattr(self._llm, "set_turn_context", None)
        if callable(setter):
            setter({"escalate": True})
        system = (
            "You verify an interview assessment. Return ONLY valid json with the same keys. "
            "Never raise any score. Keep interviewer_line unchanged. If decision is "
            "PROBE_FURTHER but follow_up is missing or not anchored on the answer, use PASS."
        )
        user = (
            f"Question: {self._turn.question}\n"
            f"Answer: {self._turn.transcript}\n"
            f"First assessment: {json.dumps(first or {})}"
        )
        buffer = ""
        self._llm_calls += 1
        try:
            async for delta in self._llm.stream(system, user):
                if turn_id != self._turn.turn_id or self._cancel_tts.is_set():
                    return None
                buffer += delta
            self._capture_provider_usage()
            self._capture_routing_decision()
        except Exception:
            if metrics is not None:
                metrics.count("second_pass_failed")
            return None
        second = self._parse_assessment(buffer)
        if second is None:
            if metrics is not None:
                metrics.count("second_pass_failed")
            return None
        if metrics is not None:
            metrics.count("second_pass_applied")
        return self._merge_second_pass(first or {}, second)

    @classmethod
    def _merge_second_pass(cls, first: dict, second: dict) -> dict:
        """Accept only stricter output: scores can go down, probes must be anchored."""
        merged = dict(first)
        for key in ("relevance", "depth", "correctness"):
            try:
                candidate = float(second.get(key) or 0)
            except (TypeError, ValueError):
                continue
            base = first.get(key)
            # No usable first pass: accept the verified value. Otherwise only
            # ever lower a score, never raise it.
            merged[key] = candidate if base is None else min(float(base), candidate)
        decision = str(second.get("decision") or first.get("decision") or "PASS").upper()
        if decision == "PROBE_FURTHER" and cls._valid_probe(second.get("follow_up")):
            merged["follow_up"] = second["follow_up"]
        else:
            if decision == "PROBE_FURTHER":
                decision = "PASS"
            merged["follow_up"] = None
        merged["decision"] = decision
        for key in ("missing_concepts", "red_flags"):
            if isinstance(second.get(key), list):
                merged[key] = second[key]
        return merged

    async def _dispatch_tools(self, assessment: dict | str | None, turn_id: int) -> None:
        """Turn one parsed assessment into validated in-loop tool calls."""
        if self._tools is None or turn_id != self._turn.turn_id:
            return
        if isinstance(assessment, str):
            assessment = self._parse_assessment(assessment)
        if not isinstance(assessment, dict):
            if self._turn.metrics is not None:
                self._turn.metrics.count("llm_json_invalid")
            return
        turn_index = int(self._context.get("turn_index") or turn_id)
        calls = decide_tool_calls(
            assessment,
            turn_id=turn_id,
            next_turn_index=turn_index + 1,
            is_last_turn=bool(self._context.get("is_last_turn")),
            probe_allowed=bool(self._context.get("probe_allowed", True)),
        )
        for name, raw in calls:
            result = await self._tools.dispatch(
                name, raw, idempotency_key=f"turn:{turn_id}:{name}"
            )
            self._emit({
                "type": "tool_result",
                "tool": name,
                "ok": result.ok,
                "detail": result.detail,
                "error": result.error,
            })

    @staticmethod
    def _tts_error_event() -> dict:
        """Client-safe TTS failure: never carries provider exception text."""
        return {
            "type": "error",
            "code": "TTS_UNAVAILABLE",
            "retryable": True,
            "user_message": "Voice is temporarily unavailable.",
        }

    async def _speak_line(self, text: str, turn_id: int) -> None:
        try:
            await self._speak(text, turn_id)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.warning("tts_unavailable: %s", redact_secrets(str(exc)))
            self._report_capability("voice", "degraded", "tts_unavailable")
            self._emit(self._tts_error_event())

    async def _speak_fallback(self, turn_id: int) -> None:
        try:
            await self._speak(FALLBACK_LINE, turn_id)
        except asyncio.CancelledError:
            return
        except Exception as exc:
            # Never re-enter on_error here: that would schedule another fallback
            # line and loop forever when TTS itself is down.
            logger.warning("tts_unavailable: %s", redact_secrets(str(exc)))
            self._report_capability("voice", "failed", "tts_fallback_failed")
            self._emit(self._tts_error_event())
        # Always end the turn: on_error already moved the state to LISTENING,
        # so the old `if state is SPEAKING` check could never complete it and
        # the client stayed on the same question forever.
        if turn_id == self._turn.turn_id:
            await self._handle(self._turn.force_complete(self._clock(), reason="fallback_line"))

    def _cancel_question_speech(self) -> None:
        """Stop question narration without touching the reply cancel token."""
        self._question_cancel.set()
        task = self._question_task
        self._question_task = None
        if task is not None and not task.done():
            task.cancel()

    async def _speak_question_safe(self, text: str, turn_id: int) -> None:
        try:
            await self._speak(
                text, turn_id, phase="question", cancel=self._question_cancel
            )
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.warning("question_tts_unavailable: %s", redact_secrets(str(exc)))
            self._report_capability("voice", "degraded", "question_tts_unavailable")
            self._emit(self._tts_error_event())
        finally:
            if turn_id == self._turn.turn_id:
                self._turn.on_question_end()
                self._emit({
                    "type": "state",
                    "state": self._turn.state.value,
                    "turn_id": turn_id,
                })

    async def _speak(
        self,
        text: str,
        turn_id: int,
        *,
        phase: str = "reply",
        cancel: asyncio.Event | None = None,
    ) -> None:
        cancel = cancel or self._cancel_tts
        if not text.strip() or turn_id != self._turn.turn_id or cancel.is_set():
            return
        if phase == "question":
            self._turn.on_question_tts_request(self._clock())
        else:
            await self._handle(self._turn.on_tts_request(self._clock()))
        self._utterance_id += 1
        utterance_id = self._utterance_id
        async for pcm in self._tts.stream(text, cancel=cancel):
            if turn_id != self._turn.turn_id or cancel.is_set():
                return
            if phase == "question":
                self._turn.on_question_tts_chunk(self._clock())
            else:
                await self._handle(self._turn.on_tts_chunk(self._clock()))
            self._emit({"type": "audio_out", "pcm": pcm, "utterance_id": utterance_id})
        self._usage.add_tts(len(text), provider=getattr(self._tts, "last_provider", None))
