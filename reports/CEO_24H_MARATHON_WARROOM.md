# Progeni Atlas — 24-Hour CEO War Room & Customer Outreach Kit

**Sprint Window:** Saturday 22:30 IST (5 Dec 2026) → Sunday 22:30 IST (6 Dec 2026)  
**Target Release:** Staging PR (`0f5d864..672d1a7` + uncommitted turn-latency tranche) → `https://atlas.progeni.live`  
**Hard Rule:** Zero fabricated metrics, zero invented customer logos, zero unverified claims. Every technical guardrail, route, endpoint, and pricing mechanism below is verified directly against the current repository.

---

## 1. Hour-by-Hour 24h Operations Schedule (Sat 22:30 → Sun 22:30 IST)

### 1.1 Track Definitions & Verification SLAs

| Track | Scope & Ownership | Verification SLA |
| :--- | :--- | :--- |
| **1. DevOps / SRE** | Git index hygiene (keep `reports/` and `backend/scripts/` out of release artifact), GitHub Actions CI (`backend` + `frontend`), Staging deploy, env parity (`JUDGE0_URL`, `GROQ_API_KEY`, `LIVEKIT_*`, `SUPER_ADMIN_EMAILS`), rollback readiness to `0f5d864`. | Staging deploy & health checks green within **2h** of branch push; rollback drill < **10 min**. |
| **2. Backend / Sandbox** | `@require_session_access` authorization enforcement, Judge0 CE vs local subprocess sandbox isolation, HTTP `206` chunked recording stream, Evaluation Contract parity, idempotent `/answer` + `_TTS_AUDIO_CACHE`, LL144 & DPDP API verification. | `pytest backend/tests` **100% pass** (baseline `163` tests) + live Staging API verification within **15 min** of Staging deploy. |
| **3. Frontend / A11y** | `proxy.ts` Edge JWT/role routing + 404 separation, `/pricing` dynamic `/api/packages` & `?pack=` deep-links, `/career` honest empty state, Monaco strict-mode + 3.5s native fallback, `BiometricPrivacyCard`, `/recruiter/interview/[id]/recording`, WCAG / Lighthouse check. | `npm test` (baseline `72` tests), `tsc --noEmit`, `npm run lint` (`0` errors), `npm run build` (`62/62` static pages), Lighthouse Accessibility **>= 0.96**. |
| **4. QA / Playwright** | Author & execute Playwright `.spec.ts` + `@axe-core/playwright` checks against Staging using provisioned test accounts; execute live camera/mic MediaRecorder & 2-turn voice latency checks; validate zero-answer fail-closed gating. | P0 Staging smoke sign-off within **4h** of credential provisioning; zero P0/P1 console or `/api/*` errors at freeze. |
| **5. CEO / Growth** | Configure live Candidate & Recruiter packages in `/super-admin/packages`, verify `sales@progeni.live` / `support@progeni.live` / `privacy@progeni.live`, record 90s demo video on verified Staging, curate 35-target Monday outreach list (20 B2B + 15 T&P), run Sunday 22:00 Freeze Gate. | Demo video locked & outreach queue staged by **Sun 22:00 IST** (strictly gated on QA/SRE Go). |

---

### 1.2 Timeline (Sat 22:30 → Sun 22:30 IST)

