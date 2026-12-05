# Progeni Atlas — Weekend Launch Kit (6 Dec 2026)

**Owner:** Growth & GTM Architecture  
**Product Target:** `https://atlas.progeni.live` (currently gated on Staging PR `0f5d864..672d1a7` + uncommitted Turn Latency tranche)  
**Source-of-Truth Verification:** Every capability, route, endpoint, pricing mechanism, and compliance control in this kit is verified directly against `backend/`, `frontend/web/src/`, and `reports/STAGING_PR_BRIEF_2026-11-29.md`. Zero metrics, customer logos, or unimplemented features are fabricated.

---

## 1. Verified Product Capabilities Matrix

| Capability | Verified Engineering Implementation | Real Route / Endpoint | Production & Staging Status |
| :--- | :--- | :--- | :--- |
| **Sub-30ms Acoustic Backchanneling + RAM TTS Pre-Buffering** | `useInterviewerSpeech.ts` pre-decodes 17 English & Hinglish studio voice assets (`got_it`, `makes_sense`, `hinglish_got_it`, `thinking_bridge`, etc.) into a shared Web Audio `AudioBuffer` RAM cache (`globalAudioBufferCache`) for `< 2ms` hardware `source.start(0)` playback (`playInstantBackchannel` triggered on answer submit in `room/page.tsx`). `prefetchAudio()` pre-decodes upcoming TTS into RAM under voice-scoped keys (`tts:${textHash}:${effectiveVoice}`). Backend `/speak/stream` & `/speak` share `_TTS_AUDIO_CACHE` via `_tts_cache_key()`. Supports Telephonic Full-Duplex Barge-In (`TelephonicBargeInController`) and MediaSource MP3 streaming (`~150–400ms` first byte on cache miss). Public `/services` advertises `< 280ms` vocal response latency across `25+` languages. | `/candidate/interview/[id]/room`<br>`POST /api/interview/<session_id>/speak/stream`<br>`POST /api/interview/<session_id>/answer` | **Local-Verified / Staging-Gated:** Uncommitted latency tranche skips duplicate LLM ack TTS when a next question exists, aborts timed-out STT uploads at 3,000ms, and logs `window.__progeniAudioTimeline`. Requires 2-turn real-device staging check before prod promotion. |
| **Live Monaco IDE w/ Custom `stdin` Unit Tests & Keystroke/Paste Forensics** | `CodeEditorPane.tsx` embeds `@monaco-editor/react` (`progeni-atlas-cyber` theme) in Strict Interview Mode (autocomplete, snippets, parameter hints, and inline suggestions disabled; 3.5s automatic native editor fallback). Supports 10 language modes in the selector (`Python 3.11`, `TypeScript 5.0`, `JS ESNext`, `Java 21`, `C++ 20`, `C17`, `Go 1.22`, `Rust 2021`, `C# .NET 8`, `SQL`; 6 core runtimes highlighted on `/services`). Dual execution modes: **Default Test Harness** (UUID-marked unforgeable `[PASSED]`/`[FAILED]` markers in `code_execution_service.py`) and **Custom Test Cases** (`stdin` / `custom_input`). Runs on Judge0 CE (5s CPU / 256MB RAM / 10s wall) or AST-validated, env-stripped local subprocess sandboxes. Tracks `keystrokeCount`, `pasteCount`, `totalPastedChars`, and op `timeline`; `onDidPaste` (>60 chars or multiline) triggers a disclosed candidate notice and logs a `paste_event` counter + turn snapshot in `codeTimeline`. | `/candidate/interview/[id]/room` (Code Editor tab)<br>`POST /api/v1/interview-sessions/<session_id>/code-run` | **Implemented & Tested:** `code_execution_service.py` + `CodeEditorPane.tsx` in codebase; requires authenticated staging smoke test with live session. |
| **HTTP 206 Seekable Video Archival + Question Timeline Jump** | `useInterviewSessionRecorder.ts` captures `MediaRecorder` (`video/webm;codecs=vp8,opus` / `vp9,opus` / `mp4` fallback at 1.2 Mbps video + 128 kbps audio), uploads 10-second chunks, and finalizes with `durationSeconds` and `questionBookmarks`. `recording_service.py` merges chunks and serves `stream_recording_response()` with HTTP `Range` parsing, returning **HTTP `206 Partial Content`** (`Content-Range`, `Accept-Ranges: bytes`, 64KB chunked reads; `416` on invalid ranges). `/recruiter/interview/[id]/recording` renders a 1x/1.25x/1.5x HTML5 player with **Question Timeline Jump** pills, **Fast Audit: Jump to Moments of Concern** (weak answers & proctoring flags), **IDE Keystroke Time-Travel & Code Evolution** turn scrubber, and clickable transcript timestamps. | `/recruiter/interview/[id]/recording`<br>`POST /api/interview/<session_id>/recording/chunk`<br>`POST /api/interview/<session_id>/recording/finalize`<br>`GET /api/interview/<session_id>/recording/stream` | **Local-Tested / Staging-Gated:** Covered by `backend/tests/test_recording_service.py` (commits `3e5185d`, `672d1a7`). Requires real camera/mic staging check. |
| **1-Click DPDP Act 2023 / GDPR Biometric Erasure** | `BiometricPrivacyCard.tsx` (on `/candidate/profile`) gives candidates a self-serve **"Purge Biometric & Recording Data"** control with explicit confirmation under India's **DPDP Act 2023 (Sec 12)** and **EU GDPR (Art 17)**. `candidate_privacy_purge_data()` permanently deletes disk video/chunk binaries via `recording_service.purge_session_recording()`, deletes `proctoring_events` and `resume_vectors`, redacts PII (`candidate_email`, `candidate_name`, `full_name`, `phone`, `history`, `playback_url`) on `interview_sessions`, logs a fulfilled receipt in `candidate_data_deletion_requests`, and returns exact deletion counts. Separately, `/ai-transparency` & `/services` guarantee **no facial mesh, gaze tracking, emotion inference, or voice-biometric identity matching** is ever run. | `/candidate/profile` (`BiometricPrivacyCard`)<br>`POST /api/candidate/privacy/purge-data` | **Implemented / Staging-Gated:** Ready for staging verification using a disposable test candidate account. |
| **NYC LL144 Four-Fifths Bias Audit Endpoint & AEDT Governance** | `super_admin_bias_audit_extract()` computes empirical Selection-Rate Parity and Adverse Impact Ratio against the **Four-Fifths (`0.80`) threshold** across `cohort_tag` (or `program` fallback) on completed/evaluated sessions (`score >= 70` or `HIRE`/`STRONG_HIRE`), flagging `adverseImpactViolated: true` when `impactRatio < 0.80` (`totalCandidates >= 5`). Companion `super_admin_ll144_notice_preview()` generates a candidate-ready 10-business-day advance AEDT notice (NYC LL144, Illinois AIVIA, EU AI Act Art 50). `/super-admin/data-governance` enforces counts-only inventory & retention policy visibility (`180d` audio/code, `365d` transcripts, `90d` proctoring flags). Public `/ai-transparency` publishes the Model Card, non-scored attributes, and 10-working-day human review process (`privacy@progeni.live`). | `/super-admin/data-governance`<br>`/ai-transparency`<br>`GET /api/super-admin/data-governance/bias-audit`<br>`GET /api/super-admin/bias-audit-extract`<br>`GET /api/super-admin/ll144/notice-preview` | **Implemented / Staging-Gated:** Public `/ai-transparency` live; super-admin routes require authenticated staging verification. *(Note: `/super-admin/data-governance` UI displays aggregate counts/retention policies; the LL144 JSON audit extract is exposed via the dedicated super-admin API endpoints.)* |

