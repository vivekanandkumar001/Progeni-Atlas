# Progeni Atlas — Dedicated Engineering Organization ("Team Forge")
### Why we need a separate tech team, what it owns, and how it runs

**Date:** 2026-12-06 IST
**Author:** Owner, after the live QA-1 audit + 4 parallel QA streams
**Status:** Proposed — needs Owner sign-off + budget

---

## 1. Why a separate tech team (the honest reason)

Right now the company has **two CEO minds and six strategists** — great at deciding *what* and *why*. But the QA sweep found defects across **7 layers at once**:

1. Public site claim contradictions (Home says “MediaPipe Proctoring”, `/services` says “no facial analysis”).
2. Commerce breaks (Home `?pack=` links dead, recruiter pricing tab broken).
3. Interview core latency (8.8–10s voice turn, duplicate TTS, typed-answer STT block).
4. Sandbox truth gap (10 languages advertised, 2 executed).
5. Data layer (missing indexes, mock Qdrant fallback, cross-tenant scans).
6. Security/compliance (Razorpay key leak, webhook fail-open risk, deletion-claim honesty).
7. Release discipline (uncommitted tranche, staging-gated features, no authenticated E2E in CI).

No strategy meeting fixes these. **Execution needs one accountable engineering org with clear ownership, a release gate, and a budget.** That is Team Forge — separate from the CEO/GTM teams, reporting to the Owner (or a CTO the Owner appoints).

> **Rule:** CEOs set priorities and commercial constraints. **Team Forge owns the code, the release, and the truth of every technical claim.** If a claim can’t be demonstrated in staging, it does not ship.

---

## 2. Mandate (what Team Forge is accountable for)

| # | Mandate | Measurable outcome |
|---|---|---|
| 1 | **Production truth** — every advertised capability works or is labelled `Coming Soon` | Zero overclaims in copy, packages, decks |
| 2 | **Interview reliability** — candidate can enter, speak, code, finish, and get a scorecard | ≥ 99.5% session completion; p95 voice turn < 3.5s |
| 3 | **Security & compliance** — authz, secrets, DPDP/LL144 claims match code | 0 Critical/High open; audit evidence pack |
| 4 | **Release discipline** — every deploy is tested, gated, rollback-ready | CI green + auth E2E + rollback drill |
| 5 | **Cost control** — bounded LLM/STT/TTS COGS per session | Per-session COGS within target; cache hit ≥ 90% |
| 6 | **Speed** — P0 fixes in 24h, P1 in 7d, hardening in 90d | Burn-down visible daily |

---

## 3. Org chart (12 seats, 4 squads + QA guild)

```
                          ┌─────────────────────┐
                          │       OWNER         │
                          │  (final authority)  │
                          └──────────┬──────────┘
                                     │
                          ┌──────────▼──────────┐
                          │  VP ENGINEERING /   │
                          │  CTO (seat 1)       │
                          └──────────┬──────────┘
        ┌───────────────┬────────────┼────────────┬───────────────┐
        │               │            │            │               │
┌───────▼──────┐ ┌──────▼──────┐ ┌───▼────────┐ ┌─▼───────────┐ ┌─▼─────────────┐
│ SQUAD ALPHA  │ │ SQUAD BRAVO │ │SQUAD CHARLIE│ │ SQUAD DELTA │ │ QA GUILD      │
│ Interview    │ │ Code & IDE  │ │ Trust,      │ │ Platform,   │ │ Automation +  │
│ Core & Voice │ │ Sandbox     │ │ Commerce,   │ │ Data & SRE  │ │ Real-User QA  │
│ (3 seats)    │ │ (2 seats)   │ │ Compliance  │ │ (3 seats)   │ │ (2 seats)     │
└──────────────┘ └─────────────┘ │ (2 seats)   │ └─────────────┘ └───────────────┘
                                 └─────────────┘
```

**Seat count:** 1 VP/CTO + 3 + 2 + 2 + 3 + 2 = **13** (or 12 if VP also leads Delta).

---

## 4. Seats, ownership, and required skills

