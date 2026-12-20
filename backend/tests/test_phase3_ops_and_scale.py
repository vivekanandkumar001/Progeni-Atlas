"""Phase 3 tests: boto3/miniaudio pins, persistent TTS decoder, presign finalize, $facet overview, quota TTL cache, DNS-pinned webhooks, JSON logging."""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import jwt
import pytest
from flask import Flask

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("TESTING", "1")

from tests.test_phase1_security_and_billing import _FakeDB, _mint_jwt


def test_requirements_pins_boto3_and_miniaudio():
    reqs = (BACKEND_DIR / "requirements.txt").read_text(encoding="utf-8")
    assert "boto3==1.35.99" in reqs
    assert "miniaudio==1.61" in reqs


def test_persistent_ffmpeg_decoder_reuses_single_subprocess():
    from agent_runtime.tts import PersistentFFmpegDecoder

    ff = shutil.which("ffmpeg")
    if not ff:
        pytest.skip("ffmpeg binary unavailable")

    mp3 = subprocess.run(
        [
            ff, "-hide_banner", "-loglevel", "error",
            "-f", "s16le", "-ar", "24000", "-ac", "1", "-i", "pipe:0",
            "-f", "mp3", "-write_xing", "0", "-id3v2_version", "0", "-b:a", "48k",
            "pipe:1",
        ],
        input=b"\x00" * 24000,
        capture_output=True,
        check=True,
    ).stdout

    decoder = PersistentFFmpegDecoder(ff)
    try:
        for _ in range(3):
            pcm = decoder.decode(mp3)
            assert len(pcm) > 0
        assert decoder.spawn_count == 1
    finally:
        decoder.close()


def test_recording_finalize_accepts_direct_presigned_storage_key(monkeypatch):
    import app.services.recording_service as rec_svc
    from app.services.object_store import S3ObjectStore

    class _FakeS3:
        def generate_presigned_url(self, op, Params, ExpiresIn):
            return f"https://r2.example.com/{Params['Bucket']}/{Params['Key']}?op={op}"

    store = S3ObjectStore("rec-bkt", client=_FakeS3())
    db = _FakeDB()
    db.interview_sessions.insert_one({"id": "sess-direct-1", "session_id": "sess-direct-1"})
    monkeypatch.setattr(rec_svc, "_object_store", lambda: store)
    monkeypatch.setattr("core.db.get_mongo_db", lambda: db)

    res = rec_svc.finalize_recording(
        "sess-direct-1",
        duration_seconds=45,
        storage_key="recordings/sess-direct-1.webm",
    )
    assert res["success"] is True
    assert res["storage"] == "s3"
    assert "https://r2.example.com/rec-bkt/recordings/sess-direct-1.webm" in res["playbackUrl"]

    bad = rec_svc.finalize_recording("sess-direct-1", storage_key="recordings/other.webm")
    assert bad["success"] is False


def test_super_admin_overview_uses_facet_pipelines_and_correct_counts(monkeypatch):
    import core.security as sec
    import routes.super_admin.overview as sa_overview

    db = _FakeDB()
    db.users.insert_one({"id": "sa-1", "email": "sa@progeni.live", "role": "super_admin", "status": "active"})
    monkeypatch.setattr(sec, "get_mongo_db", lambda: db)

    facet_stages_seen: list[str] = []

    class _AggCol:
        def __init__(self, rows):
            self._rows = rows

        def aggregate(self, pipeline):
            facet_stages_seen.extend(list(stage.keys())[0] for stage in pipeline)
            return self._rows

    agg_db = SimpleNamespace(
        organizations=_AggCol([{"items": [{"id": "org-1", "name": "Acme"}], "count": [{"total": 1}]}]),
        users=_AggCol([{
            "totals": [{"_id": "candidate", "count": 4}, {"_id": "recruiter", "count": 2}],
            "by_org_candidates": [{"_id": "org-1", "count": 3}],
        }]),
        interview_sessions=_AggCol([{
            "totals": [{"_id": None, "total": 5, "completed": 4}],
            "by_org": [{"_id": "org-1", "total": 5, "completed": 4}],
        }]),
    )
    monkeypatch.setattr(sa_overview, "get_mongo_db", lambda: agg_db)
    monkeypatch.setattr(sa_overview, "check_mongo_connection", lambda: {"status": "connected"})

    app = Flask(__name__)
    app.register_blueprint(sa_overview.super_admin_bp)
    client = app.test_client()
    tok = _mint_jwt("sa-1", "sa@progeni.live", "super_admin")

    res = client.get("/api/super-admin/overview", headers={"Authorization": f"Bearer {tok}"})
    assert res.status_code == 200
    body = res.get_json()
    assert "$facet" in facet_stages_seen
    assert body["stats"] == {
        "organizations": 1,
        "candidates": 4,
        "recruiters": 2,
        "interviews": 5,
        "completedInterviews": 4,
    }
    assert body["organizations"][0]["completionRate"] == 80.0


