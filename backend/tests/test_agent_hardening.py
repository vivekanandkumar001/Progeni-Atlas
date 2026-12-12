"""Phase 5 - hardening primitives: metrics, rate limit, redaction, origin."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_runtime.ratelimit import TokenBucket  # noqa: E402
from agent_runtime.redaction import redact  # noqa: E402
from agent_runtime.telemetry import CounterRegistry  # noqa: E402


def test_counter_registry_render_and_labels():
    registry = CounterRegistry()
    registry.inc("frames", 2, direction="in")
    registry.inc("frames", 1, direction="out")
    registry.gauge("active_connections", 3)
    text = registry.render()
    assert 'progeni_frames{direction="in"} 2' in text
    assert 'progeni_frames{direction="out"} 1' in text
    assert "progeni_active_connections 3" in text
    assert registry.value("frames", direction="in") == 2
    assert registry.value("unknown") == 0


def test_token_bucket_limits_and_refills():
    now = [0.0]
    bucket = TokenBucket(rate_per_sec=10, burst=5, clock=lambda: now[0])
    assert all(bucket.allow() for _ in range(5))
    assert bucket.allow() is False
    now[0] = 0.2  # 2 tokens refilled
    assert bucket.allow() is True
    assert bucket.allow() is True
    assert bucket.allow() is False


def test_redact_pii_and_secrets():
    text = (
        "candidate a@b.com token=abcdef123456 "
        "Authorization: Bearer abcdefgh12345 call +91 98765 43210"
    )
    out = redact(text)
    assert "a@b.com" not in out
    assert "abcdef123456" not in out
    assert "abcdefgh12345" not in out
    assert "98765" not in out
    assert redact("") == ""


def test_origin_allowlist(monkeypatch):
    from agent_runtime.main import _origin_allowed

    monkeypatch.delenv("AGENT_ALLOWED_ORIGINS", raising=False)
    assert _origin_allowed("http://localhost:3000") is True  # dev default

    monkeypatch.setenv("AGENT_ALLOWED_ORIGINS", "https://progeni.live, https://www.progeni.live")
    assert _origin_allowed("https://progeni.live") is True
    assert _origin_allowed("https://evil.example") is False
    assert _origin_allowed(None) is False
