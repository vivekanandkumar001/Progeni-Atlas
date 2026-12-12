# Progeni Atlas — Master QA Register & 2-CEO Fix Plan
### 5 QA streams · 78 findings · live + code evidence · separate tech team

**Date:** 2026-12-06 IST
**Source baseline:** `HEAD 36e5404` — *“fix(p0): resolve 4-QA live blockers…”* (landed mid-audit by the repo owner)
**Live baseline:** `https://atlas.progeni.live` — **still serving the pre-`36e5404` build**
**Method:** Real-user Chromium on the live site (QA-1) + 4 parallel read-only code audits (QA-2..QA-5). Every claim cites `file:line` or a live DOM/network observation. No fabricated metrics.

> **Critical context:** Source `36e5404` already fixes several live P0s (Home `?pack=` links, hero language tabs, pricing recruiter heading, profile field mapping, Monaco self-host, scorecard `unscored` cache, Razorpay 503 key leak, auto-submit 8s→4s). **The live site has not received that deploy.** So “live broken” ≠ “source broken”. This document tracks both.

---

## 0. Executive verdict

**The product is real. The claims are ahead of the code. The live site is behind the source.**

| Stream | Scope | Critical | High | Medium | Low | Total |
|---|---|---:|---:|---:|---:|---:|
| **QA-1** | Live real-user browser | 1 | 5 | 6 | 5 | **17** |
| **QA-2** | Industry comparison | 2 | 5 | 4 | 1 | **12** |
| **QA-3** | Latency / perf / infra | 2 | 5 | 7 | 3 | **17** |
| **QA-4** | UX / trust / functional | 0 | 5 | 11 | 4 | **20** |
| **QA-5** | Security / compliance | 0 | 3 | 5 | 4 | **12** |
| **TOTAL** | | **5** | **23** | **33** | **17** | **78** |

**Top 10 “do not take money or traffic until fixed”:**
1. **L1** — Home says “MediaPipe Proctoring”; `/services` + `/ai-transparency` say no facial/gaze/emotion. (Source fixed, live stale.)
2. **QA2-001** — ATS “integrations” are webhook stubs; bulk import never sends invites.
3. **QA2-002 / QA5-001** — Unsafe host-subprocess sandbox fallback can be enabled in prod.
4. **P0-1** — `/answer` runs synchronous LLM waterfall; final turn runs scorecard inline (~3–15s).
5. **P0-2** — Scorecard re-generates on reads / cache bypass → LLM COGS + latency storm.
6. **QA5-002** — UPI UTR auto-credits orders when gateway is unreachable (if cap enabled).
7. **QA5-003** — Hardcoded JWT fallback secret in non-prod/mis-set envs.
8. **L2 + QA4-001/002** — Home `?pack=` dead (source fixed); recruiter billing ignores `?pack=`; wallet can open checkout with no valid pack.
9. **L6 + QA2-007/009 + QA4-010** — 6-language “native execution”, “keystroke replay”, and “AI rubric weights” are overclaims.
10. **P0-3/P0-4 + P1-1** — Voice submit blocks on STT (60s server timeout); Judge0 `wait=true` blocks workers up to 30s; TTS threads/10s stalls.

---

## 1. Critical & High register (all 28)

### Critical (5)