def test_demo_quota_uses_short_ttl_cache_and_invalidates(monkeypatch):
    import core.wallet as wallet

    wallet.invalidate_demo_quota_cache()
    calls = {"count": 0}

    class _Sessions:
        def count_documents(self, query):
            calls["count"] += 1
            return 1

    class _Col:
        def __init__(self, doc=None):
            self._doc = doc

        def find_one(self, query):
            return self._doc

    db = SimpleNamespace(
        platform_settings=_Col({"key": "entitlement_policy", "is_free_quotas_enabled": True, "default_free_demo_count": 2}),
        organizations=_Col(None),
        interview_sessions=_Sessions(),
    )
    monkeypatch.setattr(wallet, "get_mongo_db", lambda: db)
    monkeypatch.setenv("DEMO_QUOTA_CACHE_TTL_SEC", "15")

    user = {"id": "u-quota-1", "email": "q@example.com"}
    q1 = wallet.get_demo_quota(user)
    q2 = wallet.get_demo_quota(user)
    assert q1["completed"] == 1
    assert q2["remaining"] == 1
    assert calls["count"] == 1  # second call served from short-TTL cache

    wallet.invalidate_demo_quota_cache(user_id="u-quota-1", email="q@example.com")
    wallet.get_demo_quota(user)
    assert calls["count"] == 2


def test_outbound_webhook_pins_resolved_ip_and_blocks_private_targets():
    from core.url_safety import UnsafeUrlError, resolve_pinned_outbound_target, safe_outbound_post

    # Public resolver -> pins resolved IP + preserves Host header and SNI hostname
    def _pub_resolver(host, port, type=None):
        return [(2, 1, 6, "", ("93.184.216.34", port))]

    url, ip, host, port = resolve_pinned_outbound_target(
        "https://hooks.example.com/callback", resolver=_pub_resolver
    )
    assert url == "https://hooks.example.com/callback"
    assert ip == "93.184.216.34"
    assert host == "hooks.example.com"
    assert port == 443

    captured: dict = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["host_header"] = request.headers.get("Host")
        captured["sni"] = request.extensions.get("sni_hostname")
        return httpx.Response(200, json={"ok": True})

    resp = safe_outbound_post(
        "https://hooks.example.com/callback",
        json_body={"ping": True},
        resolver=_pub_resolver,
        transport=httpx.MockTransport(_handler),
    )
    assert resp.status_code == 200
    assert captured["url"].startswith("https://93.184.216.34/callback")
    assert captured["host_header"] == "hooks.example.com"
    assert captured["sni"] == "hooks.example.com"

    # Private / metadata IP resolver -> fails closed before connecting
    def _priv_resolver(host, port, type=None):
        return [(2, 1, 6, "", ("169.254.169.254", port))]

    with pytest.raises(UnsafeUrlError):
        safe_outbound_post("https://rebind.example.com/hook", json_body={}, resolver=_priv_resolver)


def test_json_logging_formatter_outputs_structured_json():
    from core.json_logging import JsonLogFormatter

    fmt = JsonLogFormatter("agent")
    rec = logging.LogRecord(
        name="progeni_atlas.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="turn committed",
        args=(),
        exc_info=None,
    )
    rec.session_id = "sess-99"
    parsed = json.loads(fmt.format(rec))
    assert parsed["service"] == "agent"
    assert parsed["level"] == "INFO"
    assert parsed["msg"] == "turn committed"
    assert parsed["session_id"] == "sess-99"
    assert "ts" in parsed