| Seat | Role | Squad | Owns (code/domain) | Must-have skills |
|---|---|---|---|---|
| 1 | **VP Engineering / CTO** | Lead | Architecture, release gate, hiring, roadmap | 10+ yrs, shipped real-time + payments, security mindset |
| 2 | **Staff Backend Engineer** | Alpha | `interview_routes.py`, `/answer`, `/session`, `/scorecard` | Flask, async, MongoDB, LLM orchestration |
| 3 | **AI/Voice Engineer** | Alpha | STT/TTS pipeline, VAD, barge-in, Hinglish | Web Audio, Whisper/Groq, TTS, WebRTC/LiveKit |
| 4 | **Frontend Interview Engineer** | Alpha | `room/page.tsx`, `useInterview*`, recorder | Next.js/React, MediaRecorder, real-time UX |
| 5 | **Sandbox Engineer** | Bravo | `code_execution_service.py`, `judge0_client.py` | Judge0, Docker isolation, multi-language runtimes, AST security |
| 6 | **Frontend IDE Engineer** | Bravo | `CodeEditorPane.tsx`, Monaco self-host, replay | Monaco, bundling/CSP, TypeScript |
| 7 | **Payments & Commerce Engineer** | Charlie | Wallet, Razorpay, ledger, receipts/GST | Payments, idempotency, reconciliation |
| 8 | **Security & Compliance Engineer** | Charlie | AuthN/Z, webhooks, DPDP/LL144, secrets | AppSec, HMAC, audit trails, privacy engineering |
| 9 | **Platform/SRE Engineer** | Delta | Deploy, env parity, indexes, observability | CI/CD, MongoDB ops, Docker, alerting |
| 10 | **Data Engineer** | Delta | Qdrant/vector search, indexes, retention jobs | Vector DB, MongoDB, ETL, retention |
| 11 | **QA Automation Engineer** | QA Guild | Playwright + axe, API contracts, auth E2E | Playwright, axe-core, CI, test data |
| 12 | **Real-User QA / Release Captain** | QA Guild | Live device matrix, go/no-go, bug triage | Manual E2E, device lab, release management |
| 13 *(optional)* | **Product Designer** | Lead | UX flows, a11y, claim/copy honesty | Figma, accessibility, conversion UX |

> **Note:** Seats 2–12 are senior/lead-level. This is not a junior bench. Precision matters more than headcount.

---

## 5. Squad charters

### Squad Alpha — Interview Core & Voice
**Mission:** Make a candidate’s first 5 minutes feel human, fast, and reliable.
**Owns:** VAD, auto-submit, STT/TTS, barge-in, Hinglish, room entry, LiveKit gating, mic-death recovery, recording capture.
**P0 targets:** cut voice turn from ~8.8–10s to < 3.5s p95; skip STT when typed; dedupe TTS; recover from mic death visibly.
**Files:** `backend/routes/interview_routes.py`, `backend/core/stt_service.py`, `backend/app/services/recording_service.py`, `frontend/.../room/page.tsx`, `useInterviewAudioRecorder.ts`, `useInterviewerSpeech.ts`, `MediaSourceProvider.tsx`.

### Squad Bravo — Code & IDE
**Mission:** If we show a language, it compiles and grades correctly — or it says `Coming Soon`.
**Owns:** Monaco self-host/CSP, language harnesses, hidden/visible tests, `/code-run` grading, Judge0, keystroke/paste forensics, replay.
**P0 targets:** Monaco loads instantly (no 3.5s spinner); Python + JS verified end-to-end; 8 languages labelled honestly.
**Files:** `frontend/.../CodeEditorPane.tsx`, `frontend/web/scripts/copy-monaco.mjs`, `backend/app/services/code_execution_service.py`, `backend/sandbox/judge0_client.py`.

### Squad Charlie — Trust, Commerce & Compliance
**Mission:** Every claim is true, every rupee reconciles, every deletion is real.
**Owns:** authz, secrets, webhooks, wallet/Razorpay/ledger/receipts, DPDP purge, LL144 audit, claim/copy audit.
**P0 targets:** no secret names in errors; `?pack=` works end-to-end; `deletionNote` matches actual deletion; payment ledger labels correct.
**Files:** `backend/core/security.py`, `backend/routes/billing_routes.py`, `candidate_routes.py`, `super_admin_routes.py`, `frontend/.../wallet`, `super-admin/data-governance`.

### Squad Delta — Platform, Data & SRE
**Mission:** The system stays fast and observable under real load.
**Owns:** CI/CD, staging/prod parity, MongoDB indexes, Qdrant health, retention jobs, alerting, cost telemetry.
**P0 targets:** no `mock_fallback` in prod; no collection scans on hot paths; bounded COGS with alerts.
**Files:** `.github/workflows/`, `backend/core/db.py`, `backend/app/services/*`, `frontend/web/src/app/api/[...path]/route.ts`.

### QA Guild — Automation + Real-User
**Mission:** Prove it as a user, not just as a test.
**Owns:** Playwright E2E, axe, device matrix (desktop/mobile), authenticated flows, release sign-off, bug triage.
**P0 targets:** 30+ E2E green incl. auth; 2-turn voice on real device; zero P0 console/API errors at freeze.
**Files:** `frontend/web/e2e/`, `backend/tests/`, CI workflows.

---

## 6. RACI — QA categories → squads

| QA stream | Findings theme | Accountable | Consulted |
|---|---|---|---|
| **QA-1 Live user** | Public claims, CTAs, pricing tab, register a11y | Charlie + QA Guild | Alpha (hero tabs) |
| **QA-2 Industry** | Language truth, ATS gaps, voice architecture | Bravo + Alpha | Charlie |
| **QA-3 Latency** | Voice turn, cache, indexes, proxy | Alpha + Delta | Bravo |
| **QA-4 UX/functional** | Profile fields, room lock, scorecard math, wallet | Alpha + Charlie | QA Guild |
| **QA-5 Security/compliance** | Authz, secrets, DPDP, webhooks | Charlie | Delta |

