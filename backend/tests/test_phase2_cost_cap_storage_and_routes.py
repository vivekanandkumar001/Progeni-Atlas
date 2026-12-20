"""Offline unit and route tests verifying Phase 2 architecture, cost-cap, storage, and ATS scope."""
from __future__ import annotations

import asyncio
import importlib
import io
import json
import os
import sys
import threading
import uuid
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import jwt
import pytest
from flask import Flask

BACKEND_DIR = Path(__file__).resolve().parent.parent
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

os.environ.setdefault("APP_ENV", "test")
os.environ.setdefault("TESTING", "1")

from tests.test_phase1_security_and_billing import _FakeDB, _mint_jwt


# ---------------------------------------------------------------------------
# 1. Canonical /room-agent, Legacy /room retirement, s2s removal
# ---------------------------------------------------------------------------

def test_canonical_room_agent_links_and_legacy_room_retired(monkeypatch):
    import core.security as sec
    import core.wallet as wallet
    import app.interview.routes as iv_routes
    import app.interview.media_routes as media_routes
    from app.interview.session_helpers import _voice_agent_enabled, legacy_room_enabled

    monkeypatch.delenv("LEGACY_INTERVIEW_ROOM_ENABLED", raising=False)
    assert legacy_room_enabled() is False
    assert _voice_agent_enabled("sess-1", {}, "real") is True
    assert _voice_agent_enabled("sess-1", {"config": {"voice_agent": False}}, "practice") is False

    # s2s.py must be deleted
    assert not (BACKEND_DIR / "agent_runtime" / "s2s.py").exists()
    with pytest.raises(ModuleNotFoundError):
        importlib.import_module("agent_runtime.s2s")

    db = _FakeDB()
    db.users.insert_one({"id": "cand-1", "email": "cand@example.com", "role": "candidate", "status": "active"})
    db.interview_sessions.insert_one({
        "id": "sess-canon-1",
        "session_id": "sess-canon-1",
        "candidate_id": "cand-1",
        "status": "scheduled",
        "state": "CREATED",
        "mode": "real",
    })
    monkeypatch.setattr(sec, "get_mongo_db", lambda: db)
    monkeypatch.setattr(iv_routes, "get_mongo_db", lambda: db)
    monkeypatch.setattr(media_routes, "get_mongo_db", lambda: db)
    monkeypatch.setattr(wallet, "get_mongo_db", lambda: db)

    app = Flask(__name__)
    app.register_blueprint(iv_routes.interview_bp)
    client = app.test_client()
    tok = _mint_jwt("cand-1", "cand@example.com", "candidate")
    headers = {"Authorization": f"Bearer {tok}"}

    chk = client.post("/api/v1/interview-sessions/sess-canon-1/lobby-check", headers=headers, json={})
    assert chk.status_code == 200
    assert chk.get_json()["roomUrl"] == "/candidate/interview/sess-canon-1/room-agent"

    chin = client.post(
        "/api/v1/interview-sessions/sess-canon-1/lobby-checkin",
        headers=headers,
        json={"consentGiven": True, "hardwareDiagnostic": {}},
    )
    assert chin.status_code == 200
    assert chin.get_json()["targetUrl"] == "/candidate/interview/sess-canon-1/room-agent"

    # Legacy turn-based routes fail with 410 Gone redirecting to /room-agent
    for path in (
        "/api/interview/sess-canon-1/answer",
        "/api/interview/sess-canon-1/retry",
        "/api/interview/sess-canon-1/question-timeout",
        "/api/interview/sess-canon-1/speak",
        "/api/interview/sess-canon-1/speak/stream",
    ):
        res = client.post(path, headers=headers, json={"text": "hello", "answer": "ok"})
        assert res.status_code == 410
        assert res.get_json()["error_code"] == "LEGACY_ROOM_RETIRED"
        assert res.get_json()["targetUrl"] == "/candidate/interview/sess-canon-1/room-agent"


# ---------------------------------------------------------------------------
# 2. Cost-cap pipeline: SharedTTSCache, VAD gating, hotwords, Gemini cache, timers
# ---------------------------------------------------------------------------