| ID | Stream | Problem | Evidence | Live / Source | Fix |
|---|---|---|---|---|---|
| **L1** | QA-1 | Home advertises **“MediaPipe Proctoring”** while `/services` & `/ai-transparency` promise **no facial analysis / gaze / emotion**. | Live home body; `/services`; `/ai-transparency`. | **Live: present. Source: removed.** | Deploy source; replace with “disclosed integrity counters”. |
| **QA2-001** | QA-2 | ATS “integrations” are config/webhook **stubs**; bulk import creates `PENDING_EMAIL` and never sends invites; inbound webhooks only log. | `recruiter_routes.py:2418-2455,2463-2565,2594-2665,2688-2795`; `recruiter/integrations/page.tsx:341-397`. | Both open | Implement real provider APIs or relabel **“Webhook connector (beta)”** and block “auto-invite/sync” claims. |
| **QA2-002** | QA-2 | Code execution falls back to **host subprocess** when Judge0 missing/allowed; AST denylist is not isolation. | `code_execution_service.py:501-760`; `judge0_client.py:45-75`. | Both open | Judge0 mandatory; hard-fail if unavailable; dev-only fallback behind non-prod guard. |
| **P0-1** | QA-3 | `/answer` runs **synchronous LLM waterfall** (assess → bridge fallback → scorecard inline on finish). | `interview_routes.py:2178-2208,2391-2412,2448-2451`. | Both open | Return next question right after assessment; scorecard async job. |
| **P0-2** | QA-3 | **Scorecard regeneration storm**: finish + `/finish` + GET `/scorecard` + contract-expiry all generate; cache bypassed on timeout turns. | `interview_routes.py:1040-1046,1481-1496,2448-2451,2629-2630,869-879`. | Partially fixed (`unscored`) | Single-flight by `session_id+history_hash`; never generate in read-only GET; return cached/`pending`. |

### High (23)