| Window (IST) | DevOps / SRE | Backend / Sandbox | Frontend / A11y | QA / Playwright | CEO / Growth |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Sat 22:30 – 00:00**<br>*(T+0h to T+1.5h)*<br>**Index Scrub & Release Branch** | Audit `git diff --cached` (resolve the 24 externally staged files noted in `STAGING_PR_BRIEF_2026-11-29.md`); ensure `reports/` stays untracked; create clean release branch from `672d1a7`. | Review & commit the uncommitted turn-latency tranche (`interview_routes.py`, `useInterviewerSpeech.ts`, `room/page.tsx`, `api.ts`, `BiometricPrivacyCard.tsx`) onto release branch. | Verify `npm test`, `tsc --noEmit --incremental false`, `npm run lint`, and `npm run build` pass cleanly on release SHA. | Draft Staging Test Matrix & Playwright test harness skeleton covering public + role-gated portals. | Audit `WEEKEND_LAUNCH_KIT_2026-12-06.md` demo script and finalize target list of 20 Startup/Enterprise leads + 15 College T&P leads. |
| **Sun 00:00 – 02:00**<br>*(T+1.5h to T+3.5h)*<br>**CI Gate & Staging Deploy** | Push release branch, open Staging PR, confirm GitHub Actions `backend` + `frontend` jobs pass; deploy to **Staging**; confirm `JUDGE0_URL` (non-placeholder), `GROQ_API_KEY`, `LIVEKIT_*` env vars. | Run `pytest backend/tests --strict-markers` in CI; verify MongoDB indexes & seed non-PII demo coding problem + rubrics on Staging. | Run read-only smoke on Staging: `/pricing` (`?pack=` links), `/career` empty state, `/ai-transparency`, `/services`, `/not-a-real-page-404` -> HTTP 404 (per `proxy.ts`). | Verify Staging URL accessibility and confirm anonymous requests to `/candidate/*`, `/recruiter/*`, `/super-admin/*` redirect to `/login?next=...`. | Verify `sales@progeni.live`, `support@progeni.live`, and `privacy@progeni.live` inbox routing and `/contact` mailto/form behavior. |
| **Sun 02:00 – 04:00**<br>*(T+3.5h to T+5.5h)*<br>**Credential Provisioning & Overnight Burn** | Provision isolated Staging accounts (**Candidate**, **Recruiter**, **Super Admin** per §1.3) and deliver credentials securely to QA/Backend. | Verify `@require_session_access` returns `403` for cross-tenant/cross-candidate access on `/recording/stream` and `/code-run`; verify Judge0 CE sandbox execution (`5s` CPU, `256MB` RAM). | Verify Edge `proxy.ts` cross-role redirects (`candidate` blocked from `/recruiter` & `/super-admin`; `recruiter` blocked from `/candidate` & `/super-admin`) and `tp_refresh` token rotation. | Begin Playwright E2E + axe accessibility suite against Staging public + auth login flows. | Rest / async checkpoint on Staging deploy completion. |
| **Sun 04:00 – 08:00**<br>*(T+5.5h to T+9.5h)*<br>**Deep Integration & Latency Audit** | Monitor Staging API logs, memory/disk usage in `backend/recordings/`, and Judge0 container latency/timeouts. | Verify Evaluation Contract parity (`derive_job_context`, `compute_recommendation`, zero-answer `pending` gating) across `/session`, `/scorecard`, `/report`, and list endpoints. | Verify `CodeEditorPane` strict mode (autocomplete off, `progeni-atlas-cyber` theme, `Custom Test Cases` `stdin`, 3.5s native fallback) and `wallet` single `Add Credits` CTA. | Run automated Playwright regressions across Candidate Dashboard, Wallet, Profile, and Recruiter Dossiers/Rubrics. | Configure Staging & Production package definitions in `/super-admin/packages` (Candidate free trial + practice packs; Recruiter & Placement packs). |
| **Sun 08:00 – 11:00**<br>*(T+9.5h to T+12.5h)*<br>**Live Media, Voice & Forensics Sprint** | Verify WebSocket/LiveKit connectivity and `/api/interview/*/recording/chunk` + `/finalize` persistence on Staging. | Inspect `POST /api/interview/<id>/answer` idempotency (`request_id` & `idempotencyKey`) and `_TTS_AUDIO_CACHE` hits on `/speak/stream` (verify English vs Hinglish voice key isolation). | Verify `/recruiter/interview/[id]/recording` player: HTTP `206` range scrubbing, **Question Timeline Jump** bookmarks, **Fast Audit**, and **IDE Keystroke Time-Travel** paste badges. | **Live Device Test:** Run 2 real voice turns + camera/mic `MediaRecorder` in `/candidate/interview/[id]/room`; inspect `window.__progeniAudioTimeline` for `ANSWER_SUBMITTED -> QUESTION_RECEIVED -> speech start` and confirm zero spoken duplicate ack TTS. | Review `window.__progeniAudioTimeline` results and validate real-device UX fluidity for the 90s founder demo. |
| **Sun 11:00 – 14:00**<br>*(T+12.5h to T+15.5h)*<br>**Compliance & Governance Verification** | Verify Staging `SUPER_ADMIN_EMAILS` allowlist and audit log chain integrity (`audit_logs`). | Run API verification on `GET /api/super-admin/data-governance/bias-audit` (`0.80` threshold), `GET /api/super-admin/ll144/notice-preview`, and `POST /api/candidate/privacy/purge-data`. | Audit `/super-admin/data-governance` (counts-only UI) and `/candidate/profile` `BiometricPrivacyCard` purge report modal + toast feedback. | Execute disposable-candidate DPDP purge E2E test: confirm `.webm`/chunks deleted from disk, `proctoring_events` & `resume_vectors` deleted, and `interview_sessions` PII redacted. | Record **90-second Founder Video Demo** on verified Staging (following `WEEKEND_LAUNCH_KIT_2026-12-06.md` §2 shot list) using clean demo session. |
| **Sun 14:00 – 17:00**<br>*(T+15.5h to T+18.5h)*<br>**Bug Triage & Regression Patch Window** | Apply any Staging env/CORS/header hotfixes; keep commit history clean for production promotion. | Fix any P0/P1 backend/sandbox defects found during morning QA; re-run `pytest backend/tests`. | Fix any P0/P1 UI/a11y regressions found by Playwright/axe; re-run `npm test`, `lint`, `tsc`, `build`. | Re-verify all fixed P0/P1 items and execute full regression pass on Staging; run Lighthouse Accessibility check on `/`, `/services`, `/pricing`, `/ai-transparency`. | Review recorded 90s video, verify crisp captions/audio, prepare LinkedIn/Email/WhatsApp outreach drafts (§3) with verified staging/prod URLs. |
| **Sun 17:00 – 20:00**<br>*(T+18.5h to T+21.5h)*<br>**Production Promotion & Rollback Drill** | Tag Staging-verified SHA; execute dry-run rollback check (`0f5d864` fallback documented); promote verified SHA to `https://atlas.progeni.live` upon QA Go. | Verify production health check, MongoDB connectivity, Judge0 CE readiness, and zero 500s on public `/api/packages`. | Run post-deploy read-only smoke on `https://atlas.progeni.live`: `/pricing`, `/career`, `/ai-transparency`, `/services`, `/contact`, `/robots.txt`, `/not-a-real-page-404` -> 404. | Execute non-destructive production smoke (read-only + safe auth gate check); confirm zero console errors and zero unintended GA requests before consent. | Verify live `https://atlas.progeni.live/pricing` renders configured packages cleanly; stage Monday outreach batches. |
| **Sun 20:00 – 22:00**<br>*(T+21.5h to T+23.5h)*<br>**Final Verification & Freeze Prep** | Lock production deploys; archive Staging & Prod SHA logs; enable overnight uptime & error-rate alerting. | Freeze backend PRs; monitor error logs & `/super-admin/cost-insights` metering telemetry for anomalies. | Freeze frontend PRs; confirm `git status` clean (excluding untracked `reports/`). | Deliver signed **QA Go/No-Go Sign-Off** (`0` open P0/P1 blockers, all SLA checks green). | Final review of 90s demo video + Monday 09:00 IST outreach queue. |
| **Sun 22:00 – 22:30**<br>*(T+23.5h to T+24h)*<br>**FREEZE GATE** | **CODE & INFRA FROZEN.** On-call rotation active for Monday launch. | **FROZEN.** | **FROZEN.** | **FROZEN.** Final sign-off logged. | **GO / NO-GO DECISION:** Approve Monday 09:00 IST outbound launch (or hold on P0 blocker). |

