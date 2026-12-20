"""FastAPI entry point for the realtime interviewer agent.

Run locally (from ``backend/``)::

    uvicorn agent_runtime.main:app --port 8001 --reload

The service authenticates the audio channel, maintains per-session state,
filters duplicate frames, and persists an append-only event log so a reconnect
can resume. When ``AGENT_VOICE_LOOP`` is enabled it runs the realtime
interviewer voice loop - VAD -> STT -> LLM -> tools -> TTS with barge-in and
per-turn metrics; with the loop disabled the socket runs in echo-only
transport mode.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketDisconnected
from fastapi.responses import PlainTextResponse

from agent_runtime import protocol as proto
from agent_runtime.auth import (
    AudioTokenError,
    InMemoryReplayStore,
    MongoReplayStore,
    verify_audio_token,
)
from agent_runtime.checkpoint import CheckpointPolicy
from agent_runtime.config import AgentConfig, load_config
from agent_runtime.event_log import EventLog
from agent_runtime.ratelimit import TokenBucket
from agent_runtime.registry import SessionRegistry
from agent_runtime.session_guard import LeaseRenewer, SocketOwnership
from agent_runtime.telemetry import METRICS

logger = logging.getLogger("progeni_atlas.agent_runtime")

# One live socket per session; an authorized resume takes over and closes the old one.
_SOCKET_OWNERSHIP = SocketOwnership()

WS_CLOSE_UNAUTHORIZED = 4001
WS_CLOSE_BAD_RESUME = 4002
WS_CLOSE_NOT_CONFIGURED = 4003
WS_CLOSE_SESSION_BUSY = 4009
WS_CLOSE_PROTOCOL = 4008
WS_CLOSE_TIME_LIMIT = 4010

# Process-wide Edge-TTS / fallback PCM cache shared across sessions.
_SHARED_TTS_CACHE = None


def _get_shared_tts_cache():
    global _SHARED_TTS_CACHE
    if _SHARED_TTS_CACHE is None:
        from agent_runtime.tts import SharedTTSCache

        _SHARED_TTS_CACHE = SharedTTSCache()
    return _SHARED_TTS_CACHE


_LANGUAGE_ALIASES = {
    "en": "en", "english": "en",
    "hi": "hi", "hindi": "hi",
    "hinglish": "hinglish", "en-in": "hinglish", "indian english": "hinglish",
    "te": "te", "telugu": "te",
    "ta": "ta", "tamil": "ta",
    "bn": "bn", "bengali": "bn",
    "mr": "mr", "marathi": "mr",
}


def _normalize_language(language: str | None) -> str:
    return _LANGUAGE_ALIASES.get(str(language or "").strip().lower(), "en")


def _deepgram_language(language: str | None) -> str:
    """Nova-3 multilingual for every non-English language; monolingual for en."""
    return "en-US" if _normalize_language(language) == "en" else "multi"


def _batch_language(language: str | None) -> str:
    """Whisper language hint for the batch fallback."""
    value = _normalize_language(language)
    if value == "hinglish":
        return "hi"
    return value


@dataclass
class AgentServices:
    config: AgentConfig
    event_log: EventLog
    replay_store: object
    registry: SessionRegistry


def _mongo_db():
    """Optional Mongo handle; the runtime works without it."""
    try:
        from core.db import get_mongo_db

        return get_mongo_db()
    except Exception:
        return None


def _session_tier(session_id: str) -> str:
    """Billing tier for this session; defaults to the ₹5 'standard' tier.

    Standard-tier interviews are margin-locked to free TTS (see
    FallbackTTSAdapter.set_session_tier), so variable cost stays < ₹1.00.
    """
    env_tier = (os.environ.get("AGENT_SESSION_TIER") or "").strip().lower()
    if env_tier:
        return env_tier
    db = _mongo_db()
    if db is not None and session_id:
        try:
            doc = db.interview_sessions.find_one(
                {"$or": [{"id": session_id}, {"_id": session_id}, {"session_id": session_id}]},
                {"config": 1, "package_tier": 1, "tier": 1},
            ) or {}
            cfg = doc.get("config") if isinstance(doc.get("config"), dict) else {}
            for value in (cfg.get("tier"), doc.get("package_tier"), doc.get("tier")):
                if str(value or "").strip():
                    return str(value).strip().lower()
        except Exception:
            pass
    return "standard"


def _build_voice_loop_factory(config: AgentConfig):
    """Compose real adapters per session when AGENT_VOICE_LOOP is enabled."""
    if not config.voice_loop:
        return None

    def factory(session_id: str):
        import httpx

        from agent_runtime.llm import GeminiStreamingLLM
        from agent_runtime.model_router import ModelPolicy, RoutingLLM
        from agent_runtime.resilience import CircuitBreaker
        from agent_runtime.stt import BatchFallbackSTT, DeepgramSTT, STTService
        from agent_runtime.tts import (
            AzureTTSAdapter,
            CachedTTSAdapter,
            EdgeTTSAdapter,
            FallbackTTSAdapter,
            GeminiTTSAdapter,
            VoicePolicyError,
        )
        from agent_runtime.vad import create_vad
        from agent_runtime.voice_loop import VoiceLoop

        shared_http = httpx.AsyncClient(
            timeout=30.0,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
        # One tier lookup per session: drives both STT and TTS provider choice.
        session_tier = _session_tier(session_id)

        vad = create_vad(
            config.vad_engine,
            model_path=config.silero_model_path or None,
            strict=config.vad_strict,
        )
        try:
            from agent_runtime.telemetry import METRICS

            silero_active = bool(getattr(vad, "using_silero", False))
            METRICS.gauge(
                "agent_vad_active", 1, engine=vad.engine, silero=str(silero_active).lower()
            )
            if str(config.vad_engine).lower() == "silero" and not silero_active:
                logger.warning(
                    "Silero VAD requested but model unavailable at %r; using energy fallback",
                    config.silero_model_path,
                )
        except Exception:
            pass

        deepgram_key = (os.environ.get("DEEPGRAM_API_KEY") or "").strip()
        stt_primary = (os.environ.get("AGENT_STT_PRIMARY") or "").strip().lower()
        if not stt_primary:
            # Streaming STT (Deepgram) for faster turns on premium tiers; the
            # ₹5 standard tier stays on cheap batch Groq to protect margin.
            stt_primary = (
                "deepgram"
                if deepgram_key and session_tier != "standard"
                else "groq"
            )

        async def fallback_factory(language=None, prompt=None, on_partial=None):
            return BatchFallbackSTT(
                language=_batch_language(language), prompt=prompt, on_partial=on_partial
            )

        if stt_primary == "deepgram" and deepgram_key:
            async def primary_factory(on_partial, language=None):
                stream = DeepgramSTT(
                    deepgram_key,
                    on_partial=on_partial,
                    language=_deepgram_language(language),
                )
                await stream.start()
                return stream
        else:
            primary_factory = fallback_factory

        stt_service = STTService(
            primary_factory,
            fallback_factory,
            breaker=CircuitBreaker(f"stt:{session_id}"),
        )

        gemini_key = (
            os.environ.get("GEMINI_API_KEY") or os.environ.get("GEMINI_API") or ""
        ).strip()
        models = {
            config.model_routine: GeminiStreamingLLM(
                gemini_key, model=config.model_routine, client=shared_http
            )
        }
        if config.model_escalate and config.model_escalate != config.model_routine:
            models[config.model_escalate] = GeminiStreamingLLM(
                gemini_key, model=config.model_escalate, client=shared_http
            )
        llm = RoutingLLM(
            ModelPolicy(
                routine=config.model_routine,
                escalate=config.model_escalate,
                ab_percent=config.routing_ab_percent,
                enabled=config.model_policy == "ab",
            ),
            models,
            session_id=session_id,
        )

        tts_adapters = []
        azure_primary = (os.environ.get("AGENT_TTS_AZURE_PRIMARY") or "false").strip().lower() in (
            "1", "true", "yes", "on",
        )
        azure_key = (os.environ.get("AZURE_SPEECH_KEY") or "").strip()
        azure_region = (os.environ.get("AZURE_SPEECH_REGION") or "").strip()
        if azure_primary and azure_key and azure_region:
            try:
                tts_adapters.append(
                    AzureTTSAdapter(
                        azure_key,
                        azure_region,
                        (os.environ.get("AZURE_TTS_VOICE") or "en-US-AvaNeural").strip(),
                        client=shared_http,
                    )
                )
            except (VoicePolicyError, ValueError):
                pass
        try:
            tts_adapters.append(
                EdgeTTSAdapter((os.environ.get("EDGE_TTS_VOICE") or "en-US-AvaNeural").strip())
            )
        except VoicePolicyError:
            pass
        if not azure_primary and azure_key and azure_region:
            try:
                tts_adapters.append(
                    AzureTTSAdapter(
                        azure_key,
                        azure_region,
                        (os.environ.get("AZURE_TTS_VOICE") or "en-US-AvaNeural").strip(),
                        client=shared_http,
                    )
                )
            except (VoicePolicyError, ValueError):
                pass
        if gemini_key:
            try:
                tts_adapters.append(
                    GeminiTTSAdapter(
                        gemini_key,
                        voice=(os.environ.get("GEMINI_TTS_VOICE") or "Aoede").strip(),
                        client=shared_http,
                    )
                )
            except VoicePolicyError:
                pass
        if not tts_adapters:
            tts_adapters.append(EdgeTTSAdapter("en-US-AvaNeural"))

        # Real deployments must commit turns through the Flask internal API.
        # Without a service token the loop stays tool-less (local demo mode)
        # instead of silently never persisting an interview.
        tool_handlers = None
        tools = None
        if (os.environ.get("AGENT_SERVICE_TOKEN") or "").strip():
            from agent_runtime.agent_tools import AgentToolHandlers

            tool_handlers = AgentToolHandlers(session_id, client=shared_http)
            tools = tool_handlers.dispatcher()

        # The browser is never trusted for the active question or its grading
        # context: resolve them from the Flask internal API when configured.
        question_resolver = None
        service_token = (os.environ.get("AGENT_SERVICE_TOKEN") or "").strip()
        if service_token:
            from agent_runtime.context_client import resolve_question_context

            internal_api_url = (
                os.environ.get("AGENT_INTERNAL_API_URL") or "http://127.0.0.1:8406"
            )

            async def question_resolver(question_id: str):
                return await resolve_question_context(
                    session_id,
                    question_id,
                    base_url=internal_api_url,
                    service_token=service_token,
                    client=shared_http,
                )

        fallback_tts = FallbackTTSAdapter(tts_adapters)
        # ₹5 standard tier: lock to free TTS so variable cost stays < ₹1.00.
        fallback_tts.set_session_tier(session_tier)
        loop = VoiceLoop(
            vad=vad,
            stt_service=stt_service,
            llm=llm,
            tts=CachedTTSAdapter(
                fallback_tts,
                cache_store=_get_shared_tts_cache(),
            ),
            tools=tools,
            session_budget_inr=config.session_budget_inr,
            question_resolver=question_resolver,
            http_client=shared_http,
        )
        if tool_handlers is not None:
            tool_handlers.attach(loop)
        return loop

    return factory


def build_services(config: AgentConfig | None = None, db=None) -> AgentServices:
    cfg = config or load_config()
    cfg.validate()
    if cfg.require_voice_loop and not cfg.voice_loop:
        raise RuntimeError(
            "AGENT_REQUIRE_VOICE_LOOP is enabled but AGENT_VOICE_LOOP is off - "
            "refusing to start in echo-only mode."
        )
    if cfg.voice_loop and cfg.vad_strict and str(cfg.vad_engine).strip().lower() == "silero":
        if not cfg.silero_model_path or not os.path.exists(cfg.silero_model_path):
            raise RuntimeError(
                "AGENT_VAD_STRICT is enabled but the Silero model is missing at "
                f"{cfg.silero_model_path!r}; refusing to fall back to energy VAD."
            )
    if not cfg.voice_loop:
        logger.warning(
            "AGENT_VOICE_LOOP is off - the interviewer socket will run in echo-only mode"
        )
    try:
        from agent_runtime.telemetry import METRICS

        METRICS.gauge("agent_voice_loop_enabled", 1 if cfg.voice_loop else 0)
    except Exception:
        pass
    database = None if cfg.force_memory else (db if db is not None else _mongo_db())
    if cfg.require_mongo and database is None:
        raise RuntimeError("AGENT_REQUIRE_MONGO is enabled but MongoDB is unavailable.")
    if database is not None:
        event_log = EventLog(database)
        replay_store = MongoReplayStore(database["agent_audio_token_jti"])
        try:
            database["agent_audio_token_jti"].create_index("expires_at", expireAfterSeconds=0)
        except Exception:
            pass
    else:
        event_log = EventLog()
        replay_store = InMemoryReplayStore()
    return AgentServices(
        config=cfg,
        event_log=event_log,
        replay_store=replay_store,
        registry=SessionRegistry(
            event_log,
            echo=cfg.echo_audio,
            reorder_window=cfg.reorder_window,
            voice_loop_factory=_build_voice_loop_factory(cfg),
        ),
    )


async def _warm_tts_cache() -> None:
    """Synthesize canned interviewer lines once so later playback is a hit.

    Runs at service startup (no live turns yet) against the shared cache, so
    every worker/session benefits instead of paying a fresh Edge-TTS WebSocket
    round-trip when a fallback or silence prompt is needed mid-interview.
    """
    try:
        from agent_runtime.tts import CachedTTSAdapter, EdgeTTSAdapter, FallbackTTSAdapter
        from agent_runtime.voice_loop import FALLBACK_LINE, SILENCE_PROMPT_LINE

        adapter = CachedTTSAdapter(
            FallbackTTSAdapter([EdgeTTSAdapter((os.environ.get("EDGE_TTS_VOICE") or "en-US-AvaNeural").strip())]),
            cache_store=_get_shared_tts_cache(),
        )
        for line in (
            FALLBACK_LINE,
            SILENCE_PROMPT_LINE,
        ):
            cancel = asyncio.Event()
            async for _chunk in adapter.stream(line, cancel=cancel):
                pass
        await adapter.aclose()
    except Exception as exc:
        logger.warning("TTS cache warm-up skipped: %s", exc)


def _load_env() -> None:
    """Load backend/.env (or the repo .env) like the Flask factory does.

    Docker injects environment variables explicitly; ``load_dotenv`` does not
    override existing values, so container configuration stays authoritative.
    """
    try:
        from dotenv import load_dotenv
    except Exception:
        return
    backend_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    root_dir = os.path.dirname(backend_dir)
    for path in (os.path.join(root_dir, ".env"), os.path.join(backend_dir, ".env")):
        if os.path.exists(path):
            load_dotenv(path)
            return


@asynccontextmanager
async def lifespan(app: FastAPI):
    _load_env()
    if os.environ.get("JSON_LOGS", "true").strip().lower() not in ("0", "false", "no", "off") and not os.environ.get("TESTING"):
        from core.json_logging import configure_json_logging

        configure_json_logging("agent")
    app.state.services = build_services()
    warm_task = None if os.environ.get("TESTING") else asyncio.create_task(_warm_tts_cache())
    yield
    if warm_task is not None:
        warm_task.cancel()


app = FastAPI(title="Progeni Interviewer Agent", version="0.1.0", lifespan=lifespan)


@app.get("/healthz")
async def healthz() -> dict:
    services: AgentServices = app.state.services
    config = services.config
    return {
        "status": "ok",
        "env": config.env,
        "configured": config.is_configured,
        "echo": config.echo_audio,
        "event_log_durable": services.event_log.durable,
        # Interviewer mode must be visible, never a silent surprise.
        "mode": "voice_loop" if config.voice_loop else "echo_only",
        "voice_loop": config.voice_loop,
        "vad_engine": config.vad_engine,
        "vad_strict": config.vad_strict,
        "silero_model_present": bool(config.silero_model_path)
        and os.path.exists(config.silero_model_path),
    }


@app.get("/metrics")
async def metrics() -> PlainTextResponse:
    return PlainTextResponse(METRICS.render())


def _origin_allowed(origin: str | None) -> bool:
    """Origin allowlist for the audio socket; empty config keeps dev open."""
    raw = (os.environ.get("AGENT_ALLOWED_ORIGINS") or "").strip()
    if not raw:
        return True
    if not origin:
        return False
    allowed = {item.strip().rstrip("/") for item in raw.split(",") if item.strip()}
    return origin.rstrip("/") in allowed


def _services(app_or_ws) -> AgentServices:
    return app_or_ws.app.state.services


async def _send_emission(ws: WebSocket, item) -> None:
    """One voice-loop emission: binary audio or a JSON control event."""
    if isinstance(item, (bytes, bytearray)):
        await ws.send_bytes(bytes(item))
    else:
        await ws.send_text(json.dumps(item))


async def _heartbeat(ws: WebSocket, services: AgentServices) -> None:
    try:
        while True:
            await asyncio.sleep(max(5, services.config.heartbeat_seconds))
            await ws.send_text(proto.dump_control(proto.PingMsg(ts_ms=proto.now_ms())))
    except (asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
        return


async def _monitor_event_loop_lag(stop: asyncio.Event, *, interval: float = 0.5) -> None:
    """Record how late the event loop wakes up; blocking DB calls show up here."""
    while not stop.is_set():
        started = time.perf_counter()
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval)
            return
        except asyncio.TimeoutError:
            pass
        lag_ms = max(0.0, (time.perf_counter() - started - interval) * 1000.0)
        METRICS.observe("agent_event_loop_lag_ms", lag_ms)


async def _notify_backend_session_end(session_id: str) -> None:
    """Best-effort internal API end trigger on hard timer cutoff so billing settles."""
    service_token = (os.environ.get("AGENT_SERVICE_TOKEN") or "").strip()
    if not service_token:
        return
    base_url = (os.environ.get("AGENT_INTERNAL_API_URL") or "http://127.0.0.1:8406").rstrip("/")
    try:
        import httpx

        async with httpx.AsyncClient(timeout=5.0) as client:
            await client.post(
                f"{base_url}/api/internal/agent/end/{session_id}",
                headers={"X-Agent-Service-Token": service_token},
            )
    except Exception:
        pass


async def _session_deadline_watcher(
    ws: WebSocket,
    session_id: str,
    agent,
    config: AgentConfig,
    stop: asyncio.Event,
) -> None:
    """Enforce 10:00 wrap-up prompt and 10:30 hard disconnect ceiling."""
    wrapup = max(0.0, float(config.wrapup_seconds or 0.0))
    hard = max(0.0, float(config.hard_disconnect_seconds or 0.0))
    if wrapup <= 0 and hard <= 0:
        return
    try:
        if wrapup > 0 and (hard <= 0 or wrapup < hard):
            try:
                await asyncio.wait_for(stop.wait(), timeout=wrapup)
                return
            except asyncio.TimeoutError:
                pass
            remaining = max(0.0, hard - wrapup) if hard > wrapup else 0.0
            await ws.send_text(json.dumps({
                "type": "session_wrapup",
                "reason": "time_limit",
                "remaining_seconds": round(remaining, 1),
                "message": "10-minute session limit reached. Please wrap up your final thoughts.",
            }))
            loop = getattr(agent, "_voice_loop", None)
            if loop is not None:
                try:
                    loop.announce("We are at the ten-minute mark. Please share your final wrap-up thoughts.")
                except Exception:
                    pass
            wait_more = remaining
        else:
            wait_more = hard

        if wait_more > 0:
            try:
                await asyncio.wait_for(stop.wait(), timeout=wait_more)
                return
            except asyncio.TimeoutError:
                pass
        if hard > 0 and not stop.is_set():
            await ws.send_text(json.dumps({
                "type": "session_terminated",
                "reason": "hard_time_limit",
                "message": "Session time limit reached.",
            }))
            await _notify_backend_session_end(session_id)
            METRICS.inc("agent_session_hard_time_limit")
            await ws.close(code=WS_CLOSE_TIME_LIMIT)
    except (asyncio.CancelledError, WebSocketDisconnect, RuntimeError):
        return


@app.websocket("/ws/interview/{session_id}")
async def interview_socket(ws: WebSocket, session_id: str) -> None:
    services = _services(ws)
    config = services.config

    if not _origin_allowed(ws.headers.get("origin")):
        METRICS.inc("agent_connections_rejected", reason="origin")
        await ws.close(code=WS_CLOSE_UNAUTHORIZED)
        return

    # ---- auth (before accept) -------------------------------------------
    token = ws.query_params.get("token", "")
    resume = ws.query_params.get("resume", "")
    last_ack = 0
    try:
        last_ack = max(0, int(ws.query_params.get("last_ack", "0") or 0))
    except ValueError:
        last_ack = 0

    claims: dict = {}
    if config.audio_token_secret:
        try:
            claims = verify_audio_token(config.audio_token_secret, token, session_id=session_id)
        except AudioTokenError as exc:
            logger.warning("ws auth rejected for session=%s code=%s", session_id, exc.code)
            await ws.close(code=WS_CLOSE_UNAUTHORIZED)
            return
        if not await asyncio.to_thread(
            services.replay_store.consume, claims["jti"], int(claims["exp"])
        ):
            logger.warning("ws auth replay rejected for session=%s", session_id)
            await ws.close(code=WS_CLOSE_UNAUTHORIZED)
            return
    elif not config.allow_insecure:
        await ws.close(code=WS_CLOSE_NOT_CONFIGURED)
        return

    resumed = False
    new_resume_token = None
    if resume:
        if await asyncio.to_thread(services.event_log.verify_resume_token, session_id, resume):
            resumed = True
            METRICS.inc("agent_resume", result="ok")
            new_resume_token = await asyncio.to_thread(
                services.event_log.rotate_resume_token,
                session_id,
                resume,
                config.resume_token_ttl_seconds,
            )
        else:
            METRICS.inc("agent_resume", result="invalid")
            await ws.close(code=WS_CLOSE_BAD_RESUME)
            return

    await ws.accept()
    METRICS.inc("agent_connections")
    METRICS.gauge("agent_active_connections", 1)

    # A valid single-use audio token is minted only for the session's owner, so
    # the owner's fresh connection may supersede a stale one (page reload,
    # hot reload, second device). Before this, a reload could sit in
    # SESSION_BUSY retries until the old socket timed out.
    may_take_over = resumed or bool(claims)
    agent = await services.registry.acquire(session_id, takeover=may_take_over)
    if agent is None:
        await ws.send_text(proto.dump_control(proto.ErrorMsg(
            code="SESSION_BUSY",
            message="Another connection is already active for this interview.",
            retryable=True,
        )))
        await ws.close(code=WS_CLOSE_SESSION_BUSY)
        return

    # Exactly one live socket per session. An authorized resume takes over and
    # closes the previous connection.
    if not await _SOCKET_OWNERSHIP.register(session_id, ws, takeover=may_take_over):
        await ws.send_text(proto.dump_control(proto.ErrorMsg(
            code="SESSION_BUSY",
            message="Another connection is already active for this interview.",
            retryable=True,
        )))
        await ws.close(code=WS_CLOSE_SESSION_BUSY)
        await services.registry.release(session_id)
        return

    # The short cross-pod lease must be renewed while this connection is live.
    renewer = LeaseRenewer(
        services.event_log,
        session_id,
        services.registry.owner_id,
        services.registry.lease_ttl_seconds,
    )
    renewer.start()

    if resumed:
        # Cross-pod resume: the previous pod left its memory in the checkpoint.
        checkpoint_doc = await asyncio.to_thread(services.event_log.get_checkpoint, session_id)
        memory = checkpoint_doc.get("memory")
        if isinstance(memory, dict):
            agent.restore_memory(memory)

    if new_resume_token is None:
        new_resume_token = await asyncio.to_thread(
            services.event_log.issue_resume_token,
            session_id,
            config.resume_token_ttl_seconds,
        )

    heartbeat = asyncio.create_task(_heartbeat(ws, services))
    lag_stop = asyncio.Event()
    lag_task = asyncio.create_task(_monitor_event_loop_lag(lag_stop))
    deadline_stop = asyncio.Event()
    deadline_task = asyncio.create_task(
        _session_deadline_watcher(ws, session_id, agent, config, deadline_stop)
    )
    checkpoint_policy = CheckpointPolicy()
    last_ack_checkpoint = 0.0
    frame_bucket = TokenBucket(rate_per_sec=config.max_frame_rate, burst=config.max_frame_rate * 2)
    try:
        hello_ack = await agent.on_connect_async(last_ack_seq=last_ack, resumed=resumed)
        checkpoint_doc = await asyncio.to_thread(services.event_log.get_checkpoint, session_id)
        hello_ack.replayed_until = checkpoint_doc.get("last_event_seq", 0)
        hello_ack.next_expected = agent.window.next_expected
        await ws.send_text(proto.dump_control(hello_ack))
        await ws.send_text(proto.dump_control(agent.state_message()))
        await ws.send_text(json.dumps({"type": "resume_token", "resume_token": new_resume_token}))

        # Replay durable state events and un-played audio after the ack.
        for event in await asyncio.to_thread(services.event_log.list_after, session_id, last_ack):
            await ws.send_text(json.dumps({
                "type": "replay",
                "seq": int(event["seq"]),
                "event_type": event["type"],
            }))
        for raw in agent.replay_outbound_after(last_ack):
            await ws.send_bytes(raw)
        # Explicitly report audio the bounded ring can no longer replay.
        replay_status = agent.audio_replay_status(last_ack)
        if replay_status["replayed"] or replay_status["lost"]:
            await ws.send_text(json.dumps({"type": "audio_replay", **replay_status}))

        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                break
            if message.get("bytes") is not None:
                if not frame_bucket.allow():
                    METRICS.inc("agent_frames_rate_limited")
                    await ws.send_text(proto.dump_control(proto.ErrorMsg(
                        code="RATE_LIMITED",
                        message="Too many audio frames.",
                        retryable=True,
                    )))
                    continue
                METRICS.inc("agent_audio_frames_in")
                try:
                    frame = proto.decode_audio_frame(message["bytes"])
                except proto.ProtocolError as exc:
                    await ws.send_text(proto.dump_control(proto.ErrorMsg(
                        code=exc.code, message=exc.message, retryable=True
                    )))
                    continue
                for outgoing in await agent.handle_audio_in(frame):
                    await _send_emission(ws, outgoing)
                await ws.send_text(proto.dump_control(agent.ack_message()))
                # Durability metadata, not per-frame state: never a synchronous
                # Mongo write on every 20 ms frame.
                if checkpoint_policy.should_checkpoint(agent.state):
                    await asyncio.to_thread(
                        services.event_log.checkpoint,
                        session_id,
                        last_client_seq=agent.window.ack,
                        state=agent.state,
                        turn_index=agent.turn_index,
                    )
                continue
            text = message.get("text")
            if not text:
                continue
            try:
                control = proto.parse_control(text)
            except proto.ProtocolError as exc:
                await ws.send_text(proto.dump_control(proto.ErrorMsg(
                    code=exc.code, message=exc.message, retryable=True
                )))
                continue
            if isinstance(control, proto.Hello):
                ack = agent.hello(control, resumed=False)
                await ws.send_text(proto.dump_control(ack))
            elif isinstance(control, proto.StartTurn):
                for outgoing in await agent.start_turn(
                    control.question_id, control.question, control.context
                ):
                    await _send_emission(ws, outgoing)
            elif isinstance(control, proto.MemoryMsg):
                # Hydrate without touching the active turn (reconnect path).
                agent.restore_memory(control.memory)
            elif isinstance(control, proto.ProctoringEventMsg):
                for outgoing in await agent.handle_proctoring_event(control):
                    await _send_emission(ws, outgoing)
            elif isinstance(control, proto.PlaybackAck):
                agent.handle_playback_ack(control)
                # Acks arrive ~5x/s; checkpointing each one is a Mongo write on
                # the receive path. Resume replays events anyway, so 1/s is
                # plenty of durability.
                now_mono = asyncio.get_running_loop().time()
                if now_mono - last_ack_checkpoint >= 1.0:
                    last_ack_checkpoint = now_mono
                    await asyncio.to_thread(
                        services.event_log.checkpoint, session_id, last_ack_seq=control.seq
                    )
            elif isinstance(control, proto.PingMsg):
                await ws.send_text(proto.dump_control(proto.PongMsg(ts_ms=control.ts_ms)))
            elif isinstance(control, proto.PongMsg):
                continue
            else:
                await ws.send_text(proto.dump_control(proto.ErrorMsg(
                    code="UNSUPPORTED", message="Message is not handled in Phase 2.", retryable=False
                )))
    except (WebSocketDisconnect, WebSocketDisconnected):
        # Normal client teardown (including a close racing an ack send) is not
        # an application error.
        pass
    finally:
        heartbeat.cancel()
        lag_stop.set()
        lag_task.cancel()
        deadline_stop.set()
        deadline_task.cancel()
        await renewer.stop()
        METRICS.inc("agent_disconnects")
        METRICS.gauge("agent_active_connections", 0)
        # Only the current owner may tear down the shared voice loop; an old
        # socket closed by a takeover must not kill the new connection.
        if _SOCKET_OWNERSHIP.unregister(session_id, ws):
            await agent.on_disconnect_async()
        await services.registry.release(session_id)


def main() -> None:  # pragma: no cover - manual entry point
    import uvicorn

    uvicorn.run(
        "agent_runtime.main:app",
        host=os.environ.get("AGENT_HOST", "127.0.0.1"),
        port=int(os.environ.get("AGENT_PORT", "8001")),
        reload=False,
    )


if __name__ == "__main__":  # pragma: no cover
    main()