| ID | Stream | Problem | Evidence | Live / Source | Fix |
|---|---|---|---|---|---|
| **L2** | QA-1 | Home `Get 50/100/200 Credits` CTAs link to **bare `/candidate/wallet`** (no `?pack=`). | Live hrefs ×3. | **Live broken; source fixed.** | Deploy. |
| **L3** | QA-1 | Hero **C++/TypeScript tabs do nothing**; editor stays `Solution.py`. | Live click test. | **Live broken; source fixed.** | Deploy. |
| **L4** | QA-1 | **“Watch Interactive Demo”** targets `#live-demo`, anchor missing. | `getElementById('live-demo') === null`. | Both open | Add section or point to `/portfolio#showcase`. |
| **L5** | QA-1/4 | `/pricing` recruiter tab kept candidate h1/banner; recruiter CTAs bare `/recruiter/billing`; billing page ignores `?pack=`. | Live DOM; `pricing/page.tsx:171-177`; `recruiter/billing/page.tsx:41-52`. | Pricing h1/links fixed in source; **billing still ignores pack** | Read `?pack=`, preselect, open confirm; swap h1/banner. |
| **L6** | QA-1/2 | `/services` claims **“Native execution for Python, TypeScript, Java, Go, C++ and Rust”** and **“Keystroke replay”**; backend = Python + JS, snapshots only. | `services/page.tsx:82-87`; `code_execution_service.py:636-760`. | Both open | Ship “Python + JavaScript; 8 languages Coming Soon”; remove “keystroke replay” or build it. |
| **QA2-003** | QA-2 | “Real-time voice” is **turn-based HTTP** STT→LLM→TTS; `BargeInAudioController` exists but isn’t wired in room. | `interview_routes.py:2946-3210,3348-3415`; `BargeInAudioController.ts:1-120`. | Both open | Label turn-based honestly short-term; duplex streaming on roadmap. |
| **QA2-004** | QA-2 | **Hinglish STT hardcoded `language="en"`** while TTS offers Hinglish voice. | `interview_routes.py:3006-3010,3389-3396`; `stt_service.py:31-75`. | Both open | Pass session language end-to-end; test `en-IN`/Hinglish accuracy. |
| **QA2-005** | QA-2 | Proctoring is **counter-only**, materially below HackerRank/CodeSignal/Codility; only honest if positioned as integrity signals. | `useInterviewProctoring.ts:3-175`; `interview_routes.py:3423-3475`. | Positioning gap | Position as “integrity signals, not proctored exam”; no comparative proctoring claims. |
| **QA2-006** | QA-2 | **No visible/hidden test model**; grading counts harness `PASSED/FAILED` markers, no per-case weights/IDs. | `interview_routes.py:3703-3748`; `code_execution_service.py:171-190,560-607,704-744`. | Both open | Structured test-case model (visible/hidden, weight, expected); per-case results. |
| **QA2-007** | QA-2 | **Single-file only**, no multi-file/project tasks; subprocess path only Python/JS. | `code_execution_service.py:301-360,636-760`. | Both open | Multi-file workspace + per-language runtime matrix (30-day). |
| **P0-3** | QA-3 | Voice submit waits on recorder stop (≤1.5s) + client STT race; **server Groq timeout 60s**. | `room/page.tsx:232-273,822-847`; `stt_service.py:112-124`. | Both open | Prefer browser transcript; server STT fallback only; timeout 3–5s. |
| **P0-4** | QA-3 | **Judge0 `wait=true`** blocks worker; HTTP 30s, wall 10s, local fallback 5–8s. | `code_execution_service.py:302-337,429-730`; `judge0_client.py:27,122-168`. | Both open | Async submit + poll/webhook; queue with per-session concurrency. |
| **P1-1** | QA-3 | TTS blocks/threads: per-request edge-tts thread, 10s first-byte wait, 7s Gemini, per-call OpenAI client. | `interview_routes.py:2823-2847,2894-2970,3059-3168`. | Both open | Shared async client; total first-byte budget 3s; no per-request threads. |
| **P1-2** | QA-3 | STT/TTS routes do **extra `find_one`** per call on hot voice path. | `interview_routes.py:3059-3073,3185-3199,3374-3396`. | Both open | Pass loaded session/org ids from auth context. |
| **P1-3** | QA-3 | **Unpooled HTTP clients** for Gemini/OpenRouter health, Ollama, Groq STT, Gemini TTS, OpenAI TTS. | `llm_service.py:455,603,624,643,661`; `stt_service.py:112-118`; `interview_routes.py:2901-2919,2952-2963`. | Both open | One shared `httpx.Client`/AsyncClient + explicit timeouts. |
| **QA4-001** | QA-4 | Recruiter billing **ignores `?pack=`**, defaults to `1000` → wrong-purchase risk. | `recruiter/billing/page.tsx:41-52,201,473`. | Both open | `useSearchParams`, map pack, confirm step. |
| **QA4-002** | QA-4 | Wallet **opens checkout even when deep-link pack doesn’t match**; no-selection guardrails thin. | `wallet/page.tsx:73-75,126-138,333-337,940-947`. | Both open | No auto-open on mismatch; disable pay until valid selection. |
| **QA4-003** | QA-4 | **Void/zero-turn sessions show “report being assembled”** (implies it will appear). | `report/page.tsx:114-129,218-249`; `interview_routes.py:2544-2593,1296-1311`. | Both open | Honest terminal state: “No scorecard — no answers submitted.” |
| **QA4-004** | QA-4 | Lobby collapses non-auth failures into **reload loop**. | `lobby/page.tsx:101-145,229-256`. | Both open | Map 403/404/409 to actionable routes. |
| **QA4-005** | QA-4 | **“Save Profile” does not persist skills**; add/remove is optimistic with no rollback. | `profile/page.tsx:125-136`; `useCandidateProfileData.ts:214-247,291-333`. | Both open | Save skills in profile or label “auto-saved”; rollback on failure. |
| **QA5-001** | QA-5 | **Prod host-subprocess fallback** enableable via `ALLOW_HOST_CODE_FALLBACK=true`. | `code_execution_service.py:441-520`. | Both open | Remove override; fail closed. (Dup of QA2-002.) |
| **QA5-002** | QA-5 | **UPI UTR auto-credit** on gateway unreachable for small orders if cap enabled. | `billing_routes.py:273-288,851-895`. | Both open | Never auto-credit on unreachability; `pending_verification` + signed confirmation. |
| **QA5-003** | QA-5 | **Hardcoded JWT fallback secret**; prod boot blocks missing only when `APP_ENV=production`. | `security.py:51-58`; `app.py:43-55`. | Both open | Remove fallback; fail closed in all non-local envs; rotate secrets. |

---

## 2. Medium register (33)