def test_agent_defaults_shared_tts_cache_keying_and_hotwords(monkeypatch):
    from agent_runtime.config import load_config
    from agent_runtime.stt import build_stt_hotwords
    from agent_runtime.tts import CachedTTSAdapter, EdgeTTSAdapter, SharedTTSCache

    for k in ("AGENT_SESSION_BUDGET_INR", "AGENT_WRAPUP_SECONDS", "AGENT_HARD_DISCONNECT_SECONDS"):
        monkeypatch.delenv(k, raising=False)
    cfg = load_config()
    assert cfg.session_budget_inr == 3.50
    assert cfg.wrapup_seconds == 600.0
    assert cfg.hard_disconnect_seconds == 630.0
    assert cfg.vad_engine == "silero"

    hotwords = build_stt_hotwords({
        "job_title": "Staff Backend Engineer",
        "resume_skills": ["FastAPI", "MongoDB", "LiveKit"],
        "expected_concepts": ["Consistent Hashing", "MongoDB"],
    })
    assert "Staff Backend Engineer" in hotwords
    assert "FastAPI" in hotwords
    assert hotwords.count("MongoDB") == 1

    class _DummyTTS:
        name = "edge"
        last_provider = "edge"

        def __init__(self, voice: str):
            self._voice = voice
            self._language = "en"
            self.calls = 0

        @property
        def current_voice(self) -> str:
            return self._voice

        @property
        def current_language(self) -> str:
            return self._language

        def set_language(self, language: str) -> None:
            self._language = language
            if language == "hi":
                self._voice = "hi-IN-SwaraNeural"
            else:
                self._voice = "en-US-AvaNeural"

        async def stream(self, text: str, *, cancel: asyncio.Event):
            self.calls += 1
            yield (b"\x01\x00" * 320)

    async def _run():
        shared_store = SharedTTSCache()
        inner_a = _DummyTTS("en-US-AvaNeural")
        inner_b = _DummyTTS("en-US-AvaNeural")
        cache_a = CachedTTSAdapter(inner_a, cache_store=shared_store)
        cache_b = CachedTTSAdapter(inner_b, cache_store=shared_store)
        cancel = asyncio.Event()

        # Session A synthesizes English "Hello"
        _ = [c async for c in cache_a.stream("Hello", cancel=cancel)]
        assert inner_a.calls == 1

        # Session B hits shared process-wide cache for exact same (voice, language, sha1)
        _ = [c async for c in cache_b.stream("Hello", cancel=cancel)]
        assert inner_b.calls == 0
        assert shared_store.hits == 1

        # Switching language/voice changes key -> must NOT return English cache entry
        cache_b.set_language("hi")
        _ = [c async for c in cache_b.stream("Hello", cancel=cancel)]
        assert inner_b.calls == 1

    asyncio.run(_run())


def test_voice_loop_strict_vad_silence_gating_budget_and_gemini_cache():
    from agent_runtime.llm import GeminiStreamingLLM
    from agent_runtime.voice_loop import VoiceLoop

    class _FakeVad:
        engine = "silero"

        def __init__(self):
            self.in_speech = False

        def process(self, pcm: bytes, ts_ms: int):
            return None

        def reset(self):
            self.in_speech = False

    class _FakeSTTStream:
        provider = "groq"

        def __init__(self):
            self.frames = []

        async def send(self, pcm: bytes):
            self.frames.append(pcm)

        async def finish(self):
            return "hello", "groq"

        async def cancel(self):
            pass

    class _FakeSTTService:
        def __init__(self, stream):
            self._stream = stream
            self.prompts = []

        async def open(self, on_partial=None, language="en", *, prompt=None):
            self.prompts.append(prompt)
            return self._stream

    class _DummyResp:
        def __init__(self, status_code: int, data: dict):
            self.status_code = status_code
            self._data = data

        def json(self):
            return self._data

    class _DummyHTTP:
        async def post(self, url, json=None):
            return _DummyResp(200, {"name": "cachedContents/ctx-123"})

    async def _run():
        vad = _FakeVad()
        stt_stream = _FakeSTTStream()
        stt_service = _FakeSTTService(stt_stream)
        events = []
        loop = VoiceLoop(
            vad=vad,
            stt_service=stt_service,
            llm=GeminiStreamingLLM("key", enable_context_cache=True),
            tts=SimpleNamespace(stream=lambda *a, **kw: None),
            session_budget_inr=3.50,
        )
        loop.set_emit(events.append)

        # Simulate active listening state with silence followed by speech
        await loop._handle(loop._turn.start_turn(question_id="q-1", question="Explain caching", now_ms=100))
        await loop._handle(loop._turn.on_speech_start(200))
        vad.in_speech = False  # silence -> must NOT stream to STT!
        await loop.on_audio(b"\x00" * 640, 220)
        assert len(stt_stream.frames) == 0

        vad.in_speech = True   # voiced -> MUST stream to STT!
        await loop.on_audio(b"\x10\x00" * 320, 240)
        assert len(stt_stream.frames) == 1

        # Cost ceiling enforcement at 3.50 INR emits budget_capped event
        loop._accumulate_cost(3.55)
        assert loop._budget_exhausted is True
        assert any(ev.get("type") == "budget_capped" for ev in events)

        # Gemini context caching creates cachedContent for long system instruction
        llm = GeminiStreamingLLM("key", client=_DummyHTTP(), enable_context_cache=True)
        cached_name = await llm._ensure_cached_content("S" * 4500)
        assert cached_name == "cachedContents/ctx-123"
        body = llm._body("S" * 4500, "hi", 300, cached_content=cached_name)
        assert body["cachedContent"] == "cachedContents/ctx-123"
        assert "system_instruction" not in body

    asyncio.run(_run())