---

### 1.3 Staging Credential & Safety Test Plan

1. **Isolated Staging Test Accounts (Provisioned by DevOps/SRE at Sun 02:00 IST):**
   - `staging-cand-01@progeni.test` (`role: candidate`) — standard voice + Monaco coding + recording test.
   - `staging-cand-purge@progeni.test` (`role: candidate`, **disposable**) — dedicated exclusively to testing `POST /api/candidate/privacy/purge-data` so primary test data is preserved.
   - `staging-cand-other@progeni.test` (`role: candidate`) — cross-ownership negative test (must receive `403` on `staging-cand-01` session/recording/code-run).
   - `staging-recruiter@progeni.test` (`role: recruiter`, bound to Staging Org A) — dossier, rubric, Question Timeline Jump, Keystroke Time-Travel verification.
   - `staging-recruiter-orgb@progeni.test` (`role: recruiter`, bound to Staging Org B) — cross-tenant isolation negative test (must receive `403` on Org A sessions).
   - `staging-admin@progeni.live` (`role: super_admin`, added to Staging `SUPER_ADMIN_EMAILS`) — `/super-admin/data-governance`, `bias-audit`, `ll144/notice-preview`, `/super-admin/packages`, `/super-admin/cost-insights`.
2. **Explicitly Prohibited Actions (Never Run on Staging or Production Without Written Approval):**
   - Live Razorpay / UPI real-money checkout, settlements, or refunds.
   - Destructive Super-Admin purges against real/production candidate records.
   - Logging out of the sole active authenticated session if OTP delivery is rate-limited.