| ID | Stream | Problem | Evidence | Fix |
|---|---|---|---|---|
| **L7** | QA-1 | 401 console noise (`/api/auth/me`, `/api/auth/refresh`) on public pages. | Live console. | Gate probe / expected-401 handling. |
| **L8** | QA-1 | `/register` role cards are `<div onClick>` — no role/tabindex/keyboard. | Live DOM; `register/page.tsx:900-940`. | `<button>`/`<a>` + focus + `aria`. |
| **L9** | QA-1 | Home H1 `textContent` concatenates “interviewbefore” (split spans). | Live DOM. | Explicit spaces / `aria-label`. |
| **L10** | QA-1 | `/api/health` shows **Qdrant `mock_fallback`** with error. | Live API. | Real Qdrant or loud fail + alert. |
| **L11** | QA-1 | Package copy overclaims (“Python, C++, JS”; “Full Multi-Modal Proctoring Simulation”). | Live `/api/packages`. | Align DB feature copy to reality. |
| **L15** | QA-1 | **HSTS header absent** on production. | Live headers. | `max-age=63072000; includeSubDomains; preload`. |
| **QA2-008** | QA-2 | Recordings on **local disk / `/tmp`**, no durable storage/lifecycle. | `recording_service.py:12-79,81-268`. | Object storage + signed URLs + lifecycle. |
| **QA2-009** | QA-2 | **Keystroke replay not implemented**; only snapshots/bookmarks. | `interview_routes.py:3580-3615,3650-3673`. | Capture editor events + replay UI, or stop claiming. |
| **QA2-010** | QA-2 | Compliance claims exceed enforcement (retention/DSR/audit). | `privacy/page.tsx:120-210`; `recording_service.py:52-79,270-309`. | Claim↔control matrix; implement or soften. |
| **QA2-011** | QA-2 | Mixed **AI recommendation artifacts** stored alongside score-derived recommendation. | `scoring_contract.py:164-257`; `interview_routes.py:1273-1299`. | Store only score-derived + explicit human override. |
| **P1-4** | QA-3 | Prefetch decodes full TTS + streaming path → duplicate work; unbounded buffer cache. | `useInterviewerSpeech.ts:395-421,447-631`; `room/page.tsx:888-901`. | One representation + LRU/size cap + in-flight dedupe. |
| **P1-5** | QA-3 | VAD RAF allocates `Uint8Array`/`Float32Array` **every frame**. | `vad.ts:144-271`. | Reuse arrays; throttle 20–30Hz; pause when hidden. |
| **P1-6** | QA-3 | Recording chunks **no retry/manifest**; finalize fixed 600ms race. | `useInterviewSessionRecorder.ts:48-156`; `recording_service.py:95-164`. | IndexedDB outbox + retry + server chunk manifest/ack. |
| **P1-7** | QA-3 | GET `/state`/contract has **side effects** (question gen, scorecard on expiry). | `interview_routes.py:770-808,810-893,1807-1824`. | Make GETs side-effect free; move to transition worker. |
| **P1-8** | QA-3 | Repeated `$or` session lookups; `session_id` index not explicit. | `interview_routes.py` many; `db.py:332-343,392-401`. | Canonical key + single indexed field; pass `session_doc`. |
| **P1-9** | QA-3 | TTS cache **unbounded bytes**, clear-all at 500 entries. | `interview_routes.py:2791,2887-2892`. | LRU with max-bytes + TTL; Redis for multi-worker. |
| **P2-1** | QA-3 | API proxy **buffers whole request body** (`arrayBuffer()`). | `api/[...path]/route.ts:70-121`. | Stream body/response; size limits; bypass for media. |
| **QA4-006** | QA-4 | Raw **Razorpay/server errors** surfaced to users. | `wallet/page.tsx:264-267,296-305,323-331,388-392`. | Map error codes to safe copy. |
| **QA4-007** | QA-4 | Mixed **INR / credits / client-side bonus** messaging. | `wallet/page.tsx:509-527,860-884,1099-1125`. | Credits primary, server-ledger truth; label bonuses. |
| **QA4-008** | QA-4 | Recruiter billing uses **hardcoded default packs** + rate copy; encoding artifacts. | `recruiter/billing/page.tsx:34-52,270-279,496-532`. | Load packs first; shared formatters. |
| **QA4-009** | QA-4 | **Status taxonomy conflict** (“Missed” vs Selected/Completed). | `CandidateDossierModal.tsx:55-88`; `CandidateDossiersSection.tsx:215-251`. | Canonical pipeline vs outcome vs attendance states. |
| **QA4-010** | QA-4 | “Configure AI Rubric” modal **exposes no weights**; backend enforces 100%. | `CreateJobModal.tsx:24-47`; `recruiter_routes.py:1973-1986,2054-2063`. | Add weight editors or rename. |
| **QA4-011** | QA-4 | Bulk scheduling claims **“non-conflicting slots”** without visible enforcement; no CSV/PII warning. | `BulkSchedulingModal.tsx:59-76`. | Show “proposed vs confirmed”; add limits/warnings. |
| **QA4-012** | QA-4 | Data-governance claims **“privacy workflow”** but page is summary-only. | `super-admin/data-governance/page.tsx:100-105`. | Link workflow/audit or soften claim. |
| **QA4-013** | QA-4 | Super-admin **“Join Viewer Room”** links to candidate room route. | `super-admin/interviews/page.tsx:507-514,595`. | Dedicated admin viewer route. |
| **QA4-014** | QA-4 | **“100% AUTOMATED” vs “No verdict from the machine. Ever.”** contradiction. | `Hero.tsx:15-37`; `page.tsx:73`. | “Automated capture/scoring assist; human decides.” |
| **QA4-015** | QA-4 | **“12/12 Automated Tests Passed”** unsubstantiated marketing badge. | `page.tsx:620`. | Remove or date/scope/link. |
| **QA4-016** | QA-4 | Misc **a11y semantics** (icon-only CTA, loading/error text-only). | `Hero.tsx:56-63`. | aria-labels, focus, `aria-live`. |
| **QA5-004** | QA-5 | **Recording retention claim not enforced**; job doesn’t purge recording files/URLs. | `privacy/page.tsx:128-135`; `retention.py:63-150`. | Recording TTL in retention job. |
| **QA5-005** | QA-5 | **Erasure incomplete**: misses users/resumes/notifications/billing. | `candidate_routes.py:2554-2625`; `super_admin_routes.py:3897-3946`. | Per-collection erasure matrix + report. |
| **QA5-006** | QA-5 | Interview GET returns **raw session doc** to recruiter/admin. | `interview_routes.py:78-116`. | Least-privilege DTO. |
| **QA5-007** | QA-5 | Webhooks **500 when secret missing**; no timestamp replay window. | `billing_routes.py:412-458,917-955`. | 503/404 + alerting + timestamp tolerance. |
| **QA5-008** | QA-5 | Inconsistent **tracebacks/raw errors** in responses/logs. | `app.py:270-277`; `auth_routes.py:153-155,251-253`. | Central exception handler + redaction. |

