"""B2: a refreshed client continues the mic seq instead of restarting at 0."""
import os
import sys

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agent_runtime.main as agent_main  # noqa: E402
from agent_runtime import protocol as proto  # noqa: E402
from agent_runtime.auth import mint_audio_token  # noqa: E402

SECRET = "mic-seq-test-secret"
PCM = b"\x00\x01" * proto.FRAME_SAMPLES


def _url(session_id: str, token: str, *, resume: str | None = None, last_ack: int = 0) -> str:
    url = f"/ws/interview/{session_id}?token={token}&last_ack={last_ack}"
    if resume:
        url += f"&resume={resume}"
    return url


def test_refresh_aligned_to_next_expected_still_accepts_audio(monkeypatch):
    monkeypatch.setenv("AGENT_AUDIO_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("AGENT_ECHO", "false")
    monkeypatch.setattr(agent_main, "_mongo_db", lambda: None)

    with TestClient(agent_main.app) as client:
        token, _ = mint_audio_token(SECRET, session_id="mic1", subject="u1")
        with client.websocket_connect(_url("mic1", token)) as ws:
            assert ws.receive_json()["type"] == "hello_ack"
            ws.receive_json()  # state
            resume_token = ws.receive_json()["resume_token"]
            ws.receive_json()  # replay
            for seq in range(5):
                ws.send_bytes(proto.encode_audio_frame(proto.KIND_AUDIO_IN, seq, PCM))
                ack = ws.receive_json()
                assert ack["seq"] == seq and ack["duplicates"] == 0

        # Refresh: new connection, resumed session, server tells where to continue.
        token2, _ = mint_audio_token(SECRET, session_id="mic1", subject="u1")
        with client.websocket_connect(_url("mic1", token2, resume=resume_token)) as ws:
            hello = ws.receive_json()
            assert hello["type"] == "hello_ack"
            assert hello["next_expected"] == 5
            ws.receive_json()  # state
            ws.receive_json()  # rotated resume token
            for _ in range(3):
                ws.receive_json()  # connected / disconnected / resumed replay

            # Continue at the aligned seq: accepted, not a duplicate.
            ws.send_bytes(proto.encode_audio_frame(proto.KIND_AUDIO_IN, 5, PCM))
            ack = ws.receive_json()
            assert ack["seq"] == 5 and ack["duplicates"] == 0

            # Restarting at 0 is rejected as a duplicate (the old failure mode).
            ws.send_bytes(proto.encode_audio_frame(proto.KIND_AUDIO_IN, 0, PCM))
            ack = ws.receive_json()
            assert ack["duplicates"] == 1