---

## 2. 90-Second Founder Video Demo Script

**Production Prerequisite:** Record on **Staging** (after deploying commits `0f5d864..672d1a7` + the uncommitted latency tranche) using a seeded, non-PII demo candidate session that includes at least 1 voice turn, 1 executed coding turn with a paste event, and a finalized `.webm` recording with `questionBookmarks`.

| Time | Route & Screen Action | Visual Focus / UI Element | Founder Voiceover (Exact Factual Script) |
| :--- | :--- | :--- | :--- |
| **0:00 – 0:18** | **`/candidate/interview/[id]/room`**<br>Candidate finishes speaking an answer; click submit (or let VAD silence detection trigger). | `CandidateVideoPreview` + `AIAvatarViewport` ("Sarah Chen · Staff Technical Lead") + `LiveClosedCaptions` ticker showing instant ack caption while next question arrives. | *"Technical hiring is broken in two places: robotic question banks with awkward latency, and surveillance proctoring candidates hate. This is Progeni Atlas. Watch what happens when a candidate finishes speaking—our pre-decoded Web Audio backchannel acknowledges in milliseconds from RAM while our cascaded Groq-Whisper and rubric-conditioned LLM pipeline pre-buffers the next adaptive follow-up."* |
| **0:18 – 0:38** | **`/candidate/interview/[id]/room`**<br>Click **Code Editor** tab -> switch to **Custom Test Cases** -> type `stdin` input -> click **Run Custom Test** -> click **Attach to Answer**. | `CodeEditorPane` (`progeni-atlas-cyber` Monaco IDE, autocomplete disabled, 10-language selector, `Standard Input (stdin)` panel, green `Custom Run Passed` execution console). | *"When it's time to write code, there's no tab-hopping to a separate coding tool. Candidates get a strict-mode Monaco IDE—autocomplete off, 10 languages, isolated sandbox execution, and custom stdin edge-case testing. Large pastes and tab switches are logged transparently as disclosed counters for the human reviewer—never hidden surveillance."* |
| **0:38 – 0:58** | **`/recruiter/interview/[id]/recording`**<br>Click a **Q2** pill in **Question Timeline Jump** -> click a Turn in **IDE Keystroke Time-Travel & Code Evolution**. | HTTP 206 video player scrubbing instantly to bookmark timestamp; `IDE Keystroke Time-Travel` showing keystroke count, paste count badge, and code snapshot; `Export Dossier` / rubric scores. | *"Now switch to the recruiter's seat. Every session is archived via chunked capture and served over HTTP 206 range streaming. Instead of watching a 30-minute video, recruiters click Question Timeline Jump or Fast Audit Moments of Concern to jump straight to the signal—and scrub through Keystroke Time-Travel to verify how code was written, backed by our strict 0–100 rubric contract."* |
| **0:58 – 1:14** | **`/candidate/profile`**<br>Scroll to **Data Privacy & Biometrics** (`BiometricPrivacyCard`) -> click **Purge Biometric & Recording Data** (show confirmation dialog; click purge on a disposable test account). | `DPDP Act 2023 • GDPR Art. 17` badge; green confirmation showing exact counts purged (`Video Streams`, `Proctoring Events`, `Vector Embeddings`, `Sessions Redacted`). | *"Candidate trust isn't a footer link—it's code. From their profile, any candidate can trigger a one-click DPDP Act 2023 and GDPR Article 17 erasure that permanently wipes their video binaries, proctoring logs, and resume embeddings with an audited deletion receipt."* |
| **1:14 – 1:30** | **`/super-admin/data-governance`** -> cut to **`/ai-transparency`**<br>Show counts-only Governance posture (+ optionally split-screen JSON output of `bias-audit` extract) -> end on `/ai-transparency` Model Card & AEDT Notice. | `Counts only / Reason-gated / Audited` pills on `/super-admin/data-governance`; amber **AEDT Notice** + **Scored vs. Not Scored** grid + **Model Card** on `/ai-transparency`. | *"And for enterprise compliance teams, super-admins get counts-only governance, an automated NYC Local Law 144 Four-Fifths adverse-impact audit endpoint, and a public AI Transparency Model Card with a 10-day human-review SLA. One link, full-stack signal, zero black boxes. Book a pilot at atlas.progeni.live."* |