---

### 1.4 Sunday 22:00 IST Freeze Criteria (Mandatory Go/No-Go Gate)

All **7** criteria must be **GREEN** at **Sun 22:00 IST** to authorize Monday morning outbound launch:
1. **CI & Build Parity:** GitHub Actions `backend` (`pytest` >= 163 passed, errors-only pylint) and `frontend` (`npm test` >= 72 passed, `tsc` clean, `npm run lint` 0 errors, `npm run build` 62/62 pages) green on the deployed release SHA; `reports/` and `backend/scripts/` absent from release artifact.
2. **Auth & Edge Routing:** `proxy.ts` enforces role isolation across `/candidate`, `/recruiter`, `/super-admin`, and serves `404` for unknown public URLs.
3. **Evaluation & Commerce Parity:** One interview session produces identical role, date, duration, score, and recommendation across `/session`, `/scorecard`, `/report`, and list; zero-answer sessions stay `pending`; `/pricing` paid Buy CTAs deep-link to `/candidate/wallet?pack=<id>` with no preselected paid pack.
4. **Voice Latency & Idempotency:** 2-turn real voice check confirms instant RAM backchannel, caption-only LLM ack (no duplicate spoken ack TTS), English/Hinglish cache isolation, `window.__progeniAudioTimeline` populated, and retry idempotency (`request_id` / `idempotencyKey`).
5. **Sandbox & Recording Security:** `@require_session_access` returns `403` to unauthorized callers on `/recording/stream` and `/code-run`; HTTP `206` range seeking + Question Timeline Jump + IDE Keystroke Time-Travel verified end-to-end; Judge0 CE (or fallback AST/env-stripped sandbox) confirmed active.
6. **Compliance Verification:** Disposable candidate 1-click DPDP purge verified (`200 OK` + disk deletion); `GET /api/super-admin/data-governance/bias-audit` & `ll144/notice-preview` verified (`200 OK`).
7. **Outreach Readiness:** 90-second Founder Demo Video recorded on clean verified build; `/super-admin/packages` populated; `sales@progeni.live` monitored.

---

## 2. Enterprise Trust & Compliance Verification Sheet

Use this sheet verbatim during CTO, CISO, Legal, and Procurement reviews. Every claim maps directly to verified codebase controls.