---

## 3. Low register (17)

| ID | Stream | Problem | Evidence | Fix |
|---|---|---|---|---|
| **L12** | QA-1 | `/services` sends candidates to `/recruiter/dossiers` / `/recruiter/rubrics`. | Live hrefs. | Route to candidate practice. |
| **L13** | QA-1 | Credit↔minute rule not explicit in package copy. | `/api/packages`. | Add “1 credit = 2 min”. |
| **L14** | QA-1 | Authenticated live E2E not executed (no staging creds). | — | Provision disposable accounts. |
| **L16** | QA-1 | CSP `script-src` includes `'unsafe-inline'`. | Live CSP. | Nonce/hash policy. |
| **L17** | QA-1 | `/login` shows 3×401 console errors. | Live console. | Same as L7. |
| **QA2-012** | QA-2 | Avatar is **static photo + CSS bars** (honestly labeled). | `AIAvatarViewport.tsx:19-35,140-205`. | Keep disclosure; no avatar claims. |
| **P2-2** | QA-3 | Reconnect interval 3s while disconnected (bounded). | `room/page.tsx:1306-1338`. | Exponential backoff. |
| **P2-3** | QA-3 | TTS stream accumulates full audio in memory while streaming. | `interview_routes.py:3152-3168`. | Temp spool / bounded cache. |
| **P2-4** | QA-3 | Question generation can run LLM on read. | `interview_routes.py:770-807`. | Generate at session creation only. |
| **QA4-017** | QA-4 | Profile dual-case mapping is safe; resume parse errors not surfaced. | `useCandidateProfileData.ts:54-81`. | Surface resume parse status. |
| **QA4-018** | QA-4 | Room mic-death / VAD / LiveKit repair needs runtime validation. | `room/page.tsx:1461-1545`. | Add runtime QA matrix. |
| **QA4-019** | QA-4 | Score math guards are good (positive). | `interview_routes.py:351-417,971-1118`. | Keep regression tests. |
| **QA4-020** | QA-4 | Role cookies/redirects server-side (positive); stale local profile risk. | `auth_routes.py:331-347`. | Keep API authoritative; test. |
| **QA5-009** | QA-5 | Frontend proxy is UX-only (no signature verify) by design. | `proxy.ts:7-13,31-46`. | Test all sensitive API routes decorated. |
| **QA5-010** | QA-5 | PII logging risk in raw prints/tracebacks. | `auth_routes.py:85,240,315,744`. | Structured redacting logger. |
| **QA5-011** | QA-5 | Sandbox marker hardening is good (positive). | `code_execution_service.py:132-151`. | Keep; sign structured results. |
| **QA5-012** | QA-5 | “Independent bias audit renewed” stronger than evidence. | `ai-transparency/page.tsx:112-120`. | Reword to “tooling provided; third-party audit required”. |