---

## 3. B2B Recruiter & College Placement Pilot Offer

### 3.1 Positioning: Why Progeni Atlas Beats Fragmented & Legacy Stacks

1. **Cost-Efficient Cascaded Streaming Architecture (Built for High-Volume Screening)**
   - **Verified Stack Economics (`backend/core/stt_service.py` & `backend/core/cost_model.py`):** Instead of expensive monolithic speech-to-speech APIs or juggling separate video, coding, and proctoring vendors, Progeni Atlas runs an optimized cascaded pipeline:
     - **STT:** Groq `whisper-large-v3-turbo` (`$0.04/hr` ≈ `₹0.055/min` at `₹83/$`) with automatic OpenAI `whisper-1` fallback.
     - **LLM Reasoning & Judge:** Configurable Gemini Flash-class / OpenAI / OpenRouter / local Ollama routing with prompt-caching rate cards tracked live in `/super-admin/cost-insights`.
     - **Voice Synthesis & Media:** Free-tier `Edge-TTS` / `Azure Neural TTS` (with optional OpenAI `tts-1` opt-in), browser RAM pre-buffering, and `LiveKit` WebRTC (`$0.008/agent-min`).
   - **Transparent Unit Billing (`backend/core/wallet.py`):** Canonical metered rate of **`₹1 = 1 Credit` (`₹0.50/min` / `2 min per credit`)** with floored whole-credit display, zero hidden seat markups on candidate practice, and automatic voiding (zero charge) when zero turns are answered.
