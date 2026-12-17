"""A1: the session checkpoint must not be written once per audio frame."""
import asyncio
import os
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agent_runtime.main as agent_main  # noqa: E402
from agent_runtime import protocol as proto  # noqa: E402
from agent_runtime.auth import mint_audio_token  # noqa: E402
from agent_runtime.checkpoint import CheckpointPolicy  # noqa: E402
from agent_runtime.telemetry import METRICS  # noqa: E402

PCM = b"\x00\x01" * proto.FRAME_SAMPLES
SECRET = "checkpoint-test-secret"


def test_policy_writes_on_state_change_and_every_n_frames():
    policy = CheckpointPolicy(every_n_frames=25)
    decisions = [policy.should_checkpoint("LISTENING") for _ in range(50)]
    # First frame (initial state) and the 26th frame; never one per frame.
    assert sum(decisions) == 2
    assert decisions[0] is True and decisions[25] is True

    # A state change forces an immediate checkpoint and resets the counter.
    assert policy.should_checkpoint("SPEAKING") is True
    assert policy.should_checkpoint("SPEAKING") is False
    assert policy.should_checkpoint("LISTENING", force=True) is True


def test_no_mongo_checkpoint_per_audio_frame(monkeypatch):
    monkeypatch.setenv("AGENT_AUDIO_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("AGENT_ECHO", "true")
    monkeypatch.setattr(agent_main, "_mongo_db", lambda: None)

    with TestClient(agent_main.app) as client:
        services = agent_main.app.state.services
        calls = []
        original = services.event_log.checkpoint

        def counting_checkpoint(*args, **kwargs):
            calls.append(kwargs)
            return original(*args, **kwargs)

        monkeypatch.setattr(services.event_log, "checkpoint", counting_checkpoint)

        token, _ = mint_audio_token(SECRET, session_id="ck1", subject="u1")
        with client.websocket_connect(f"/ws/interview/ck1?token={token}") as ws:
            ws.receive_json()  # hello_ack
            ws.receive_json()  # state
            ws.receive_json()  # resume_token
            ws.receive_json()  # replay (session_connected)
            for seq in range(50):
                ws.send_bytes(proto.encode_audio_frame(proto.KIND_AUDIO_IN, seq, PCM))
                ws.receive_bytes()
                ws.receive_json()

        # 2 periodic checkpoints (after frame 0 and frame 25) for 50 frames; a
        # per-frame write would be 50. The disconnect checkpoint carries
        # last_ack_seq as well, so it is excluded here.
        periodic = [
            c.get("last_client_seq")
            for c in calls
            if "last_client_seq" in c and "last_ack_seq" not in c
        ]
        assert periodic == [0, 25], calls
        assert len(calls) == 4, calls  # connect + 2 periodic + disconnect


def test_event_loop_lag_monitor_records_metric():
    async def run():
        stop = asyncio.Event()
        task = asyncio.create_task(
            agent_main._monitor_event_loop_lag(stop, interval=0.01)
        )
        await asyncio.sleep(0.05)
        stop.set()
        await asyncio.wait_for(task, timeout=1)

    asyncio.run(run())
    snapshot = METRICS.snapshot()
    assert any("agent_event_loop_lag_ms" in key for key in snapshot["histograms"])