def test_session_deadline_watcher_emits_wrapup_and_hard_disconnect(monkeypatch):
    import agent_runtime.main as agent_main
    from agent_runtime.config import load_config

    class _FakeWS:
        def __init__(self):
            self.sent: list[dict] = []
            self.closed_codes: list[int] = []

        async def send_text(self, raw: str):
            self.sent.append(json.loads(raw))

        async def close(self, code: int = 1000):
            self.closed_codes.append(code)

    ended_sessions: list[str] = []

    async def _fake_end(sid: str):
        ended_sessions.append(sid)

    monkeypatch.setattr(agent_main, "_notify_backend_session_end", _fake_end)

    async def _run():
        ws = _FakeWS()
        cfg = replace(load_config(), wrapup_seconds=0.02, hard_disconnect_seconds=0.06)
        stop = asyncio.Event()
        announced: list[str] = []
        agent = SimpleNamespace(_voice_loop=SimpleNamespace(announce=announced.append))
        await agent_main._session_deadline_watcher(ws, "sess-timer-1", agent, cfg, stop)
        types = [msg["type"] for msg in ws.sent]
        assert types == ["session_wrapup", "session_terminated"]
        assert ws.closed_codes == [agent_main.WS_CLOSE_TIME_LIMIT]
        assert ended_sessions == ["sess-timer-1"]
        assert len(announced) == 1

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# 3. Presigned R2/S3 ObjectStore for Resumes & Recordings (zero RAM buffering)
# ---------------------------------------------------------------------------

