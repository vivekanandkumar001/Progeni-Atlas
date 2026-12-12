"""Phase 2 - audio-token mint/verify and single-use replay protection."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_runtime.auth import (  # noqa: E402
    AudioTokenError,
    InMemoryReplayStore,
    mint_audio_token,
    verify_audio_token,
)

SECRET = "unit-test-secret"


def test_mint_and_verify():
    token, expires = mint_audio_token(SECRET, session_id="s1", subject="u1", ttl_seconds=60, now=1000)
    assert expires == 1060
    claims = verify_audio_token(SECRET, token, session_id="s1", now=1010)
    assert claims["sid"] == "s1"
    assert claims["sub"] == "u1"
    assert claims["jti"]


def test_verify_rejects_tamper_expiry_and_wrong_session():
    token, _ = mint_audio_token(SECRET, session_id="s1", subject="u1", now=1000)
    with pytest.raises(AudioTokenError) as exc:
        verify_audio_token(SECRET, token + "x", session_id="s1", now=1001)
    assert exc.value.code in ("MALFORMED", "BAD_SIGNATURE")
    payload, sig = token.split(".")
    with pytest.raises(AudioTokenError) as exc:
        verify_audio_token(SECRET, payload + "." + sig[:-2] + "AA", session_id="s1", now=1001)
    assert exc.value.code in ("BAD_SIGNATURE", "MALFORMED")
    with pytest.raises(AudioTokenError) as exc:
        verify_audio_token(SECRET, token, session_id="s1", now=1061)
    assert exc.value.code == "EXPIRED"
    with pytest.raises(AudioTokenError) as exc:
        verify_audio_token(SECRET, token, session_id="other", now=1001)
    assert exc.value.code == "WRONG_SESSION"
    with pytest.raises(AudioTokenError) as exc:
        verify_audio_token("wrong-secret", token, session_id="s1", now=1001)
    assert exc.value.code == "BAD_SIGNATURE"


def test_empty_secret_is_rejected():
    with pytest.raises(AudioTokenError):
        mint_audio_token("", session_id="s1", subject="u1")
    token, _ = mint_audio_token(SECRET, session_id="s1", subject="u1")
    with pytest.raises(AudioTokenError):
        verify_audio_token("", token, session_id="s1")


def test_replay_store_single_use():
    store = InMemoryReplayStore()
    assert store.consume("jti-1", 9999999999) is True
    assert store.consume("jti-1", 9999999999) is False
    assert store.consume("jti-2", 9999999999) is True
