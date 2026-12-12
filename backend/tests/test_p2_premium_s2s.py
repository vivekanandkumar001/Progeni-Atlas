"""P2 premium speech-to-speech: entitlement gate, hard cap, metering, adapter."""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_runtime.s2s import (  # noqa: E402
    FakeS2SAdapter,
    S2SConfig,
    S2SMeter,
    config_from_env,
)


def test_entitlement_gate_is_fail_closed():
    assert S2SMeter(S2SConfig(enabled=False)).can_start(org_entitled=True) == (False, "disabled")
    assert S2SMeter(S2SConfig(enabled=True)).can_start(org_entitled=False) == (False, "not_entitled")
    assert S2SMeter(S2SConfig(enabled=True)).can_start(org_entitled=True) == (True, "ok")


def test_session_cap_stops_overspend_and_prices_usage():
    meter = S2SMeter(
        S2SConfig(enabled=True, usd_per_minute=0.10, max_minutes_per_session=0.02),
        usd_to_inr=92.5,
    )
    assert meter.add_audio_ms(1000) is True
    assert meter.add_audio_ms(500) is False  # cap hit -> caller falls back
    assert meter.used_minutes == 0.02
    assert meter.cost_inr() == 0.185  # 0.02 min * $0.10 * 92.5
    assert meter.snapshot()["session_cap_minutes"] == 0.02


def test_org_cap_stops_overspend():
    meter = S2SMeter(
        S2SConfig(enabled=True, max_minutes_per_session=10, max_minutes_per_org_month=0.01),
        org_used_minutes=0.005,
    )
    assert meter.add_audio_ms(400) is False  # 0.00667 min > remaining 0.005
    assert meter.org_used_minutes == 0.01
    assert meter.used_minutes == 0.0  # nothing billed for the rejected chunk


def test_fake_adapter_streams_and_cancels():
    async def run():
        adapter = FakeS2SAdapter()
        events = [event async for event in adapter.stream(b"1234")]
        assert adapter.bytes_sent == 4
        assert [event["type"] for event in events] == ["audio_out", "transcript"]
        await adapter.cancel()
        assert adapter.cancelled is True

    asyncio.run(run())


def test_config_from_env_defaults_off(monkeypatch):
    monkeypatch.delenv("AGENT_S2S_ENABLED", raising=False)
    assert config_from_env().enabled is False
    monkeypatch.setenv("AGENT_S2S_ENABLED", "true")
    monkeypatch.setenv("AGENT_S2S_MAX_MINUTES", "5")
    cfg = config_from_env()
    assert cfg.enabled is True
    assert cfg.max_minutes_per_session == 5.0
