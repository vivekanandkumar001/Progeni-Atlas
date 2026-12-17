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
import time
from collections import deque
from typing import Any, Callable

from agent_runtime.chunker import SentenceChunker
from agent_runtime.endpointing import EndpointPolicy
from agent_runtime.llm import LLMAdapter
from agent_runtime.partial_json import extract_string_field
from agent_runtime.stt import STTService, ResilientSTTStream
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
    ) -> None:
        self._vad = vad
        self._stt_service = stt_service
        self._llm = llm
        self._tts = tts
        self._turn = turn_manager or TurnManager(endpoint_policy=EndpointPolicy())
        self._tools = tools
        self._clock = clock
        self._question_deadline_ms = int(question_deadline_ms)
        # When set, the server (not the browser) is the source of the active
        # question and its grading context.
        self._question_resolver = question_resolver
        self._emit_fn: Emit = lambda event: None
        self._stt: ResilientSTTStream | None = None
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
        # Cost guardrail: once the session budget is spent, stop escalating and
        # stop the verification pass. The interview itself keeps going.
        self._budget_inr = max(0.0, float(session_budget_inr))
        self._session_cost_inr = 0.0
        self._budget_exhausted = False
        # 300 ms of pre-interruption audio so barge-in does not lose the first words.
        self._preroll: deque[bytes] = deque(maxlen=15)
        # Question speech has its own cancel token so interrupting the question
        # can never poison the next reply's cancel event.
        self._question_task: asyncio.Task | None = None
        self._question_cancel = asyncio.Event()

    # ------------------------------------------------------------------ #
    # Wiring
    # ------------------------------------------------------------------ #
    def set_emit(self, emit: Emit) -> None:
        self._emit_fn = emit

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
            try:
                resolved = self._question_resolver(question_id)
                if inspect.isawaitable(resolved):
                    resolved = await resolved
            except Exception:
                resolved = None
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
        self._llm_calls = 0
        self._provider_llm_calls = 0
        self._provider_input_tokens = 0
        self._provider_output_tokens = 0
        self._preroll.clear()
        self._deadline_reported = False
        self._question_deadline_at = now + self._question_deadline_ms
        self._vad.reset()
        await self._handle(self._turn.start_turn(question_id=question_id, question=question, now_ms=now))
        self._emit({
            "type": "state",
            "state": self._turn.state.value,
            "turn_id": self._turn.turn_id,
            "question_id": question_id,
        })
        if self._tts is not None:
            # Speak the SERVER-resolved question text (never the client copy)
            # without blocking the audio receive loop.
            self._question_cancel = asyncio.Event()
            self._question_task = asyncio.create_task(
                self._speak_question_safe(question, self._turn.turn_id)
            )

    async def on_audio(self, pcm: bytes, ts_ms: int) -> None:
        self._preroll.append(pcm)
        was_speaking = self._turn.state is TurnState.SPEAKING
        vad_event = self._vad.process(pcm, ts_ms)
        if vad_event is not None:
            if vad_event.type is VadEventType.SPEECH_START:
                # Candidate started talking: stop the question narration.
                self._cancel_question_speech()
                await self._handle(self._turn.on_speech_start(ts_ms))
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
                await self._handle(self._turn.on_speech_end(ts_ms))
                self._preroll.clear()

        if self._stt is not None and self._turn.state in (
            TurnState.CANDIDATE_SPEAKING,
            TurnState.ENDPOINT_PENDING,
        ):
            try:
                await self._stt.send(pcm)
                # 16 kHz mono PCM16: 32 bytes per millisecond.
                self._usage.add_stt(len(pcm) // 32)
            except Exception:
                pass

        if self._turn.state is TurnState.ENDPOINT_PENDING:
            await self._handle(self._turn.tick(ts_ms, vad_speaking=self._vad.in_speech))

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
        if self._reply_task is not None:
            self._reply_task.cancel()
            await asyncio.gather(self._reply_task, return_exceptions=True)
            self._reply_task = None
        if self._stt is not None:
            await self._stt.cancel()
            self._stt = None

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
                    self._speak_line("Are you there? Take your time - I'm listening.", event.turn_id)
                )
            elif action is TurnAction.SILENCE_WRAPUP:
                self._emit({"type": "silence_wrapup", "turn_id": event.turn_id})
            elif action is TurnAction.TURN_COMPLETE:
                self._remember_turn()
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
                self._usage = UsageMeter()
                self._observe_turn_metrics(summary)
                self._routing_model = ""
                self._routing_arm = ""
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

    async def _start_stt(self) -> None:
        self._stt = await self._stt_service.open(
            on_partial=self._on_partial, language=self._language
        )

    def memory_snapshot(self) -> dict:
        """Small, Mongo-safe memory image for resume across pods."""
        return {
            "recent_turns": list(self._recent_turns),
            "asked_questions": list(self._asked_questions),
            "language": self._language,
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
        self._emit({"type": "final_transcript", "text": text, "provider": provider})
        await self._handle(self._turn.on_stt_final(text, self._clock()))

    # ------------------------------------------------------------------ #
    # Reply generation
    # ------------------------------------------------------------------ #
    async def _run_reply(self, turn_id: int) -> None:
        from app.services.interviewer_policy import _build_user_message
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
            chunker = SentenceChunker(min_chars=40, max_chars=180)
            buffer = ""
            heard = ""
            first_token = True
            self._llm_calls += 1
            async for delta in self._llm.stream(system, user):
                if turn_id != self._turn.turn_id or self._cancel_tts.is_set():
                    return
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
                        await self._speak(chunk, turn_id)
            self._capture_provider_usage()
            tail = chunker.flush()
            if tail:
                await self._speak(tail, turn_id)
            assessment = self._parse_assessment(buffer)
            if self._second_pass_reason(assessment):
                corrected = await self._run_second_pass(assessment, turn_id)
                if corrected is not None:
                    assessment = corrected
            decision = getattr(self._llm, "last_decision", None)
            if decision is not None:
                self._routing_model = str(getattr(decision, "model", "") or "")
                self._routing_arm = str(getattr(decision, "arm", "") or "")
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
            await self._handle(self._turn.on_error(str(exc), self._clock()))

    def _accumulate_cost(self, cost: float) -> None:
        self._session_cost_inr += max(0.0, float(cost or 0))
        if not self._budget_exhausted and self._session_cost_inr >= self._budget_inr:
            self._budget_exhausted = True
            # Stop paying for premium TTS once the session budget is spent.
            prefer_free = getattr(self._tts, "prefer_free", None)
            if callable(prefer_free):
                prefer_free()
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
            self._emit(self._tts_error_event())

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