**Escalation:** Any Critical → Owner within 1 hour → freeze deploy → hotfix branch → postmortem ≤ 48h.

---

## 7. Operating model

### Daily rhythm
- **09:00 IST — War Room (15 min):** blockers, P0 burn-down, deploy status.
- **13:00 IST — QA Sync:** new failures, flaky tests, live-site smoke.
- **18:00 IST — Release Gate:** only if CI + auth E2E + smoke green.
- **Async:** every finding logged with `file:line` + owner + severity; no verbal-only bugs.

### Definition of Done (DoD)
A ticket is done only when:
1. Code merged with tests.
2. `pytest` + `npm test` + `tsc` + `lint` + `build` green.
3. Playwright/axe covers the flow (or explicit waiver).
4. **Live/staging proof** captured (screenshot/log/API response).
5. Copy/claim audit done (no overclaim).
6. Rollback path documented.

### Release gates
- **Gate 1:** Unit + integration + typecheck.
- **Gate 2:** Auth E2E + axe + Lighthouse ≥ 0.96.
- **Gate 3:** Live smoke (public + 1 authenticated session).
- **Gate 4:** Owner/QA Go-No-Go.

### Error budget
- 99.5% session success/month. If burned 50% → freeze features, fix reliability.

---

## 8. 24-hour / 7-day / 30-day / 90-day plan

| Horizon | Team Forge delivers |
|---|---|
| **24h** | P0 fixes: Monaco self-host, 2-language truth, scorecard cache, profile fields, room lock, wallet deep-link, claim contradictions, Razorpay leak, `deletionNote`, register a11y. |
| **7 days** | Voice latency < 3.5s, typed-STT skip, Hinglish, DB indexes, auth E2E in CI, Qdrant real, recording retries, ATS webhook fail-closed. |
| **30 days** | 8-language harnesses (or keep `Coming Soon`), WebRTC voice spike, Cloudinary/S3, GST receipts, multi-file workspace spike, load tests. |
| **90 days** | True bidirectional voice agent, keystroke diff replay, ATS bidirectional sync, 2FA, SOC 2 readiness, cost per session down 40%. |

---

## 9. Hiring plan & budget (indicative, INR annual)

> Ranges are market estimates for India (remote-friendly), **not** offers. Adjust by seniority.

| Seat | Level | Indicative CTC (₹L/yr) |
|---|---|---|
| VP Eng / CTO | Leadership | 60–100 |
| Staff Backend | Staff | 35–55 |
| AI/Voice | Senior/Staff | 30–50 |
| Frontend Interview | Senior | 25–40 |
| Sandbox | Senior | 30–50 |
| Frontend IDE | Senior | 25–40 |
| Payments/Commerce | Senior | 25–40 |
| Security/Compliance | Senior | 30–50 |
| Platform/SRE | Senior | 25–40 |
| Data | Mid/Senior | 20–35 |
| QA Automation | Mid/Senior | 18–30 |
| Real-User QA/Release | Mid | 15–25 |
| **Total (12–13 seats)** | | **≈ ₹3.6–5.5 Cr/yr** |

**Phase hiring (cash-aware):**
- **Phase 1 (now, 5 seats):** VP/CTO, Staff Backend, AI/Voice, Frontend Interview, QA Automation → ~₹1.7–2.5 Cr/yr.
- **Phase 2 (30 days, +4):** Sandbox, Frontend IDE, Security/Compliance, Platform/SRE.
- **Phase 3 (90 days, +3):** Payments, Data, Real-User QA.

---

## 10. Interfaces with Owner & CEOs

| Party | Decides | Team Forge’s obligation |
|---|---|---|
| **Owner** | Budget, hiring, final Go/No-Go | Weekly scorecard; honest risk register |
| **CEO-A (Growth)** | What to sell, which segments, pricing experiments | Only ship what is live-provable; give ETAs, not optimism |
| **CEO-B (Fortress)** | Compliance posture, margin guardrails | Evidence packs; no unverified claims |
| **Sales** | Deals | A “claim → code citation” sheet for every capability |
| **Support** | Tickets | Root-cause within 24h; publish known-issues |

**One rule above all:** *If it isn’t in staging with proof, it doesn’t go in the deck.*

---

## 11. KPIs (Team Forge scorecard)

| KPI | Target |
|---|---|
| P0 open | 0 |
| P1 open | < 5, burn-down daily |
| Voice turn p95 | < 3.5s |
| Session completion | ≥ 99.5% |
| E2E pass rate | ≥ 98% (no flaky gate) |
| Overclaims in copy | 0 |
| Per-session COGS | within CFO target |
| Deploy frequency | ≥ 3/week, rollback < 10 min |
| Mean time to restore | < 30 min |

---

## 12. Owner’s note

> “We don’t need more opinions. We need **owners with names on files**. Team Forge is that org: four squads, one release gate, one truth. The CEOs can argue about the future — Team Forge makes the present real.”

---

*Proposed by the Owner. Next step: approve Phase-1 seats and appoint the VP Engineering.*
