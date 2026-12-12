# Interviewer Architecture & Tools - 12 Dec 2026

One-page reference for what the interviewer uses, how it works, and how good it actually is.

---

## 1. Runtime architecture

```
                       +---------------------------+
 candidate browser     |  Next.js 16 / React 19    |
  - legacy room  <----> |  rooms, hooks, analytics  |
  - agent room         +-------------+-------------+
        | PCM16 WebSocket              | HTTPS (proxy /api)
        v                              v
 +----------------------+      +-----------------------+
 | Agent Runtime        |      | Flask API             |
 | FastAPI :8001        |      | 34 routes, 4.1k lines |
 | VAD -> STT -> LLM    |----->| internal agent API    |
 | -> tools -> TTS      |      | contract, policy,     |
 | event log, resume    |      | scorecard, billing    |
 +----------------------+      +-----------+-----------+
        |                                  |
        v                                  v
  Prometheus /metrics             MongoDB Atlas
  interview_agent_events          interview_sessions,
  interview_agent_sessions        proctoring_events,
                                  scorecard_jobs
```

Two room paths share one server brain:

- **Legacy room**: browser ASR + VAD, HTTP `/transcribe` + `/answer`, turn-based TTS.
- **Agent room**: continuous WS voice loop, rollout-gated.
- **Scorecard worker**: async Mongo job queue.
- **Analytics**: aggregate-only recruiter endpoint + page.

---

## 2. Tools inventory

### Frontend
| Tool | Version | Use |
|---|---|---|
| Next.js | 16.4.6 | App router, room pages, analytics |
| React | 19.2.8 | UI |
| TypeScript | 5 | Types |
| Tailwind CSS | 4 | Styling |
| Monaco editor | 4.7 | Coding IDE |
| MediaPipe tasks-vision | 0.10.35 | Media/vision utilities |
| livekit-client | 2.22.3 | WebRTC media (optional) |
| jsPDF | 4.2.1 | Report export |
| qrcode.react | 4.2.0 | Phone companion |
| Playwright | 1.64 | E2E |

### Backend
| Tool | Version | Use |
|---|---|---|
| Flask | 3.x | API, 34 interview routes |
| Gunicorn | 23 | WSGI server |
| FastAPI + Uvicorn | 0.115+ / 0.32+ | Agent runtime ASGI service |
| websockets | 13+ | Agent WS transport |
| Pydantic | 2.10+ | Tool args, protocol models, config |
| PyMongo | 4.18.2 | MongoDB |
| Redis | 5+ | Rate limits/cache |
| Qdrant client | 1.7+ | Vector index (resume search) |
| edge-tts | 7+ | Primary TTS (free) |
| openai | 1+ | Whisper/TTS fallback, compatible LLMs |
| livekit-api | 1+ | Media tokens |
| onnxruntime + numpy | 1.17+ / 1.26+ | Silero VAD (now declared in requirements) |
| Razorpay | 1.4+ | Payments |
| PyMuPDF / python-docx | - | Resume parsing |
| Judge0 (self-host) | - | Code execution sandbox |

### AI / voice providers
| Layer | Primary | Fallback |
|---|---|---|
| LLM (turn) | Gemini Flash | OpenAI -> OpenRouter -> Ollama |
| LLM (agent) | Gemini streaming SSE | none (fallback line) |
| STT | Groq whisper-large-v3-turbo ($0.04/hr) | OpenAI whisper-1 |
| STT (agent) | Deepgram Nova-3 streaming | batch Groq/OpenAI |
| TTS | Edge-TTS ($0) | Gemini TTS -> OpenAI tts-1 |
| VAD | Silero ONNX | energy |
| Embeddings | Gemini/OpenAI embeddings | - |

### Data & infra
MongoDB Atlas, Upstash Redis, Qdrant, LiveKit (optional), Vercel (frontend), Docker, Judge0, Cloudinary (optional).

### Observability & testing
Prometheus text `/metrics`, event log, `agent_latency_report.py`, Grafana dashboard + alert rules, pytest (392 tests), Playwright, golden eval runner.

---

## 3. How it works

### Session lifecycle
1. Lobby: contract loaded, consent, preflight.
2. Start: 6-question arc generated once (LLM, fallback templates), persisted immutably.
3. Turn: speak question -> listen -> STT -> assess -> probe/next -> commit history.
4. Finish: scorecard (inline or worker), billing settlement, report.

