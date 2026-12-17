"""Per-session agent object and inbound sequence window.

Phase 2 is transport-only: the agent echoes accepted candidate audio back as
agent audio and records durable state events. STT/LLM/TTS adapters plug into
``InterviewAgent.handle_audio_in`` in Phase 3 without changing the protocol.
"""
from __future__ import annotations

from collections import deque
from typing import Any

from agent_runtime import protocol as proto
from agent_runtime.event_log import EventLog
from agent_runtime.proctoring import ProctoringAction, ProctoringBus, ProctoringEvent
from agent_runtime.voice_loop import VoiceLoop


class SeqWindow:
    """Sliding-window duplicate/out-of-order filter for inbound audio frames.

    * already-seen seq   -> rejected, ``duplicates`` incremented
    * next expected seq  -> accepted, drains any buffered frames after it
    * small gap          -> buffered (bounded reorder window)
    * gap too large      -> resync: accept, count a gap, drop older buffers
    """

    def __init__(self, reorder_window: int = 64) -> None:
        self.reorder_window = max(1, int(reorder_window))
        self.next_expected = 0
        self.pending: set[int] = set()
        self.duplicates = 0
        self.gaps = 0

    def accept(self, seq: int) -> bool:
        if seq < self.next_expected:
            self.duplicates += 1
            return False
        if seq == self.next_expected:
            self.next_expected += 1
            while self.next_expected in self.pending:
                self.pending.discard(self.next_expected)
                self.next_expected += 1
            return True
        if seq in self.pending:
            self.duplicates += 1
            return False
        if seq - self.next_expected > self.reorder_window:
            self.gaps += 1
            self.next_expected = seq + 1
            self.pending = {s for s in self.pending if s > seq}
            return True
        self.pending.add(seq)
        return False

    @property
    def ack(self) -> int:
        """Highest contiguous seq accepted (or -1 before the first frame)."""
        return self.next_expected - 1

    def snapshot(self) -> dict[str, int]:
        return {
            "ack": self.ack,
            "duplicates": self.duplicates,
            "gaps": self.gaps,
            "pending": len(self.pending),
        }