| Control Domain | Verified Engineering Guardrail | Exact Codebase / Endpoint Citation |
| :--- | :--- | :--- |
| **1. Edge JWT Auth, Role Isolation & 404 Separation** | • Protects `/candidate`, `/recruiter`, `/super-admin`, and `/admin` prefixes via `tp_session` JWT expiry/shape validation.<br>• **Never trusts client-writable `tp_role` cookie** — role is parsed strictly from the JWT payload (and re-verified cryptographically against MongoDB by Flask on every API call).<br>• Performs seamless `tp_refresh` rotation via `POST /api/auth/refresh`.<br>• Strips sensitive URL query parameters (`password`, `pwd`, `pass`, etc.) via redirect.<br>• Enforces strict cross-role separation (`candidate`, `recruiter`/`admin`/`hr`, `super_admin` + `SUPER_ADMIN_EMAILS` allowlist defaulting to `admin@progeni.live`).<br>• **404 Separation:** Public and unknown non-protected paths fall through to Next.js `app/not-found.tsx` (HTTP `404`) rather than leaking/redirecting anonymously to `/login`. | `frontend/web/src/proxy.ts`<br>(`PROTECTED_PREFIXES`, `parseJwt`, `isProtectedPath`, `SUPER_ADMIN_EMAILS`, `config.matcher`) |
| **2. Session-Scoped Recording Stream Privacy & HTTP 206** | • Video upload (`/recording/chunk`), finalization (`/recording/finalize`), and playback (`/recording/stream`) are all gated by `@require_session_access`.<br>• `@require_session_access` authenticates the caller (`_authenticate_request()` + `resolve_user()`), confirms account status is active, loads the `interview_sessions` doc, and grants access **only** to: `super_admin`, candidate owner, recruiter owner, or staff of the owning organization (`org_id`/`orgId`). Unauthorized callers receive **HTTP `403`**.<br>• `stream_recording_response()` sanitizes `session_id` (`_safe_session_id` prevents path traversal) and parses HTTP `Range` (`bytes=start-end`) to serve **HTTP `206 Partial Content`** (`Content-Range`, `Accept-Ranges: bytes`, 64KB chunked streaming; `416` on invalid ranges). | `backend/core/security.py` (`require_session_access`, lines 369–440+)<br>`backend/routes/interview_routes.py` (lines 3574–3639)<br>`backend/app/services/recording_service.py` (`_safe_session_id`, `stream_recording_response`, lines 10–178) |
| **3. AST & Judge0 CE Code Sandbox Isolation** | • Every code submission to `/code-run` passes `@require_session_access` + session ownership verification.<br>• **Pre-execution static security (`validate_code_security`):** Python code is parsed via `ast.walk()` to block dangerous modules (`os`, `sys`, `subprocess`, `socket`, `urllib`, `requests`, `ctypes`, `pickle`, etc.), built-ins (`eval`, `exec`, `compile`, `__import__`, `open`), and dunder traversal (`__subclasses__`, `__globals__`, etc.); JS/TS, C/C++, and Java are checked against restricted system/IO/process patterns.<br>• **Unforgeable Test Harness (`_build_marked_exec_code`):** Injects a per-run 12-char random UUID (`uuid.uuid4().hex[:12]`) into `PASS`/`FAIL` markers so candidate `stdout` cannot spoof `[PASSED]`.<br>• **Isolated Execution:** Production routes to **Judge0 CE** (`judge0_client.py`: isolated, cgroup-limited, networkless container with `5s` CPU, `262,144 KB` memory, `10s` wall limit; placeholder URLs rejected). Dev/fallback subprocess runner strips all host secrets (`JWT_SECRET`, `MONGO_URI`, API keys via `_get_sandboxed_env`) and enforces POSIX `rlimit` (`_posix_preexec`: `2GB` AS, `4s` CPU, `64` FDs, `10MB` FSIZE, `setsid()`). | `backend/app/services/code_execution_service.py` (`validate_code_security`, `_build_marked_exec_code`, `_get_sandboxed_env`, `_posix_preexec`, `execute_sandbox_code`)<br>`backend/sandbox/judge0_client.py` (`_url_is_real`, `configured`, `execute`)<br>`backend/routes/interview_routes.py` (`POST /api/v1/interview-sessions/<session_id>/code-run`, line 3862) |
| **4. DPDP Act 2023 (Sec 12) & GDPR (Art 17) Biometric Erasure** | • Candidates have self-serve 1-click erasure via **`BiometricPrivacyCard`** on `/candidate/profile` ("Purge Biometric & Recording Data" -> confirmation step).<br>• Calls authenticated `POST /api/candidate/privacy/purge-data`, which:<br>  1. Permanently removes `.webm` recordings and chunk parts from disk (`recording_service.purge_session_recording`).<br>  2. Deletes `db.proctoring_events` and `db.resume_vectors` for the candidate.<br>  3. Redacts PII (`candidate_email`, `candidate_name`, `full_name`, `phone`, `history`, `playback_url`, `recording_status: "purged_by_candidate"`) on `db.interview_sessions`.<br>  4. Inserts a fulfilled compliance audit record in `db.candidate_data_deletion_requests` and returns exact deletion counts.<br>• Furthermore, Progeni Atlas **never runs facial analysis, gaze tracking, emotion inference, or voice-biometric identity matching** (`/ai-transparency` §3–4). | `frontend/web/src/components/candidate-profile/BiometricPrivacyCard.tsx`<br>`frontend/web/src/app/candidate/profile/page.tsx`<br>`backend/routes/candidate_routes.py` (`candidate_privacy_purge_data`, line 2512)<br>`backend/app/services/recording_service.py` (`purge_session_recording`, line 180) |
| **5. NYC LL144 Four-Fifths Bias Audit & AEDT Transparency** | • Super-Admin endpoint computes empirical **Selection-Rate Parity** and **Adverse Impact Ratio** against the **Four-Fifths (`0.80`) threshold** across `cohort_tag` (or `program` fallback) over completed/evaluated sessions (`total_score >= 70`, `score >= 70`, `STRONG_HIRE`, or `HIRE`), flagging `adverseImpactViolated: true` when `impactRatio < 0.80` (`totalCandidates >= 5`).<br>• Companion endpoint generates a candidate-ready **10-business-day advance AEDT notice** covering NYC LL144, Illinois AIVIA, and EU AI Act Art 50 (including alternative-assessment and accommodation instructions).<br>• `/super-admin/data-governance` displays counts-only inventory & retention policies (`180d` audio/code, `365d` transcripts, `90d` proctoring flags) with zero PII exposure.<br>• Public `/ai-transparency` publishes the Model Card, Scored vs. Not-Scored table, and 10-working-day human review workflow (`privacy@progeni.live`). | `backend/routes/super_admin_routes.py` (`GET /api/super-admin/data-governance/bias-audit` & `/api/super-admin/bias-audit-extract`, line 3755; `GET /api/super-admin/ll144/notice-preview`, line 3724; `GET /api/super-admin/data-governance`, line 960)<br>`frontend/web/src/app/super-admin/data-governance/page.tsx`<br>`frontend/web/src/app/ai-transparency/page.tsx` |

