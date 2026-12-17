"""B8: resume replays from the playback ack and reports what was lost."""
from agent_runtime.event_log import EventLog
from agent_runtime.session import InterviewAgent


def _agent() -> InterviewAgent:
    return InterviewAgent("sess-audio", EventLog())


def _emit_frames(agent: InterviewAgent, count: int) -> None:
    for _ in range(count):
        agent._voice_emit({"type": "audio_out", "pcm": b"\x00\x01", "utterance_id": 1})


def test_replay_from_playback_ack_and_report_lost_frames():
    agent = _agent()
    _emit_frames(agent, 5)

    assert len(agent.replay_outbound_after(0)) == 5
    assert agent.audio_replay_status(0) == {
        "replayed": 5, "lost": 0, "from_seq": 1, "out_seq": 5,
    }

    # Overflow the bounded ring: older unplayed frames can no longer be replayed.
    _emit_frames(agent, InterviewAgent.OUTBOUND_RING + 10)
    status = agent.audio_replay_status(0)
    assert status["replayed"] == InterviewAgent.OUTBOUND_RING
    assert status["lost"] == 15
    assert status["out_seq"] == InterviewAgent.OUTBOUND_RING + 15

    # A recent playback ack needs no replay.
    latest = agent.audio_replay_status(agent.out_seq)
    assert latest["replayed"] == 0 and latest["lost"] == 0
