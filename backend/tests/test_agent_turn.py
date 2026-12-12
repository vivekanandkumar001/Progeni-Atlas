"""Phase 3 - turn manager state machine (pure, deterministic clock)."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_runtime.endpointing import EndpointPolicy  # noqa: E402
from agent_runtime.turn import TurnAction, TurnManager, TurnState  # noqa: E402


def _actions(events):
    return [event.action for event in events]


def _manager():
    return TurnManager(endpoint_policy=EndpointPolicy(min_wait_ms=300, max_wait_ms=2500))


def test_happy_path_listen_think_speak_complete():
    manager = _manager()
    manager.start_turn(question_id="q1", question="Tell me about the cache.", now_ms=0)
    assert manager.state is TurnState.LISTENING

    assert _actions(manager.on_speech_start(now_ms=100)) == [TurnAction.START_STT]
    assert manager.state is TurnState.CANDIDATE_SPEAKING
    assert manager.on_speech_end(now_ms=2000) == []
    assert manager.state is TurnState.ENDPOINT_PENDING

    # too early -> wait
    assert manager.tick(now_ms=2100) == []
    # complete transcript after min wait -> finalize
    manager.on_stt_partial("I used a Redis cache with a sliding window")
    assert _actions(manager.tick(now_ms=2400)) == [TurnAction.FINALIZE_STT]
    assert manager.state is TurnState.STT_FINALIZING

    assert _actions(manager.on_stt_final("I used a Redis cache with a sliding window", now_ms=2600)) == [TurnAction.REQUEST_LLM]
    assert manager.state is TurnState.THINKING

    manager.on_llm_first_token(now_ms=3000)
    manager.on_tts_request(now_ms=3100)
    assert _actions(manager.on_tts_chunk(now_ms=3200)) == []
    assert manager.state is TurnState.SPEAKING

    events = manager.on_playback_done(now_ms=5000)
    assert _actions(events) == [TurnAction.TURN_COMPLETE]
    assert manager.state is TurnState.LISTENING
    metrics = events[0].detail["metrics"]
    assert metrics["stt_final_ms"] == 600
    assert metrics["e2e_ms"] == 1200
    assert metrics["turn_total_ms"] == 5000


def test_barge_in_cancels_tts_and_returns_to_candidate_speaking():
    manager = _manager()
    manager.start_turn(question_id="q1", question="Q", now_ms=0)
    manager.on_speech_start(now_ms=10)
    manager.on_speech_end(now_ms=100)
    manager.tick(now_ms=3200)  # max wait -> finalize
    manager.on_stt_final("something substantive", now_ms=3300)
    manager.on_tts_chunk(now_ms=3400)
    assert manager.state is TurnState.SPEAKING

    events = manager.on_speech_start(now_ms=3500)
    actions = _actions(events)
    assert TurnAction.CANCEL_TTS in actions
    assert TurnAction.FLUSH_PLAYBACK in actions
    assert TurnAction.TRIM_CONTEXT in actions
    assert manager.state is TurnState.CANDIDATE_SPEAKING
    assert manager.metrics.summary()["count_barge_ins"] == 1


def test_endpoint_resumes_when_speech_returns():
    manager = _manager()
    manager.start_turn(question_id="q1", question="Q", now_ms=0)
    manager.on_speech_start(now_ms=10)
    manager.on_speech_end(now_ms=100)
    assert manager.tick(now_ms=3000, vad_speaking=True) == []
    assert manager.state is TurnState.CANDIDATE_SPEAKING


def test_empty_final_triggers_fallback_line():
    manager = _manager()
    manager.start_turn(question_id="q1", question="Q", now_ms=0)
    manager.on_speech_start(now_ms=10)
    manager.on_speech_end(now_ms=100)
    manager.tick(now_ms=2700)
    events = manager.on_stt_final("   ", now_ms=2800)
    assert _actions(events) == [TurnAction.FALLBACK_LINE]
    assert manager.state is TurnState.LISTENING


def test_stt_partial_is_used_for_endpointing():
    manager = _manager()
    manager.start_turn(question_id="q1", question="Q", now_ms=0)
    manager.on_speech_start(now_ms=10)
    manager.on_speech_end(now_ms=100)
    manager.on_stt_partial("I built")
    assert manager.tick(now_ms=400) == []  # incomplete
    manager.on_stt_partial("I built a cache with an LRU eviction policy")
    assert _actions(manager.tick(now_ms=450)) == [TurnAction.FINALIZE_STT]


def test_error_path_returns_fallback_actions():
    manager = _manager()
    manager.start_turn(question_id="q1", question="Q", now_ms=0)
    events = manager.on_error("llm down", now_ms=100)
    actions = _actions(events)
    assert TurnAction.CANCEL_LLM in actions
    assert TurnAction.CANCEL_TTS in actions
    assert TurnAction.FLUSH_PLAYBACK in actions
    assert TurnAction.FALLBACK_LINE in actions
    assert manager.state is TurnState.LISTENING


def test_actions_carry_turn_id_and_snapshot():
    manager = _manager()
    manager.start_turn(question_id="q1", question="Q", now_ms=0)
    events = manager.on_speech_start(now_ms=10)
    assert events[0].turn_id == 1
    snap = manager.snapshot()
    assert snap["state"] == "CANDIDATE_SPEAKING"
    assert snap["turn_id"] == 1


def test_silence_reprompt_then_wrapup():
    manager = _manager()
    manager.start_turn(question_id="q1", question="Q", now_ms=0)
    assert manager.on_silence(7000) == []
    assert _actions(manager.on_silence(8000)) == [TurnAction.SILENCE_REPROMPT]
    # last activity was reset at the reprompt; the next 8 s asks to wrap up
    assert manager.on_silence(15000) == []
    assert _actions(manager.on_silence(16000)) == [TurnAction.SILENCE_WRAPUP]
    # no further nags
    assert manager.on_silence(24000) == []


def test_barge_in_reopens_stt_for_the_interruption():
    manager = _manager()
    manager.start_turn(question_id="q1", question="Q", now_ms=0)
    manager.on_speech_start(now_ms=10)
    manager.on_speech_end(now_ms=100)
    manager.tick(now_ms=2700)
    manager.on_stt_final("my first answer", now_ms=2800)
    manager.on_tts_chunk(now_ms=2900)
    assert manager.state is TurnState.SPEAKING
    events = manager.on_speech_start(now_ms=3000)
    assert TurnAction.START_STT in _actions(events)