---

## 4. Live vs Source reconciliation (deploy drift)

| Item | Live `atlas.progeni.live` | Source `36e5404` |
|---|---|---|
| Home “MediaPipe Proctoring” | ❌ present | ✅ removed |
| Home `?pack=` CTAs | ❌ bare wallet | ✅ deep-linked |
| Hero C++/TS tabs | ❌ dead | ✅ wired |
| `#live-demo` demo CTA | ❌ dead | ❌ still dead |
| Pricing recruiter h1/banner | ❌ candidate copy | ✅ conditional h1 |
| Recruiter `?pack=` on billing | ❌ ignored | ❌ ignored |
| `/services` 6-language + replay claims | ❌ overclaim | ❌ overclaim |
| `/register` role cards | ❌ `<div>` | ❌ `<div>` |
| 401 console noise | ❌ 2–3 errors | ❌ still fires |
| Profile field mapping | n/a | ✅ dual-case |
| Monaco self-host | ❌ CDN/CSP | ✅ `public/monaco` |
| Scorecard `unscored` cache | ❌ bypass | ✅ partial fix |
| Razorpay 503 key leak | ❌ leaks env names | ✅ safe copy |
| Auto-submit delay | 8s | 4s (still +0.8s VAD) |
| Dossier math NaN | ❌ | ✅ fixed |
| Qdrant health | ❌ `mock_fallback` | runtime |
| HSTS | ❌ absent | runtime |

**Release action #1:** promote `36e5404` through CI + staging smoke + live smoke before any further copy changes. **Then** fix the still-open items.

---

## 5. The 2-CEO Boardroom — Round 2 (evidence-driven)

**Owner:** “We ran 5 QA streams. 78 findings. Aarav, Meera — same rule: each second is a year. Give me your read.”

### CEO-A — Aarav Mehta (Blitzscale Growth)
> “The good news: source already fixed 8 P0s — we’re one deploy from a much better live site. The bad news: we are **selling stubs**. ATS says Greenhouse/Lever/Workday but bulk import sends zero emails (`PENDING_EMAIL`). Services says six languages; we run two. Pricing says packs but recruiter billing ignores `?pack=`. That’s not growth — that’s chargebacks.”
>
> **Riya (Growth):** “Home `?pack=` is fixed in source. Deploy it today. The recruiter tab still needs billing deep-link; that’s the exact moment of purchase.”
> **Dev (Product):** “We can’t ship ‘duplex voice’ or ‘keystroke replay’ in 24h. Cut the claim, keep the feature on Roadmap.”
> **Kabir (Velocity):** “Scorecard regeneration storm is burning money on reads. Fix single-flight before paid traffic.”

### CEO-B — Meera Iyer (Fortress Trust & Margin)
> “I’ll say the uncomfortable part: **our compliance copy is ahead of our controls.** Privacy says 12-month recording retention; the retention job never deletes recordings. Erasure claims cover sessions but not resumes, notifications, or profile. And `ALLOW_HOST_CODE_FALLBACK=true` can run candidate code on the API host. That is not a bug list — that’s a liability register.”
>
> **Arjun (CTO/Security):** “Kill the host fallback, kill the UTR auto-credit, remove the hardcoded JWT secret. Those three are non-negotiable.”
> **Nisha (CFO):** “The scorecard cache bypass alone is unbounded LLM COGS per read. Fix it before we scale reads.”
> **Farah (Compliance):** “The fix isn’t ‘write more policy’. It’s **claim ↔ code citation or delete the claim**. And the retention/erasure matrix must be real.”

