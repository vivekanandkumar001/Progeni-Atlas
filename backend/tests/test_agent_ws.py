"""Phase 2 - WebSocket integration for the agent skeleton.

Uses FastAPI's TestClient (in-process ASGI transport). No real Mongo or
network: the runtime falls back to its in-memory stores.
"""
import os
import sys

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import agent_runtime.main as agent_main  # noqa: E402
from agent_runtime import protocol as proto  # noqa: E402
from agent_runtime.auth import mint_audio_token  # noqa: E402

SECRET = "ws-test-secret"
PCM = b"\x00\x01" * proto.FRAME_SAMPLES


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("AGENT_AUDIO_TOKEN_SECRET", SECRET)
    monkeypatch.setenv("AGENT_ECHO", "true")
    monkeypatch.setattr(agent_main, "_mongo_db", lambda: None)
    with TestClient(agent_main.app) as test_client:
        yield test_client


def _token(session_id="s1", subject="u1"):
    token, _ = mint_audio_token(SECRET, session_id=session_id, subject=subject)
    return token


def _open(client, session_id="s1", **params):
    query = "&".join(f"{key}={value}" for key, value in params.items())
    url = f"/ws/interview/{session_id}?token={_token(session_id)}"
    if query:
        url += f"&{query}"
    return client.websocket_connect(url)


def _handshake(ws, replay=1):
    hello = ws.receive_json()
    assert hello["type"] == "hello_ack"
    state = ws.receive_json()
    assert state["type"] == "state"
    resume = ws.receive_json()
    assert resume["type"] == "resume_token"
    for _ in range(replay):
        assert ws.receive_json()["type"] == "replay"
    return hello, resume["resume_token"]


def test_echo_roundtrip_and_duplicate_drop(client):
    with _open(client) as ws:
        _handshake(ws)

        ws.send_bytes(proto.encode_audio_frame(proto.KIND_AUDIO_IN, 0, PCM))
        echoed = ws.receive_bytes()
        frame = proto.decode_audio_frame(echoed)
        assert frame.kind == proto.KIND_AUDIO_OUT
        assert frame.pcm == PCM
        ack = ws.receive_json()
        assert ack == {"type": "ack", "seq": 0, "duplicates": 0, "gaps": 0}

        # Same seq again: dropped, acked, no second echo.
        ws.send_bytes(proto.encode_audio_frame(proto.KIND_AUDIO_IN, 0, PCM))
        ack = ws.receive_json()
        assert ack["seq"] == 0
        assert ack["duplicates"] == 1


def test_reconnect_resumes_session(client):
    with _open(client) as ws:
        _, resume_token = _handshake(ws)
        ws.send_bytes(proto.encode_audio_frame(proto.KIND_AUDIO_IN, 0, PCM))
        ws.receive_bytes()
        ws.receive_json()

    with _open(client, resume=resume_token, last_ack=0) as ws:
        hello = ws.receive_json()
        assert hello["type"] == "hello_ack"
        assert hello["resumed"] is True
        assert hello["session_id"] == "s1"
        state = ws.receive_json()
        assert state["type"] == "state"
        rotated = ws.receive_json()
        assert rotated["type"] == "resume_token"
        assert rotated["resume_token"] != resume_token


def test_second_connection_is_rejected_while_active(client):
    with _open(client) as first:
        _handshake(first)
        with _open(client) as second:
            error = second.receive_json()
            assert error["type"] == "error"
            assert error["code"] == "SESSION_BUSY"


def test_missing_or_invalid_token_is_denied(client):
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/interview/s1"):
            pass
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/ws/interview/s1?token=not-a-token"):
            pass


def test_token_is_single_use(client):
    token = _token()
    with client.websocket_connect(f"/ws/interview/s1?token={token}") as ws:
        _handshake(ws)
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect(f"/ws/interview/s1?token={token}"):
            pass


def test_proctoring_control_message_is_routed(client):
    with _open(client) as ws:
        _handshake(ws)
        ws.send_json({"type": "proctoring_event", "event_type": "tab_switch", "ts_ms": 1000})
        decision = ws.receive_json()
        assert decision["type"] == "proctoring_decision"
        assert decision["action"] == "ignore"
        assert decision["event_type"] == "tab_switch"