### Agent voice loop
```
PCM frames -> Silero VAD -> endpointing (300-2500 ms)
  -> Deepgram partial/final (batch fallback, breaker)
  -> Gemini streaming JSON assessment
  -> partial-JSON line extraction -> sentence chunker
  -> Edge/Gemini/OpenAI TTS (LRU cache) -> PCM out
  -> tools: score_turn, probe, next_question, end_interview, proctoring
```
- Barge-in cancels TTS and replays 300 ms preroll into STT.
- Playback acks give client-confirmed latency.
- Memory: last 3 turns, asked questions, language; checkpointed per turn.
- Second pass: bounded verification on invalid JSON / unanchored probe / red flags / score conflict.
- Budget: INR 5 per session; past it, no escalation and no second pass.

### Assessment & scoring
- System prompt: 13 hard rules, 4,187 chars, strict JSON schema.
- Per turn: intent, relevance/depth/correctness 0-10, decision (PASS/PROBE/SWITCH/CLARIFY), spoken line, optional anchored follow-up and bridge.
- Scorecard: 0-100 contract; recommendation re-derived from score (85/70/55 thresholds), human override only through documented fields.
- Difficulty adapts 1-5 after technical turns; probes max 1/question, clarifications max 2.

### Cost & budget
- Usage meter per turn: LLM chars -> tokens, STT ms by provider, TTS chars by provider -> INR.
- Lean variable: INR 1.5-2.3 per 10 min; typical 3.1-5.0; premium 17+ (LiveKit agent minutes / S2S).
- All-in INR 4.25 at 2,000 sessions/month on INR 4,500 fixed infra.

---

## 4. Quality - what is proven vs not

| Dimension | Status | Evidence |
|---|---|---|
| Unit/contract tests | **Proven** | 392 passed, 0 failed |
| Golden eval harness | **Proven (stub)** | 20 EN / 40 turns + 5 Hinglish / 10 turns, gate passes |
| Real-model quality | **Not measured** | Needs Gemini key + nightly run |
| Transport load | **Proven locally** | 500 concurrent, 0 errors, p95 145 ms (echo) |
| Real voice-to-voice latency | **Not measured** | Instrumentation ready; needs staging turns |
| Cost per session | **Estimated** | Public list prices + usage meter; no invoice reconciliation |
| Resume/reconnect | **Proven in tests** | Lease, event log, memory snapshot, resume token |
| 72h soak | **Harness only** | 6-round smoke; 72h needs wall-clock |
| Security posture | **Mostly strong** | Token auth, replay, origin allowlist, no biometrics; no SSO/WAF/secrets manager |
| Privacy | **Strong design** | Aggregate analytics, k>=5, candidate-safe DTOs; recordings local by default |

### Honest quality read
- **Engineering quality: high** - strong invariants, idempotency, scoring integrity, fallbacks, tests.
- **Empirical quality: unproven** - "world-best" cannot be claimed without real-model eval and real-session latency.
- **Maintainability: medium** - 4,126-line route file, 110 broad `except` in `app/interview`, two room paths.

---

## 5. Fix list (prioritized)

| Priority | Fix | Why |
|---|---|---|
| P0 | Staging 10% + real p50/p95 + real Gemini eval | Only missing proof of quality/latency |
| P0 | Declare `onnxruntime`/`numpy` (done) and pin provider prices | Silero silently falls back without them |
| P1 | Split `app/interview/routes.py` by domain | 4.1k lines is the top maintainability risk |
| P1 | Replace broad `except Exception` with typed errors + metrics | 110 silent paths in `app/interview` |
| P1 | Integrate `ObjectStore` into `recording_service` | Recordings still local by default |
| P2 | Retire or freeze one room path | Duplicate surface, divergent behavior |
| P2 | Live-validate S2S codecs | Fixture-tested only |
| P2 | SSO, WAF, secrets manager, regional deploy | Enterprise readiness |
| P3 | Long-term memory only if eval proves value | 3-turn memory may be enough |

---

## 6. One-line summary

The interviewer is a **well-guarded interview engine with a bounded voice agent** - strong on correctness, fallback and privacy, honest on cost - whose remaining weakness is not features but **unmeasured real-world quality and a few large, hard-to-maintain modules**.