2. **Strict Rubric Scoring Integrity (Eliminates "Vibe" & Drift)**
   - **Canonical 4-Pillar Rubric (`backend/core/scoring_contract.py` & `/recruiter/rubrics`):** Standardized competency weights (`Technical Depth 40%`, `System Architecture 30%`, `Communication 15%`, `Problem Solving 15%`), `0–4` behavioral anchor scales mapped to `0–100`, and customizable role-family blueprints (`fullstack`, `backend`, `frontend`, `devops`, `aiml`) plus NAICS 2022 industry context propagation.
   - **Deterministic Decision Contract:** Recommendations derive strictly from score thresholds (`>= 85 STRONG_HIRE`, `>= 70 HIRE`, `>= 55 LEAN_HIRE`, `< 55 REJECT`) with an adversarial second-pass re-check on the two weakest competencies—AI-generated label drift can never override the rubric score, and only an explicit human decision overrides it.
3. **Structural Compliance & UX Edge Over HackerRank & HireVue**
   - **Vs. Legacy Video Interviewers (HireVue-class):** Progeni Atlas **never runs facial analysis, gaze tracking, emotion inference, or voice-biometric identity matching** (`/ai-transparency`, `useInterviewProctoring.ts`). It removes the highest-risk regulatory surface under NYC LL144, Illinois AIVIA, and the EU AI Act while still giving recruiters disclosed tab-switch, fullscreen-exit, and paste counts.
   - **Vs. Standalone Coding Platforms (HackerRank / CodeSignal-class):** Combines **two-way adaptive voice dialogue + live strict-mode Monaco IDE + Architecture Whiteboard** in one browser link—catching candidates who can paste boilerplate code but cannot defend Big-O trade-offs aloud. Every Turn 1–N code snapshot includes keystroke/paste forensics in `/recruiter/interview/[id]/recording`.
   - **Enterprise-Ready Regulatory Tooling Built-In:** Self-serve 1-click DPDP 2023 / GDPR erasure (`/candidate/profile`), empirical Four-Fifths (`0.80`) bias-audit extract (`/api/super-admin/data-governance/bias-audit`), 10-business-day AEDT notice generator (`/api/super-admin/ll144/notice-preview`), and ATS webhook sync (`Greenhouse`, `Lever`, `Workday`, `Ashby`, `BambooHR`, `Slack` listed on `/services`).

---

### 3.2 Structured Pilot Packages (Configured via `/super-admin/packages` & `/contact`)

> **Pricing Integrity Note:** Live `/pricing` renders packages dynamically from `GET /api/packages` (managed in Super Admin) and routes enterprise inquiries to `sales@progeni.live`. Pilot credit allocations and commercial terms below are structured templates to be provisioned in `/super-admin/packages` for pilot cohorts—no unconfigured list price is fabricated.