def test_presigned_r2_object_store_for_resumes_and_recordings(monkeypatch, tmp_path):
    import core.security as sec
    import routes.candidate.resume_skills as rs
    import routes.candidate.dashboard_profile as dp
    import app.services.recording_service as rec_svc
    import app.interview.media_routes as media_routes
    from app.services.object_store import S3ObjectStore

    class _FakeS3Client:
        def __init__(self):
            self.objects: dict[tuple[str, str], bytes] = {}

        def put_object(self, Bucket, Key, Body, ContentType=None):
            self.objects[(Bucket, Key)] = Body

        def get_object(self, Bucket, Key):
            raise AssertionError("Flask must NOT call S3 get_object when returning presigned URLs!")

        def delete_object(self, Bucket, Key):
            self.objects.pop((Bucket, Key), None)

        def generate_presigned_url(self, op, Params, ExpiresIn):
            return f"https://r2.example.com/{Params['Bucket']}/{Params['Key']}?op={op}&exp={ExpiresIn}"

    fake_s3 = _FakeS3Client()
    res_store = S3ObjectStore("resumes-bucket", client=fake_s3, prefix="resumes")
    rec_store = S3ObjectStore("rec-bucket", client=fake_s3, prefix="")

    db = _FakeDB()
    db.users.insert_one({"id": "cand-r2", "email": "r2@example.com", "role": "candidate", "status": "active"})
    db.interview_sessions.insert_one({
        "id": "sess-rec-r2",
        "session_id": "sess-rec-r2",
        "candidate_id": "cand-r2",
        "status": "completed",
    })
    monkeypatch.setattr(sec, "get_mongo_db", lambda: db)
    monkeypatch.setattr(rs, "get_mongo_db", lambda: db)
    monkeypatch.setattr(dp, "get_mongo_db", lambda: db)
    monkeypatch.setattr(media_routes, "get_mongo_db", lambda: db)
    monkeypatch.setattr(rs, "_rate_allow", lambda *a, **kw: True)
    monkeypatch.setattr(rs, "resume_store_from_env", lambda *a, **kw: res_store)
    monkeypatch.setattr(dp, "resume_store_from_env", lambda *a, **kw: res_store)
    monkeypatch.setattr(rec_svc, "_object_store", lambda: rec_store)
    monkeypatch.setattr(rec_svc, "RECORDINGS_DIR", str(tmp_path))

    app = Flask(__name__)
    app.register_blueprint(rs.candidate_bp)
    app.register_blueprint(media_routes.interview_bp)
    client = app.test_client()
    tok = _mint_jwt("cand-r2", "r2@example.com", "candidate")
    headers = {"Authorization": f"Bearer {tok}"}

    # 1. Presigned PUT URL for candidate resume
    pre = client.post("/api/candidate/resume/presign", headers=headers, json={"fileName": "cv.pdf"})
    assert pre.status_code == 200
    pre_json = pre.get_json()
    assert pre_json["mode"] == "presigned_put"
    assert "op=put_object" in pre_json["uploadUrl"]

    # 2. Multipart upload stores in ObjectStore + download redirects 302 to presigned R2 URL
    up = client.post(
        "/api/candidate/resume",
        headers=headers,
        data={"file": (io.BytesIO(b"%PDF-1.7\nhello"), "cv.pdf")},
        content_type="multipart/form-data",
    )
    assert up.status_code == 200
    resume_id = up.get_json()["resume"]["id"]
    assert up.get_json()["resume"]["storage"] == "s3"

    dl = client.get(f"/api/candidate/resume/{resume_id}/file", headers=headers)
    assert dl.status_code == 302
    assert dl.headers["Location"].startswith("https://r2.example.com/resumes-bucket/resumes/cand-r2/")

    # 3. Recording finalization uploads to R2, removes local buffer, stream redirects 302 without store.get()
    part_dir = tmp_path / "sess-rec-r2_parts"
    part_dir.mkdir(parents=True)
    (part_dir / "part_00000.webm").write_bytes(b"WEBM-DATA")
    fin = client.post(
        "/api/interview/sess-rec-r2/recording/finalize",
        headers=headers,
        json={"durationSeconds": 12},
    )
    assert fin.status_code == 200
    assert fin.get_json()["storage"] == "s3"
    assert not (tmp_path / "sess-rec-r2.webm").exists()

    stream = client.get("/api/interview/sess-rec-r2/recording/stream", headers=headers)
    assert stream.status_code == 302
    assert "https://r2.example.com/rec-bucket/recordings/sess-rec-r2.webm" in stream.headers["Location"]

    meta = client.get("/api/v1/interview-sessions/sess-rec-r2/recording", headers=headers)
    assert meta.status_code == 200
    assert "https://r2.example.com/rec-bucket/recordings/sess-rec-r2.webm" in meta.get_json()["playbackUrl"]


# ---------------------------------------------------------------------------
# 4. Stateless Web Workers, Worker Scheduler, & Inbound ATS 501 Disabled
# ---------------------------------------------------------------------------

def test_factory_stateless_worker_lease_and_ats_webhooks_disabled(monkeypatch):
    import app.factory as factory
    from app.interview.worker import acquire_aptitude_lease
    import routes.recruiter.ats_integrations as ats

    # 1. Flask web factory must NOT spawn aptitude-daily-gen thread
    before = {t.name for t in threading.enumerate()}
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("SKIP_DB_INIT", "1")
    factory.create_app(init_db=False, start_scheduler=False)
    after = {t.name for t in threading.enumerate()}
    assert "aptitude-daily-gen" not in (after - before)

    # 2. Worker atomic Mongo lease grants exactly one worker per TTL window
    db = _FakeDB()
    assert acquire_aptitude_lease(db, "worker-1", ttl_seconds=600) is True
    assert acquire_aptitude_lease(db, "worker-2", ttl_seconds=600) is False
    assert acquire_aptitude_lease(db, "worker-1", ttl_seconds=600) is True

    # 3. Inbound ATS webhooks return 501 Not Implemented / Beta Disabled
    app = Flask(__name__)
    app.register_blueprint(ats.recruiter_bp)
    client = app.test_client()
    for path in (
        "/api/integrations/greenhouse/webhook",
        "/api/integrations/workday/webhook",
        "/api/integrations/lever/webhook",
    ):
        for method in (client.get, client.post):
            res = method(path)
            assert res.status_code == 501
            assert res.get_json()["error_code"] == "NOT_IMPLEMENTED"
            assert res.get_json()["status"] == "beta_disabled"
