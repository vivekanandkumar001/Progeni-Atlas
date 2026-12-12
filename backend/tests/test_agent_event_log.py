"""Phase 2 - append-only event log, checkpoint and resume-token rotation."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_runtime.event_log import EventLog  # noqa: E402


def test_append_is_monotonic_and_list_after_filters():
    log = EventLog()
    assert log.append("s1", "session_connected") == 1
    assert log.append("s1", "state", {"state": "QUESTION_READY"}) == 2
    assert log.append("s1", "ack", {"seq": 3}) == 3
    assert log.append("s2", "session_connected") == 1  # per-session seq

    events = log.list_after("s1", 1)
    assert [e["seq"] for e in events] == [2, 3]
    assert events[0]["type"] == "state"
    assert log.list_after("s1", 3) == []


def test_checkpoint_roundtrip():
    log = EventLog()
    log.checkpoint("s1", state="QUESTION_READY", turn_index=2, last_client_seq=5, last_ack_seq=4)
    saved = log.get_checkpoint("s1")
    assert saved["state"] == "QUESTION_READY"
    assert saved["turn_index"] == 2
    assert saved["last_client_seq"] == 5
    assert saved["last_ack_seq"] == 4


def test_resume_token_verify_and_single_use_rotation():
    log = EventLog()
    token = log.issue_resume_token("s1", ttl_seconds=3600)
    assert log.verify_resume_token("s1", token) is True
    assert log.verify_resume_token("s1", "wrong") is False
    assert log.verify_resume_token("other", token) is False

    rotated = log.rotate_resume_token("s1", token)
    assert rotated and rotated != token
    assert log.verify_resume_token("s1", token) is False  # old token consumed
    assert log.verify_resume_token("s1", rotated) is True


def test_resume_token_expiry():
    now = [1000.0]
    log = EventLog(clock=lambda: now[0])
    token = log.issue_resume_token("s1", ttl_seconds=10)
    now[0] = 1011.0
    assert log.verify_resume_token("s1", token) is False


def test_session_lease_single_owner_and_expiry():
    now = [1000.0]
    log = EventLog(clock=lambda: now[0])
    assert log.acquire_lease("s1", "pod-a", ttl_seconds=10) is True
    assert log.acquire_lease("s1", "pod-b", ttl_seconds=10) is False
    assert log.acquire_lease("s1", "pod-a", ttl_seconds=10) is True  # same owner renews
    now[0] = 1011.0
    assert log.acquire_lease("s1", "pod-b", ttl_seconds=10) is True  # expired
    log.release_lease("s1", "pod-b")
    assert log.acquire_lease("s1", "pod-a", ttl_seconds=10) is True


def test_lease_renew_requires_owner():
    now = [1000.0]
    log = EventLog(clock=lambda: now[0])
    assert log.acquire_lease("s1", "pod-a", ttl_seconds=10) is True
    assert log.renew_lease("s1", "pod-b", ttl_seconds=10) is False
    assert log.renew_lease("s1", "pod-a", ttl_seconds=10) is True