#### Track A: B2B Engineering Recruiter Pilot (14-Day Guided Screening Sprint)
- **Ideal For:** Seed–Series B engineering teams, IT staffing partners, and TA leaders screening 25–100+ technical applicants per role.
- **Included Scope:**
  - Dedicated recruiter workspace with custom role rubrics (`/recruiter/rubrics`) calibrated to your engineering ladder (Junior → Staff/Manager).
  - Single-link autonomous AI voice + live Monaco coding + system architecture whiteboard rounds (25+ languages, strict no-autocomplete sandbox).
  - Audit-ready candidate dossiers (`/recruiter/dossiers`) with quote-backed evidence, one-click PDF export, HTTP 206 video playback, Question Timeline Jump, and IDE Keystroke Time-Travel (`/recruiter/interview/[id]/recording`).
  - Compliance pack: NYC LL144 10-day AEDT notice template + `/ai-transparency` link + human-override logging.
- **Success Criteria (Agreed at Kickoff):** Measure recruiter hours saved per shortlisted engineer, hiring-manager dossier read time (`< 2 min` target), and rubric-to-onsite calibration alignment.
- **Commercial Structure:** Provisioned as a scoped organization credit pack in `/super-admin/packages` (billing metered transparently against `/recruiter/billing`), converting to annual/volume licensing upon pilot sign-off.

#### Track B: College & University Placement Cell Pilot (Batch Readiness & Pre-Screening Drive)
- **Ideal For:** Engineering colleges, Training & Placement (T&P) cells, and coding bootcamps preparing final-year cohorts for campus placements.
- **Included Scope:**
  - Dual-sided cohort setup: **Mock Practice Mode** (`PRACTICE DRILL` in `/candidate/interview/[id]/room` + `/candidate/practice`) for students alongside **Placement Drive Mode** for visiting recruiters.
  - Program-tagged cohorts (`cohort_tag` / `program`) enabling batch-level readiness tracking and empirical Four-Fifths parity checks across cohorts.
  - Student-owned **DPDP Act 2023** privacy controls (`/candidate/profile`) so institutions stay compliant with Indian student data-protection mandates.
  - Zero-waste credit protection: voided or zero-answer sessions never fabricate scores or consume paid screening evaluations.
- **Commercial Structure:** Cohort-sized candidate practice packs + institution placement dashboard provisioned via `/super-admin/packages`, with student self-serve wallet top-ups (`/candidate/wallet`) or institution-sponsored bulk credits.

---

## 4. Monday Morning Go-Live & Outreach Checklist

> **CRITICAL RULE:** Do **NOT** begin outbound demos or direct prospects to production `https://atlas.progeni.live` until **Phase A (Go/No-Go Staging Gate)** passes 100%. Per `reports/STAGING_PR_BRIEF_2026-11-29.md`, the 10 local commits (`0f5d864..672d1a7`) and the uncommitted latency tranche are **local-only** and not yet deployed.

### Phase A: Hard Go / No-Go Engineering & Staging Gate (Monday 08:00–10:30 IST)

- [ ] **A1. Clean Git & Latency Tranche Commit:**
  - Inspect `git diff --cached` (resolve the 24 externally staged files noted in `STAGING_PR_BRIEF_2026-11-29.md` §6 so `reports/` and `backend/scripts/` stay **out** of the release artifact).
  - Commit the uncommitted turn-latency tranche (`room/page.tsx`, `useInterviewerSpeech.ts`, `api.ts`, `interview_routes.py`, `BiometricPrivacyCard.tsx`) onto the release branch.
- [ ] **A2. CI Verification on Release SHA:**
  - Confirm GitHub Actions `.github/workflows/backend-ci.yml` passes **both** `backend` (`pytest --strict-markers` — baseline 163 tests, errors-only pylint) and `frontend` (`npm ci`, `npm test` — baseline 72 tests, `npm run lint` 0 errors, `tsc --noEmit`, `npm run build` 62/62 static pages).
- [ ] **A3. Staging Deploy & Credential Provisioning:**
  - Deploy release SHA to **Staging** (retain rollback tag `0f5d864`).
  - Provision dedicated Staging test accounts for **Candidate**, **Recruiter**, and **Super Admin** (unblocks U5 role verification).
- [ ] **A4. Public Read-Only Smoke (No Login):**
  - [ ] `/pricing` — verify clean copy (`Simple one-time packs. Pay only when you practise.`) and paid Buy CTAs deep-link to `/candidate/wallet?pack=<id>`.
  - [ ] `/career` — verify honest empty state (`No open roles are listed right now.`) with zero false hiring banners.
  - [ ] `/ai-transparency` & `/services` — verify 200 OK, zero console errors, no GA requests before consent.