class InterviewAgent:
    """One agent instance per interview session."""

    # Outbound audio kept in memory for resume replay. Audio is ephemeral;
    # durable state lives in the event log.
    OUTBOUND_RING = 200

    def __init__(
        self,
        session_id: str,
        event_log: EventLog,
        *,
        echo: bool = True,
        reorder_window: int = 64,
        turn_index: int = 1,
        state: str = "QUESTION_READY",
        voice_loop: VoiceLoop | None = None,
    ) -> None:
        self.session_id = session_id
        self.event_log = event_log
        self.echo = echo
        self.state = state
        self.turn_index = int(turn_index)
        self.window = SeqWindow(reorder_window)
        self.out_seq = 0
        self.utterance_id = 0
        self.connected = False
        self.last_playback_ack = 0
        self._outbound: deque[bytes] = deque(maxlen=self.OUTBOUND_RING)
        self._outbound_meta: deque[dict[str, int]] = deque(maxlen=self.OUTBOUND_RING)
        self._voice_loop = voice_loop
        self._outbox: list[bytes | dict] = []
        self.proctoring = ProctoringBus()
        if voice_loop is not None:
            voice_loop.set_emit(self._voice_emit)

    # ------------------------------------------------------------------ #
    # Lifecycle
    # ------------------------------------------------------------------ #
    def on_connect(self, *, last_ack_seq: int = 0, resumed: bool = False) -> proto.HelloAck:
        self.connected = True
        if resumed:
            self.utterance_id += 1
            self.last_playback_ack = max(self.last_playback_ack, int(last_ack_seq))
            self.event_log.append(
                self.session_id,
                "session_resumed",
                {"last_ack_seq": int(last_ack_seq)},
                turn_id=self.turn_index,
            )
        else:
            self.event_log.append(
                self.session_id, "session_connected", {}, turn_id=self.turn_index
            )
        self.event_log.checkpoint(
            self.session_id, state=self.state, turn_index=self.turn_index
        )
        return proto.HelloAck(
            session_id=self.session_id,
            server_time_ms=proto.now_ms(),
            state=self.state,
            resumed=resumed,
        )

    def on_disconnect(self) -> None:
        self.connected = False
        self.event_log.append(self.session_id, "session_disconnected", {}, turn_id=self.turn_index)
        self.event_log.checkpoint(
            self.session_id,
            state=self.state,
            turn_index=self.turn_index,
            last_client_seq=self.window.ack,
            last_ack_seq=self.last_playback_ack,
        )

    def restore_memory(self, memory) -> None:
        """Rehydrate the voice loop after a resume on another pod."""
        if self._voice_loop is not None and isinstance(memory, dict):
            self._voice_loop.restore_memory(memory)

    async def on_disconnect_async(self) -> None:
        """Disconnect path that also tears down in-flight voice work."""
        if self._voice_loop is not None:
            await self._voice_loop.aclose()
        self.on_disconnect()

    # ------------------------------------------------------------------ #
    # Voice loop
    # ------------------------------------------------------------------ #
    def _voice_emit(self, event: dict) -> None:
        if event.get("type") == "turn_complete":
            # Durable per-turn latency/cost record: the report script
            # aggregates these into p50/p95 without touching live audio state.
            self.event_log.append(
                self.session_id,
                "turn_metrics",
                event.get("metrics") or {},
                turn_id=self.turn_index,
            )
            if self._voice_loop is not None:
                # Memory snapshot so a different pod can resume this interview.
                self.event_log.checkpoint(
                    self.session_id,
                    memory=self._voice_loop.memory_snapshot(),
                    state=self.state,
                    turn_index=self.turn_index,
                )
        if event.get("type") == "audio_out":
            pcm = event.get("pcm") or b""
            if not pcm:
                return
            self.out_seq += 1
            raw = proto.encode_audio_frame(proto.KIND_AUDIO_OUT, self.out_seq, pcm)
            self._outbound.append(raw)
            self._outbound_meta.append({
                "seq": self.out_seq,
                "utterance_id": int(event.get("utterance_id") or 0),
            })
            self._outbox.append(raw)
            return
        self._outbox.append(event)

    def drain_outbox(self) -> list[bytes | dict]:
        items = list(self._outbox)
        self._outbox.clear()
        return items

    async def start_turn(self, question_id: str, question: str, context: dict | None = None) -> list[bytes | dict]:
        if self._voice_loop is None:
            return [{
                "type": "error",
                "code": "VOICE_LOOP_DISABLED",
                "message": "The realtime voice loop is not enabled for this deployment.",
                "retryable": False,
            }]
        await self._voice_loop.start_question(
            question_id=question_id, question=question, context=context
        )
        return self.drain_outbox()

    async def handle_proctoring_event(self, message: proto.ProctoringEventMsg) -> list[bytes | dict]:
        """Route a disclosed room event through the in-loop proctoring policy."""
        event = ProctoringEvent(
            event_type=message.event_type,
            ts_ms=int(message.ts_ms or proto.now_ms()),
            detail=message.detail,
        )
        turn_active = bool(
            self._voice_loop is not None
            and self._voice_loop.turn.state.value not in ("IDLE", "LISTENING")
        )
        decision = self.proctoring.publish(event, turn_active=turn_active)
        if self._voice_loop is not None and decision.action is not ProctoringAction.IGNORE:
            if decision.action is ProctoringAction.PAUSE_TURN:
                self._voice_loop.interrupt()
            if decision.spoken_line:
                self._voice_loop.announce(decision.spoken_line)
        return [{
            "type": "proctoring_decision",
            "event_type": event.event_type,
            "action": decision.action.value,
            "reason": decision.reason,
            "counts": self.proctoring.snapshot(),
        }]

    # ------------------------------------------------------------------ #
    # Media
    # ------------------------------------------------------------------ #
    async def handle_audio_in(self, frame: proto.AudioFrame) -> list[bytes | dict]:
        """Filter one inbound frame; run the voice loop or echo it back."""
        accepted = self.window.accept(frame.seq)
        if not accepted:
            return []
        if self._voice_loop is not None:
            await self._voice_loop.on_audio(frame.pcm, frame.ts_ms)
            return self.drain_outbox()
        out: list[bytes] = []
        if self.echo:
            self.out_seq += 1
            out.append(
                proto.encode_audio_frame(proto.KIND_AUDIO_OUT, self.out_seq, frame.pcm)
            )
            self._outbound.append(out[-1])
            self._outbound_meta.append({"seq": self.out_seq, "utterance_id": self.utterance_id})
        return out

    def ack_message(self) -> proto.Ack:
        return proto.Ack(
            seq=self.window.ack,
            duplicates=self.window.duplicates,
            gaps=self.window.gaps,
        )

    def handle_playback_ack(self, message: proto.PlaybackAck) -> None:
        self.last_playback_ack = max(self.last_playback_ack, int(message.seq))
        if self._voice_loop is not None:
            self._voice_loop.on_playback_ack(self.last_playback_ack, self.out_seq)

    def replay_outbound_after(self, seq: int) -> list[bytes]:
        """Audio frames after the client's last playback ack (resume)."""
        frames = []
        for raw, meta in zip(self._outbound, self._outbound_meta):
            if meta["seq"] > int(seq):
                frames.append(raw)
        return frames

    def audio_replay_status(self, seq: int) -> dict:
        """Replayed vs irrecoverably lost interviewer audio after ``seq``.

        The outbound ring is bounded, so a long disconnect (or a pod change)
        can drop frames. The client must be told rather than silently missing
        part of the question.
        """
        last = max(0, int(seq or 0))
        replayed = sum(1 for meta in self._outbound_meta if meta["seq"] > last)
        return {
            "replayed": replayed,
            "lost": max(0, self.out_seq - last - replayed),
            "from_seq": last + 1,
            "out_seq": self.out_seq,
        }

    # ------------------------------------------------------------------ #
    # Control
    # ------------------------------------------------------------------ #
    def hello(self, message: proto.Hello, *, resumed: bool) -> proto.HelloAck:
        """In-band handshake: report state without re-emitting connect events."""
        return proto.HelloAck(
            session_id=self.session_id,
            server_time_ms=proto.now_ms(),
            state=self.state,
            resumed=resumed,
        )

    def state_message(self) -> proto.StateMsg:
        return proto.StateMsg(
            session_id=self.session_id,
            state=self.state,
            turn_index=self.turn_index,
            updated_at_ms=proto.now_ms(),
        )

    def snapshot(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "state": self.state,
            "turn_index": self.turn_index,
            "connected": self.connected,
            "out_seq": self.out_seq,
            "playback_ack": self.last_playback_ack,
            "inbound": self.window.snapshot(),
        }