### The fight: “Deploy now” vs “Harden first”
- **Aarav:** “Deploy `36e5404` immediately. Every hour live is losing revenue and trust.”
- **Meera:** “Deploy only after the rollback path + staging auth smoke. Then patch the remaining truth gaps in the same window.”
- **Owner:** “Both. Deploy `36e5404` behind the release gate **today**, then run a 24h truth-and-reliability sprint. We do not launch paid traffic on a build that contradicts itself.”

---

## 6. Owner rulings (binding)

1. **Truth before traffic.** No paid acquisition until every public claim maps to code or says `Coming Soon`. (Aarav accepts.)
2. **Deploy `36e5404` through the gate.** CI green → staging smoke → 2-turn real voice → auth E2E → rollback tag. (Meera owns gate.)
3. **Cut overclaims, not features.** Six languages → Python + JS live, 8 `Coming Soon`. Keystroke replay → “code snapshots” until real. ATS → “Webhook connector (beta)” until invites actually send.
4. **Security fail-closed.** Remove host sandbox fallback, UTR auto-credit, and hardcoded JWT secret before any enterprise pilot.
5. **Money must reconcile.** Recruiter billing must read `?pack=`; wallet must never open checkout without a valid pack; receipts must state GST treatment.
6. **Terminal states must be honest.** Void/zero-turn sessions say “No scorecard — no answers submitted”, never “being assembled”.
7. **Compliance = moat, but only if true.** Ship retention TTL + erasure matrix + claim↔code sheet, or soften the claims.
8. **One tech org owns execution.** Team Forge (see §9) — CEOs set priorities, Team Forge owns code and release.

---

## 7. Phased fix plan (Owner-resolved)

### P0 — “Stop the bleeding” (0–8h)
| # | Work | Owner (Team Forge) | Exit |
|---|---|---|---|
| 1 | Deploy `36e5404` via CI + staging + rollback tag | Delta + QA Guild | Live smoke green |
| 2 | Kill host sandbox fallback override | Bravo + Charlie | Prod fail-closed |
| 3 | Remove UTR auto-credit on unreachable gateway (default 0) | Charlie | No credit without signed confirmation |
| 4 | Remove hardcoded JWT fallback secret | Charlie | Boot fails without secret |
| 5 | Fix `#live-demo` dead CTA; register role cards → buttons | Alpha + QA Guild | Keyboard pass |
| 6 | Recruiter billing `?pack=` + candidate wallet guardrails | Charlie | No wrong/default pack purchase |
| 7 | Void/zero-turn report terminal state | Alpha | Honest terminal copy |
| 8 | Remove “12/12 tests”, reconcile “100% automated” copy | Charlie | Claim↔code sheet signed |
| 9 | HSTS + Qdrant fail-loud alert | Delta | Headers + alert |
| 10 | Stop `/services` 6-language + keystroke-replay claims | Bravo | Copy matches code |

### P1 — “Reliability & trust” (8–24h)
| # | Work | Owner | Exit |
|---|---|---|---|
| 11 | Scorecard single-flight async; remove generation from GET/contract | Alpha + Delta | No LLM on read; p95 finish drop |
| 12 | `/answer` returns after assessment; async final scorecard | Alpha | Final-turn tail −3–15s |
| 13 | Bound STT: browser transcript first, server timeout 3–5s | Alpha | No 60s worker stall |
| 14 | Judge0 async submit/poll + queue | Bravo + Delta | No 30s worker block |
| 15 | TTS shared client + 3s first-byte budget + LRU-bytes | Alpha | p95 first-audio down |
| 16 | Recording chunk retry/outbox + finalize manifest | Alpha | No lost 10s chunks |
| 17 | Register a11y + 401 noise + H1 spacing | QA Guild + Charlie | axe + console clean |
| 18 | Session DTO minimization + central error handler | Charlie | No raw doc/traceback |