---

## 3. Ready-to-Send B2B Outreach Templates

> **Pricing & Fact Discipline:** Candidate and recruiter plans on `/pricing` are dynamically loaded from `/api/packages` (managed in Super Admin `/super-admin/packages`). Templates below cite only verified architectural capabilities and published wallet mechanics (`₹1 = 1 Credit · ₹0.50/min`)—never invented discounts, customer logos, or unverified ROI percentages.

---

### Segment A: Startup CTOs & Engineering Managers
**Core Hook:** Live strict-mode Monaco IDE with custom `stdin` + keystroke/paste forensics + sub-second acoustic voice screening—one browser link instead of separate screening calls and coding tests.

#### A1. LinkedIn DM (<= 600 chars)
> Hi {{FirstName}} — noticed you’re scaling engineering at {{Company}}. Quick question: how much senior eng time is currently going into first-round phone screens + separate coding tests?
>
> We built **Progeni Atlas** so candidates complete a 2-way adaptive AI voice screen + **strict-mode Monaco IDE** (autocomplete off, custom `stdin` edge-case runs) + architecture whiteboard in a single link.
>
> Every submission captures **keystroke counts & paste forensics**, and recruiters can scrub directly to each coding turn or weak answer. Happy to set up a scoped 14-day pilot workspace for one open role—open to a 10-min walkthrough this week?

#### A2. Cold Email
**Subject:** Live Monaco (custom `stdin` + paste forensics) + voice screening in one link for {{Company}}

