# Interviewer vs Industry Agents - 12 Dec 2026

Latency, quality, scale and cost comparison. Prices are public list prices read in December 2026; FX **INR 92.5 / USD**.

> **Important:** Retell, Vapi, LiveKit and Deepgram are voice-agent *infrastructure*. HireVue and Karat are finished *hiring products*. Progeni Atlas is a finished hiring product on its own agent runtime.

---

## 1. Main comparison

| Agent | Type | Latency (voice-to-voice) | Quality score* | Concurrency / scale | Cost per 10-min | Best for |
|---|---|---|---|---|---|---|
| **Progeni Atlas (agent room)** | Finished AI interviewer | **~1-3 s est.** (SLO p50 <= 1.2 s, p95 <= 2.5 s; not measured live) | **3.5 / 5** | 500 concurrent local (echo), 0 errors; production unproven | **INR 1.5-2.3 variable; INR 4.25 all-in at 2k sessions** | Interview engine, rubric/scoring, India pricing |
| **Progeni Atlas (legacy room)** | Turn-based AI interviewer | **~5.8-7.5 s typical** (est.); worst 55-60 s | 3.5 / 5 | Same API | Same providers; ~INR 2-7 variable | Fallback path |
| **Retell AI** | Voice agent platform | Sub-second-1.5 s claimed; not independently benchmarked | **4 / 5** | 20 concurrent included, +$8/concurrent/month | **$0.07-0.31/min -> INR 65-287** (typical INR 102-139) | Fast voice infra, telephony |
| **Vapi** | Voice agent platform | Sub-second-1.5 s claimed; not independently benchmarked | **4 / 5** | 4 free / 10 Core / 30 Pro concurrent | **$0.082-0.129/min -> INR 76-119** | BYO models, flexibility |
| **LiveKit Agents** | Voice/video infra toolkit | ~1 s with good models (claimed) | **3.5 / 5** | Build 5 / Ship 20 / Scale up to 600 concurrent | ~$0.0479/min default stack -> **INR 44** | WebRTC scale, self-host |
| **Deepgram Voice Agent** | Voice agent API | Real-time, vendor-managed | **3.5 / 5** | Enterprise tiers | **$0.075/min -> INR 69** | One-vendor voice stack |
| **HireVue** | Enterprise hiring platform | Async video (not live); AI scoring | **4 / 5** | Enterprise scale | Reported **$5-30/interview -> INR 463-2,775**; contracts ~$20.9K-49.9K/yr | Enterprise screening, compliance |
| **Karat** | Human-led technical interview | Human-paced (natural) | **4.5 / 5** | Human interviewer pool | No public price; enterprise per-interview | High-signal senior hiring |

\* Quality score = overall assessment (1-5), **not a benchmark**. No published head-to-head scores exist, and our real-model eval is still pending.

**Cost read:** INR 4.25 all-in per 10-min vs Retell ~INR 102, Vapi ~INR 76-119, LiveKit ~INR 44, Deepgram ~INR 69 - roughly 10-25x cheaper. Voice naturalness trails the leaders (Edge-TTS vs ElevenLabs-class).

---

## 2. Capability scorecard (subjective 1-5, not a benchmark)

| Dimension | Progeni | Retell/Vapi | HireVue | Karat |
|---|---|---|---|---|
| Voice latency / naturalness | 3 | **4.5** | 3 (async) | **5** (human) |
| Interview intelligence (probing, rubric) | **4** | 2.5 | 4 | **5** |
| Reliability / resume / replay | 3.5 | 4 | **4.5** | 4 |
| Coding / technical depth | **4** | 2 | 3.5 | **5** |
| Integrity / proctoring | 3 | 2 | **4.5** | 4 |
| India multilingual (Hinglish) | **3.5** | 3 | 3 | 3 |
| Analytics / recruiter insight | 3.5 | 4 | **4.5** | 4 |
| Enterprise / compliance | 2.5 | **4** | **5** | 4.5 |
| Cost efficiency | **5** | 2 | 1.5 | 1 |
| Ownability / transparency | **4** | 3 | 2.5 | 3 |

---

## 3. Performance facts

| Metric | Progeni | Industry reference |
|---|---|---|
| Concurrent sessions | **500 verified local** (echo transport) | Retell 20 incl.; Vapi 4/10/30; LiveKit up to 600 |
| Transport RTT at 500 | p50 94.57 ms, p95 145.45 ms, p99 256.18 ms | - |
| Voice-loop load at 500 | **Not tested** (echo only) | Managed platforms claim production scale |
| Test suite | **394 passed, 0 failed** | - |
| Real-model quality eval | **Pending** | Enterprise vendors publish no comparable scores |
| 72h soak | Harness only | Enterprise platforms run at scale |

---

## 4. Where to improve (priority order)

| Priority | Improvement | Why |
|---|---|---|
| **P0** | Collect real voice-to-voice p50/p95 and run the real Gemini eval | Quality/latency are structurally proven, not empirically |
| **P0** | Remove/shrink the legacy room's 4.8 s auto-submit countdown | Biggest latency killer |
| **P1** | 500-concurrency **voice-loop** load test + 72h soak | Echo transport proof is not enough |
| **P1** | Voice naturalness: premium tier on an ElevenLabs-class voice, Edge as default | Biggest gap vs industry leaders |
| **P1** | Nightly real eval + human calibration (MAE) | Needed before any "best quality" claim |
| **P1** | SSO, WAF, object storage, billing | Enterprise blockers |
| **P2** | Consolidate to one room path | Dual-surface maintenance |
| **P2** | Split `app/interview/routes.py` (4,126 lines) | Top maintainability risk |
| **P2** | Live S2S validation + Indic voice verification | Codecs ready, providers untested |
| **P3** | Long-term memory (only if eval proves value) | 3-turn memory may be enough |

---

## 5. Methodology and sources

- **Progeni:** internal usage meter (`agent_runtime/usage.py`), list prices, FX 92.5, fixed INR 4,500/month at 2,000 sessions. Latency: agent SLO constants plus legacy timeout/constant estimates; transport measured with `scripts/agent_load_test.py` (500 sessions, 0 errors).
- **Retell AI:** retellai.com/pricing - $0.07-$0.31/min, voice infra $0.055/min, TTS from $0.015/min, LLM extra, 20 concurrent calls included, $8/concurrent/month after. Read Dec 2026.
- **Vapi:** vapi.ai/pricing - $0.05/min hosting plus provider pass-through; calculator ~$0.082-$0.129/min with default Deepgram/OpenAI/ElevenLabs. Concurrency 4 (no package) / 10 (Core $29) / 30 (Pro $999 min). Read Dec 2026.
- **LiveKit:** livekit.com/pricing - agent session $0.01/min, WebRTC $0.0005/min, data $0.12/GB; plans 5/20/600 concurrent; default calculator $0.0479/min. Read Dec 2026.
- **Deepgram:** Voice Agent Standard $0.075/min (deepgram.com/pricing). Read Dec 2026.
- **HireVue:** no published price; reported medians $20.9K (Vendr) and $124.9K (CostBench), per-interview $5-30 from third-party procurement estimates. Treat as reported, not official.
- **Karat:** no public price.

Caveats: vendor latency claims are not independently verified; per-interview enterprise costs depend on contract volume; capability scores are editorial.