- [ ] **A5. Authenticated Staging Smoke (Mandatory Before Demo Recording):**
  - [ ] **Evaluation Parity:** Complete a test interview and verify identical role/date/duration/score/recommendation across `/candidate/dashboard`, `/candidate/interview/[id]/report`, scorecard, and recruiter dossier; verify zero-answer session remains `pending` (never fabricated).
  - [ ] **Turn Latency & Audio Timeline:** Run **2 real voice turns** in `/candidate/interview/[id]/room`; confirm instant backchannel plays, ack renders as caption **without** a second spoken ack TTS before the next question, Hinglish voice does not hit English cache, and `window.__progeniAudioTimeline` shows `ANSWER_SUBMITTED -> QUESTION_RECEIVED -> speech start`. Retry one submit to confirm idempotency (`request_id` / `idempotencyKey`) prevents duplicate turns.
  - [ ] **Monaco IDE & Recording:** Execute a `Custom Test Cases` (`stdin`) run in `CodeEditorPane`, trigger one >60-char paste (verify disclosed banner), conclude session, and verify `/recruiter/interview/[id]/recording` plays via HTTP `206` with working **Question Timeline Jump** and **IDE Keystroke Time-Travel**.
  - [ ] **DPDP Erasure & LL144 Endpoints:** On a disposable staging candidate, test 1-click purge on `/candidate/profile` (`POST /api/candidate/privacy/purge-data`) and verify deletion report counts; verify Super Admin `GET /api/super-admin/data-governance/bias-audit` and `GET /api/super-admin/ll144/notice-preview` return HTTP 200 with valid JSON.
  - [ ] **Safety Rule:** Do **NOT** test live Razorpay/UPI real-money payments, refunds, or destructive admin purges against production data.
- [ ] **A6. Production Promotion (Go Decision):**
  - Only if **A1–A5** pass cleanly: promote release SHA to `atlas.progeni.live` and re-run A4 read-only checks. Keep rollback SHA `0f5d864` ready.

---

### Phase B: Demo Asset & Launch Readiness (Monday 10:30–12:30 IST)

- [ ] **B1. Configure Pilot Packages in Super Admin:**
  - Verify `/super-admin/packages` has active Candidate & Recruiter packages populated so `/pricing` renders cleanly with zero fallback errors.
- [ ] **B2. Record the 90-Second Founder Video:**
  - Record Section 2's 5-route script on verified Staging/Production using a clean browser profile (no DevTools clutter, crisp 1080p capture).
- [ ] **B3. Verify Inbound Lead Routing:**
  - Confirm `sales@progeni.live`, `support@progeni.live`, and `privacy@progeni.live` mailboxes are monitored and `/contact` form mailto/submissions route properly.

---

### Phase C: Monday Afternoon B2B & Placement Outreach Sprint (13:00–18:00 IST)

- [ ] **C1. Segment 1 — B2B Engineering Recruiters & TA Leads (Target: 20 personalized outreaches):**
  - Lead with the 90-second video + **Track A (14-Day Guided Screening Sprint)**.
  - Hook: *"Replace separate video screening + HackerRank links with one adaptive AI voice + strict-mode Monaco room, HTTP 206 Question Jump playback, Keystroke Time-Travel, and built-in DPDP/LL144 compliance."*
  - Link directly to `/services` and `/ai-transparency` for technical & legal credibility; CTA to `sales@progeni.live` or `/contact`.
- [ ] **C2. Segment 2 — Engineering College T&P Cells & Placement Directors (Target: 15 personalized outreaches):**
  - Lead with **Track B (Batch Readiness & Placement Drive Pilot)** + student-friendly `/pricing` one-time packs.
  - Hook: *"Give every final-year student realistic adaptive voice + live coding practice drills (`en-IN` / Hinglish support) with instant quote-backed dossiers and built-in DPDP Act 2023 privacy."*
- [ ] **C3. Day-1 Telemetry Check (End of Monday):**
  - Review `/super-admin/cost-insights` (STT/LLM/TTS unit cost telemetry), `/super-admin/system-health`, and `sales@progeni.live` pilot replies.