> Hi {{FirstName}},
>
> Most early-stage engineering teams end up stitching together two separate tools for L1 screening: a phone screen to test communication, plus a standalone coding test where you never know if the candidate pasted boilerplate or actually understood the Big-O trade-offs.
>
> **Progeni Atlas** combines both in a single browser room (`/services`):
> - **Low-Latency Voice Interviewer:** Pre-buffered Web Audio backchanneling (sub-30ms acoustic acknowledgements from RAM) paired with cascaded Groq Whisper STT + rubric-conditioned LLM follow-ups so the AI probes *why* a candidate chose an approach.
> - **Strict-Mode Monaco IDE:** Auto-completion disabled across 10 language modes, isolated sandbox execution (Judge0 CE / AST-validated runner), **Default Test Harness** + **Custom `stdin` Test Cases**, and an interactive **Architecture Whiteboard**.
> - **Keystroke Time-Travel & Paste Forensics:** Every coding turn records keystroke counts, paste counts, and character totals—surfaced transparently to your hiring managers inside the recording review workspace.
> - **Deterministic 4-Pillar Scoring:** Every candidate dossier scores Technical Depth (40%), System Architecture (30%), Communication (15%), and Problem Solving (15%) against anchored 0–100 rubrics—never opaque black-box verdicts.
>
> Would you like us to spin up a scoped **14-day Recruiter Pilot** for one of {{Company}}’s active roles so your team can test a live room and review a full dossier?
>
> Best,  
> {{SenderName}}  
> Founder, Progeni Atlas · `sales@progeni.live` · https://atlas.progeni.live/services

#### A3. WhatsApp / Quick Follow-Up
> Hey {{FirstName}}, sharing a quick look at **Progeni Atlas** for {{Company}}’s eng hiring: it runs an adaptive AI voice screen + strict-mode Monaco IDE (no autocomplete, custom `stdin` unit tests) + keystroke/paste forensics in one link. Your team gets an evidence-backed dossier + turn-by-turn code scrubber instead of sitting through repetitive L1 screens. Want me to send a 90s demo video and set up a test role for your team?

---

### Segment B: Enterprise Talent Acquisition / HR Heads
**Core Hook:** HTTP `206` Question Timeline Jump playback + Zero-surveillance integrity + Built-in DPDP Act 2023 (Sec 12) & NYC LL144 Four-Fifths compliance.

#### B1. LinkedIn DM (<= 600 chars)
> Hi {{FirstName}} — as TA teams evaluate AI screening tools, legal/compliance teams are rightly flagging facial/emotion tracking under **NYC LL144**, **EU AI Act**, and India’s **DPDP Act 2023**.
>
> At **Progeni Atlas**, we built compliance into the architecture: **zero facial/gaze/emotion inference**, 1-click DPDP/GDPR candidate biometric erasure, and an empirical **NYC LL144 Four-Fifths (`0.80`) bias-audit endpoint** alongside a public Model Card (`/ai-transparency`).
>
> Recruiters review faster too—with **HTTP 206 Question Timeline Jump** & **Moments of Concern** video seeking. Open to a 15-min compliance & workflow walkthrough?

#### B2. Cold Email
**Subject:** Audit-ready AI technical screening (DPDP 2023 + NYC LL144 + Question Jump playback)

> Hi {{FirstName}},
>
> Many legacy video-interview platforms create two headaches for Enterprise TA and Legal teams: black-box scoring (or facial/emotion inference that triggers regulatory risk) and slow recruiter review of 30-minute candidate videos.
>
> **Progeni Atlas** was engineered to solve both from day one:
> - **Fast Audit Video Review (HTTP `206` Streaming):** Recruiters don’t watch full recordings end-to-end. Use **Question Timeline Jump** bookmarks and **Fast Audit: Moments of Concern** to seek straight to weak turns, code evolution snapshots, or disclosed integrity flags (tab-switch / paste counts).
> - **Zero Surveillance Creep:** Disclosed explicitly on `/ai-transparency`, we **never** run facial analysis, gaze tracking, emotion recognition, or voice-biometric matching.
> - **Built-In DPDP Act 2023 & GDPR Art 17 Control:** Candidates have self-serve 1-click erasure of video binaries, proctoring logs, and resume embeddings—backed by an immutable deletion audit trail.
> - **NYC LL144 & EU AI Act Governance:** Includes an automated **Four-Fifths (`0.80`) Adverse Impact Audit** extract across cohorts, a 10-business-day advance **AEDT Notice** generator, a public **Model Card**, and one-click hiring-manager override logging.
> - **Ecosystem Ready:** Calibrated rubrics by engineering level (Junior → Staff/Manager) and webhook integration hooks (`Greenhouse`, `Lever`, `Workday`, `Ashby`, `BambooHR`, `Slack`).
>
> I’d love to share our **Enterprise Trust & Compliance Sheet** and 90-second product walkthrough with you and your TA Ops / Legal leads. Do you have 15 minutes early this week?
>
> Regards,  
> {{SenderName}}  
> Progeni Atlas · `sales@progeni.live` · https://atlas.progeni.live/ai-transparency