### P2 — “7-day hardening”
| # | Work | Owner |
|---|---|---|
| 19 | Retention TTL for recordings + erasure matrix + per-collection report | Charlie + Delta |
| 20 | ATS truth: relabel beta **or** implement invite dispatch + idempotent inbound | Charlie + Delta |
| 21 | Hinglish end-to-end (pass language, remove `en` hardcode) | Alpha |
| 22 | Recruiter status taxonomy + rubric weight UI + bulk-scheduling claims | Alpha + QA Guild |
| 23 | Super-admin viewer route + data-governance workflow link | Charlie |
| 24 | Recruiter billing packs from server, remove hardcoded defaults | Charlie |
| 25 | MongoDB `session_id` index + pass `session_doc` through hot paths | Delta |
| 26 | Package/API copy sync (C++, proctoring, credits↔minutes) | Charlie |

### P3 — “30-day industry parity”
- 8 language harnesses + hidden/visible test model + multi-file workspace.
- Async Judge0 + container isolation; object storage (S3/Cloudinary) + signed URLs.
- True streaming voice spike (VAD + streaming ASR/LLM/TTS) behind flag.
- Keystroke event capture + replay UI (or permanent honest label).
- GST/tax invoices; real ATS OAuth/invite/sync (or stay beta).
- 2FA; SOC 2 readiness; cost/session −40%.

### P4 — “90-day moat”
- Duplex voice agent, neural avatar (only if consent/latency/cost solved).
- LL144 independent audit tooling + evidence pack.
- Enterprise SSO, data residency, SOC 2 Type I.
- Multi-file project assessments + framework graders.

---

## 8. Release gate (no exceptions)

1. **CI parity:** backend `pytest` + frontend `npm test/tsc/lint/build` green.
2. **Auth E2E:** candidate + recruiter + super-admin Playwright + axe.
3. **Real device:** 2-turn voice, mic-kill recovery, recording 206 playback.
4. **Money:** `?pack=` candidate + recruiter, no auto-credit, ledger labels, receipt.
5. **Truth:** claim↔code sheet signed by Charlie; zero overclaims.
6. **Security:** sandbox fail-closed, no secret leakage, HSTS.
7. **Rollback:** tagged previous SHA; drill < 10 min.

---

## 9. Separate tech team — “Team Forge” (summary)

Full design: **`reports/TECH_TEAM_ORG_DESIGN_2026-12-06.md`**

- **13 seats, 4 squads + QA guild**, reports to Owner (or appointed CTO).
- **Alpha** — interview core & voice · **Bravo** — code/IDE · **Charlie** — trust/commerce/compliance · **Delta** — platform/data/SRE · **QA Guild** — automation + real-user.
- **Mandate:** production truth, reliability, security/compliance, release discipline, bounded COGS, speed.
- **Phase-1 hires (5):** VP/CTO, Staff Backend, AI/Voice, Frontend Interview, QA Automation (~₹1.7–2.5 Cr/yr).
- **Operating model:** 09:00 war room, 18:00 release gate, DoD includes live proof + copy audit.
- **Rule:** *If it isn’t in staging with proof, it doesn’t go in the deck.*

---

## 10. Evidence index (all reports)

- `reports/QA1_LIVE_USER_AUDIT_2026-12-06.md` — live browser, 17 findings.
- `reports/QA2_INDUSTRY_COMPARISON_2026-12-06.md` — industry gaps, 12 findings.
- `reports/QA3_LATENCY_PERF_2026-12-06.md` — latency/infra, 17 findings.
- `reports/QA4_UX_TRUST_FUNCTIONAL_2026-12-06.md` — UX/functional, 20 findings.
- `reports/QA5_SECURITY_COMPLIANCE_2026-12-06.md` — security/compliance, 12 findings.
- `reports/TECH_TEAM_ORG_DESIGN_2026-12-06.md` — Team Forge.
- `reports/OWNER_2CEO_DEEP_TIME_24H_PLAN_2026-12-06.md` — prior deep-time doctrine (still valid).

---

*Filed by the Owner. Both CEOs and Team Forge are bound to this register. Any claim not in this document does not exist until it has a code citation.*