#### B3. WhatsApp / Quick Follow-Up
> Hi {{FirstName}}, quick note from Progeni Atlas—if your TA team is reviewing AI screening tools, we’ve built an audit-ready alternative to legacy video screeners: zero facial/emotion tracking, 1-click DPDP 2023 / GDPR erasure, an automated NYC LL144 Four-Fifths bias audit endpoint, and **Question Timeline Jump** video playback so hiring managers review a dossier in under 2 minutes. Happy to share our compliance sheet & 90s demo!

---

### Segment C: College Training & Placement (T&P) Cells
**Core Hook:** Affordable cascaded AI architecture (`₹1 = 1 Credit · ₹0.50/min` metered billing, dynamic `/pricing` practice packs) + structured 4-pillar dossiers + transparent candidate feedback + DPDP student privacy.

#### C1. LinkedIn DM (<= 600 chars)
> Hi {{FirstName}} — placement season puts huge pressure on T&P teams to run realistic mock technical interviews for hundreds of final-year students before recruiters arrive.
>
> **Progeni Atlas** gives students 24/7 **Practice Drills** (`en-IN` & Hinglish voice support + live Monaco coding) and produces structured **4-pillar dossiers** (Technical Depth, System Design, Communication, Problem Solving) with quote-backed feedback—at cascaded unit economics (`₹0.50/min` metered rate, zero-charge if a session has zero answers) and built-in **DPDP 2023** student data erasure.
>
> Open to running a cohort pilot for your upcoming batch?

#### C2. Cold Email
**Subject:** AI technical mock interviews & cohort placement readiness for {{InstitutionName}} (DPDP-compliant)

> Dear {{FirstName}},
>
> Preparing an entire engineering batch for technical interviews—especially evaluating spoken explanation alongside live coding—is nearly impossible to scale manually during peak placement season.
>
> **Progeni Atlas** helps Training & Placement Cells run structured, realistic technical readiness drives and pre-screening cohorts without enterprise per-seat bloat:
> - **Built for Indian Engineering Cohorts:** Supports `en-IN` and Hinglish conversational voice (`useInterviewerSpeech`), a 10-language browser **Monaco IDE** with custom test cases, and an **Architecture Whiteboard**—accessible from one web link.
> - **Cascaded Cost Efficiency & Transparent Pricing:** Powered by a cascaded streaming pipeline (Groq Whisper STT + rubric-conditioned LLM + Edge/Neural TTS) rather than expensive monolithic voice APIs. Our canonical platform billing is metered at **`₹1 = 1 Credit` (`₹0.50/min`)**, with free trial credits on OTP signup (no card required) and configurable cohort practice packs via `/pricing`.
> - **Structured 4-Pillar Dossiers & Honest Scoring:** Students and placement coordinators get clear `0–100` scorecards across Technical Depth (40%), System Architecture (30%), Communication (15%), and Problem Solving (15%) with quote-backed strengths and gaps—and zero-answer/voided sessions are never artificially scored or billed.
> - **Student Data Sovereignty (DPDP Act 2023):** Every student retains self-serve 1-click erasure over recordings and resume embeddings directly from their profile, with zero facial/emotion tracking.
>
> We are onboarding a limited set of **College Placement Pilot** cohorts this month. Can we set up a 15-minute demo for your T&P team and provide sandbox trial access for your student coordinators?
>
> Warm regards,  
> {{SenderName}}  
> Progeni Atlas · `sales@progeni.live` · https://atlas.progeni.live/pricing

#### C3. WhatsApp / Quick Follow-Up
> Namaste {{FirstName}}, sharing **Progeni Atlas** for {{InstitutionName}}’s placement prep: students can take 24/7 AI voice (`en-IN` / Hinglish) + live Monaco coding mock interviews and receive instant 4-pillar scorecards with quote-backed feedback. Because we use a cascaded pipeline, usage stays student-friendly (`₹0.50/min` canonical rate + free signup trial on `/pricing`) with built-in DPDP 2023 data privacy. Would your T&P cell like to test a free pilot batch this week?
