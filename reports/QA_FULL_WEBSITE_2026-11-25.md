# Progeni Atlas — Full-Website User / Developer / QA Audit

**Date:** 25 Nov 2026
**Target:** https://atlas.progeni.live (production)
**Browser:** Real Chrome driven through the **browse Chrome extension** (`chrome-this-computer`), logged in as `Vivekanand Kumar` (candidate).
**Method:** End-user walkthrough of every reachable public and candidate route, interactive UI checks, Chrome console + network capture, read-only same-origin API comparison, responsive emulation at 390×844, DOM/accessibility checks, and code-level root-cause checks in the local checkout.
**Safety:** No payments, no new interviews, no aptitude submissions, no profile saves, no logout, no admin/recruiter destructive actions. Only read-only API calls and non-destructive UI controls were used. Test tabs and theme state were restored/closed afterwards.

---

## 1. Executive summary

| Severity | Count (deduplicated) | Main themes |
|---|---:|---|
| Critical | 7 | Evaluation data is not trustworthy: wrong recommendation at 90/100, report API contradicts the UI/scorecard, hardcoded 45-minute/today/company metadata, every session dated today, fabricated scores for zero-answer sessions, demo data counted as real, five role titles for one session |
| High | 12 | Readiness score differs on three surfaces, completed lobby still live with false quota, resume preview HTTP 401, invalid aptitude questions and keys, timeouts scored as answers, permanent "Generating benchmark answer" + Hinglish copy, interviewer greeting quoted as candidate answer, internal IDs/debug notes in a "verified" report, LiveKit token minted on a static report page |
| Medium | 15 | Count mismatches, wallet/rate/quota contradictions, cosmetic payment methods, placeholder contact data, dead FAQ link, `/signup` 404, `NPS` typo, duplicate titles/IDs, placeholder form labels, confident empty states during loading, analytics with ads personalization and no consent UI |
| Low | 9 | Heading-level jumps, 2×`<h1>` on reports, unlabeled file input, decorative overflow, stale notifications, raw `hire: 1 • reject: 8` copy, duplicated competency suggestions, control characters in resume anchors, mislabeled checklist link |
| **Total** | **43** | |

**Overall:** Navigation, theme, menus, mobile layout, filters, form validation and role gates work; there are no application JavaScript exceptions on the audited routes and security headers are present. The blocking problem is the **evaluation/reporting data layer**: the same session returns different scores, answers, dates, durations, roles and recommendations from the UI, scorecard API, report API and interviews API. This must be fixed before any hiring decision is made from these reports.

---

## 2. Critical findings (confirmed today)

### C1 — 90/100 with recommendation `REJECT`, shown to the candidate as "Score of record"
**Where:** `/candidate/interview/dd612247-…/report`; `/candidate/interviews`
**Evidence (UI):** `OVERALL COMPETENCY RATING 90 / 100 REJECT Score of record`; list row `90% REJECT`.
**Evidence (API):** `/api/v1/interview-sessions/dd612247…` → `overall_score: 90`, `final_recommendation: "REJECT"`; `/scorecard` → `overall_score: 90`, `recommendation: "REJECT"`; `/report` → `overallScore: 90`, `hiringRecommendation: "REJECT"`.
**Expected:** a documented threshold/reason must reconcile score and decision. **Impact:** a candidate is rejected despite the highest displayed score.

### C2 — Report API says "No spoken response recorded" / null scores while the UI and scorecard show real answers and 9/10 marks
**Where:** sessions `dd612247…` and `830653b2…`.
**API `/report`:** `turnReviews[0].candidateAnswerSummary: "No spoken response recorded."`, `scores: {relevance:null, depth:null, correctness:null}` for all turns.
**API `/session`:** `history[0].answer` = full 5-sentence answer about splitting a Node.js monolith; `scores: {correctness:9, depth:9, relevance:9}`; `answered_turns: 1` (or 2).
**UI:** expanded turn shows `CANDIDATE'S SPOKEN ANSWER (YOUR RESPONSE): Recorded & Evaluated "..."` and `Total Turn Marks: 8.7 / 10`.
**Root cause:** deployed backend is out of sync with the working tree (`backend/routes/interview_routes.py` `_map_history_turn_reviews()` exists locally but production still returns the old shape). Verify deployment before changing logic.

### C3 — Every report hardcodes 45 minutes, a fake company and "today's" date
**Evidence:** `/api/v1/interview-sessions/830653b2…/report` → `jobContext: {companyName:"Progeni Atlas Assessment Drive", durationMinutes:45, interviewDate:"November 24, 2026"}` while the session is `duration_minutes: 10`, created/completed 22 Nov. `dd612247…` → `companyName:"TechCorp Systems"`, `durationMinutes:45`, `interviewDate:"November 24, 2026"` while config says 10 minutes, scheduled 26 Oct, completed 22 Nov.
**Root cause (code):** `backend/routes/interview_routes.py` ~lines 3723–3728 hardcode role, company, `datetime.now()` and 45 minutes.

### C4 — All 9 completed interviews display today's date (11/25/2026)
**Where:** `/candidate/dashboard` "Recent activity" and `/candidate/interviews`.
**Evidence:** every row shows `11/25/2026`, although `/api/candidate/interviews` returns `completedAt` of `2026-11-17`, `2026-11-22` and `2026-11-24`; the report page for `830653b2…` correctly says `Conducted on 11/22/2026`; the lobby for the same session says `Scheduled 11/25/2026, 1:13:34 AM`. Three different dates for one session.

### C5 — Zero-answer sessions are scored, praised and listed as completed
**Evidence:** sessions `3bf60abd…`, `d5c27bf7…`, `cb5649c7…`, `ce5d0c79…`, `5b503f32…`, `171d3b72…` have `history: []` / `answered_turns: 0`, yet appear as `COMPLETED` with 0–13%, and `/scorecard` for `3bf60abd…` says `Demonstrated working engagement across all 0 assessed technical topics.` `/interviews` also contains `completed_reason: "finished_with_zero_turns"` on sessions that have 1–2 answered turns (`830653b2…`, `dd612247…`).

### C6 — Demo/seed data is counted as a real verified assessment
**Evidence:** `dd612247…` → `config.is_demo: true`, `config.demo_number: 2`, yet the UI presents `VERIFIED EVALUATION REPORT • SESSION ID: …`, includes it in "Interviews done: 9" and dashboard competency map ("across 1 scored session"). No demo label is shown to the candidate.

### C7 — One session, five role titles
**Evidence:** `dd612247…`: job config `Full Stack Developer`; question text `Software Systems Engineer`; scorecard summary `Backend Systems Engineer`; `/report` `Software & Systems Engineer`; UI header `Software Engineer Assessment`; interviews list `Software Engineering Systems Engineer`. Derived fields must come from one invitation source.

---

## 3. High-severity findings (confirmed today)

| ID | Area | Evidence | Expected |
|---|---|---|---|
| H1 | Readiness score | Dashboard UI `Readiness score — / Unlocks after 1st interview` (9 interviews done); skills UI `READINESS 20 Developing Foundations`; `/api/candidate/dashboard` → `readinessScore: 88`. Three values, one user. | Render one authoritative value; remove "locked" copy |
| H2 | Completed lobby | `/candidate/interview/830653b2…/lobby` (session state `COMPLETED`, report 88/HIRE) still shows `Pre-Flight Diagnostic Lobby`, `Enable Camera, Microphone & Interview Audio`, `Enter Video Interview Room`, and `Free Demo Interview (2 Available)` while wallet API says `demoQuota.remaining: 0` and UI says `0 of 2 Free Demos Left`. | Terminal sessions redirect to report; no token/media preflight, no false quota |
| H3 | Resume preview | `/candidate/profile` → `Preview File` opens `res.cloudinary.com/.../authenticated/...pdf` → **HTTP 401** (verified in a new Chrome tab). | Owner can preview parsed resume |
| H4 | Aptitude question bank | `apt-d6c614bc03fc/report`: **Q3** options A and C are both `₹512`; **Q6** A and D are both `10 days` while derivation says `8.50 days` but key is `8 days`; **Q12** A and D are both `1 : 1` (B `15 : 15` is equivalent); **Q10** derivation `11.50 days` but key `12 days`; **Q14** asks "DEFINITELY FALSE" with nonsense options (`All programmers are trucks.`, `Some engineers are teslas.`, `No engineer is an artist matches.`) and a derivation that contradicts its own key. | Valid questions, unique options, correct keys; candidates are currently scored against wrong answers |
| H5 | Timeouts scored | `830653b2…` history turn 2: `answer: "No response recorded within the allotted question time limit"` with `scores: {1,1,1}` and counted in `answered_turns`; `cc536c23…` has 4 such turns. Scorecard praises them (`10%`). | Timeouts = not assessed (0/null) |
| H6 | Report model answer | Expanded turn shows `✨ EXEMPLARY MODEL ANSWER (10 / 10 BENCHMARK)` → `Kya best answer hona chahiye tha …` then `Generating senior engineer benchmark answer for this question…` with no answer and no network request. | Professional localized copy; either show the answer or a "not available" state |
| H7 | False evidence in "strengths" | `dd612247…` strength: `Strong performance in Introduction & Background ('Hi Vivekanand Kumar, great to meet you! I'm Sarah, leading our technic…')` — the quoted text is the interviewer's greeting (`questions[0].prompt_text`), not the candidate's answer. | Quote `history[].answer` only |
| H8 | Internal data in candidate report | Header `VERIFIED EVALUATION REPORT • SESSION ID: DD612247-F020-…`; synthesis: `No percentile rank or proctoring metrics are shown because they are not available to you.` — but `/report` contains `proctoringIntegritySummary` with `flagged: true`, `overallIntegrityScore: 60`, `tabSwitchCount: 4`, 10 events. | Human-readable reference; defined disclosure policy; no engineering notes |
| H9 | Media token on passive page | Network on the static report page: `POST /api/v1/interview-sessions/830653b2…/livekit-media-token` → 200, then `GET livekit.cloud/settings/regions`; console shows RTC signalling with an `access_token` query parameter. | No media token/RTC connection when reading a completed report |
| H10 | Placeholder profile data | `/api/candidate/profile`: bio `over 5 years of experience` for a `1st Year` B.Tech candidate; `githubUrl: github.com/alex-morgan-dev`, `linkedinUrl: linkedin.com/in/alex-morgan-js`, `collegeName: ""`. Same bio leaks into the lobby's "Extracted Discussion Anchors". | Real candidate data or clearly labelled demo data |
| H11 | Share actions give no feedback | `Share This Report`, `Share Scorecard` produce no toast, dialog, clipboard confirmation, URL change or network request. | Confirm "link copied" or open a share dialog |
| H12 | Role-gate API surface | Candidate UI correctly redirects away from `/recruiter/*` and `/super-admin/*`, but the report/session APIs expose internal IDs, org IDs, recruiter IDs and proctoring data to the candidate endpoint. | Minimize payloads to what the role needs |

---

## 4. Medium findings (confirmed today)

| ID | Area | Evidence | Expected |
|---|---|---|---|
| M1 | Reports counts | `/candidate/reports`: `TOTAL REPORTS 12` while tabs show `Interview Reports (9) + Practice Reports (4) + Aptitude Reports (3) = 16` | One consistent total |
| M2 | Aptitude counts | Aptitude page `Attempts: 2`, `Score Trend — Last 2 Attempts`, but `Previous Assessment Scorecards` has 3 rows; report says `unlocks at 30 attempts (4/30)` | One attempt counter |
| M3 | Percentile copy | `Best Percentile: 29.2th`; table `29.2th` | `29.2nd` / `29.2 percentile` |
| M4 | Wallet math | Header `₹2.50 / 2.5 cr`, `AVAILABLE BALANCE ₹2.50 (3 Credits)`, `₹1.00 = 1 Credit`, `SPENT -₹127.50 (128 Credits)`, `TOTAL ADDED +₹20.00 credited via verified online UPI recharges` while the only two credit rows are `Admin adjustment: test credits + demo quota restored` and `Backfill: Signup Welcome Credits (verified before grant wiring)`. Old rows use `2 cr/min`, current rate is `0.5 cr/min`. Fractional 2.5 credits vs "1₹ = 1 credit". | Consistent rate, integer credits, honest recharge labels |
| M5 | Demo quota | `/api/candidate/dashboard`: `free_demos_remaining: 2`, `free_demos_used: 0`; wallet `/api/billing/wallet`: `demoQuota.remaining: 0`, `completed: 2`, `totalAllowed: 2`; lobby: `2 Available`; wallet filter: `Free Demos 0`. | Single quota source |
| M6 | Payment methods | Add Credits modal: clicking `Cards` or `Net Banking` only changes highlight; CTA stays `Pay ₹99 via UPI Gateway`, copy stays `Secured by Progeni Atlas UPI (Google Pay, PhonePe, Paytm, BHIM, QR)`. `Pay ₹0 via UPI Gateway` is rendered at ₹0 (disabled). | Either implement methods or present UPI only |
| M7 | Contact data | `+1 (800) 555-PULSE`, `+44 20 7946 0912 (UK/EU)`, `9:00 AM – 6:00 PM EST` on a live production contact page; reserved/fictional numbers and EST in Nov. | Real contact details / DST-aware time |
| M8 | FAQ link | Footer `Frequently Asked Questions` → `/#faq`; while logged in lands on `/candidate/dashboard#faq` and **no element has `id="faq"`**. | Working anchor or dedicated `/faq` route |
| M9 | `/signup` | Logged in: HTTP **404** `404 — Page Not Found`; logged out: redirected to `/login?next=%2Fsignup`. Footer `Sign Up Free` correctly points to `/register`. | Consistent, non-broken entry point |
| M10 | Career contradiction | Footer `Career We're Hiring`; page `View Open Roles (0)`, `Showing 0 active roles across all departments`, `No openings right now`. | Align hiring message |
| M11 | Insights typo | `/insights/natural-language-search`: `a parser builds its grammatical structure (NPS parsing).` | `NLP parsing` |
| M12 | Duplicate `<title>` suffix | `AI Transparency & AEDT Notice | Progeni Atlas | Progeni Atlas`, `Privacy Policy | Progeni Atlas | Progeni Atlas`, `Candidate Terms of Service | Progeni Atlas | Progeni Atlas`, `Refund & Cancellation Policy | Progeni Atlas | Progeni Atlas`, `Candidate Home | Progeni Atlas — Progeni Atlas`, `Portfolio — Progeni Atlas | Progeni Atlas`, `Sign in — Progeni Atlas | Progeni Atlas`. | One brand suffix |
| M13 | Contact form labels | Fields are visually labelled (`Full Name *`, etc.) but have **no `<label for>` or `aria-label`**; accessibility snapshot exposes only placeholder text; `<select>` has accessible name `combobox`. | Programmatically associated labels |
| M14 | Duplicate DOM ids | `/pricing` and `/contact`: `id="brand-tile-gradient"` appears more than once. | Unique IDs |
| M15 | Analytics / consent | GA `g/collect` page_view with `npa=0` (ads personalization not disabled) fires on all pages, including candidate/report pages, with no consent UI, while `/privacy` claims GDPR/DPDP compliance. | Consent-aware analytics or `npa=1` |

---

## 5. Low / polish findings

| ID | Evidence |
|---|---|
| L1 | Report pages have **2 `<h1>`** (`Technical Performance Dossier` + `Progeni Atlas` brand mark); lobby pages have **0 `<h1>`**. |
| L2 | Heading-level jumps: `/pricing` h1→h3; `/contact` h2→h4; `/candidate/reports` h1→h3; report h1→h3. |
| L3 | Unlabeled file input (`type=file`) on public/candidate pages. |
| L4 | Decorative gradient blobs extend past a 390px viewport (`w-[550px]`, `w-[500px]`) on `/pricing` and `/contact`; clipped, no document overflow. |
| L5 | Dashboard notifications dropdown shows only two items, both `11/17/2026`, while 9 interviews were completed through `11/24/2026`. |
| L6 | Interviews page uses raw keys: `hire: 1 • reject: 8`. |
| L7 | Dashboard competency narrative `Strongest: Database & Storage Management — 92/100 across 1 scored session` while "Interviews done: 9". |
| L8 | Checklist item `Finish 1 scored interview — Your readiness score unlocks here` links to `/candidate/practice` (not a report) and is shown as pending despite 9 scored sessions. |
| L9 | Lobby resume anchors render a DEL control character (`\u007f`) before each bullet. |

---

## 6. Developer / performance observations

- **Console:** no application exceptions on any audited route. Only LiveKit `info` logs and two warnings on rapid navigation (`could not createOffer with closed peer connection`, `Cancelled publication by calling unpublish`) — caused by tearing down an RTC session that should not have existed on passive pages (H9).
- **Network:** no failed `/api/*` requests in the final logged-in sweep. Earlier transient 401 console entries on `/about`, `/register` and `/forgot-password` were **not reproducible** on reload and are not counted as bugs.
- **Security headers (verified):** `HSTS max-age=31536000; includeSubDomains`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, CSP with `frame-ancestors`, `Referrer-Policy`, `Permissions-Policy`. API responses do **not** send `Access-Control-Allow-Origin` (document responses send `*` without credentials) — no wildcard-with-credentials misconfiguration.
- **Role gates:** all 15 `/recruiter/*`, `/super-admin/*` and `/admin` URLs redirected a candidate to `/candidate/dashboard`; `/api/recruiter/dashboard` returns a real HTTP 401 with `Recruiter authentication required`. Server-side gate is present.
- **Storage:** `localStorage.tp_user` (email, name, role, id) and `sessionStorage.api_cache` hold cacheable user data — high-value XSS targets, not a confirmed leak.
- **CSP** still permits `'unsafe-inline'` scripts and `'wasm-unsafe-eval'`; acceptable for Next.js but worth tightening.
- **Performance:** HTML is fast (`load` 185–857 ms), but candidate APIs take 0.5–1.5 s; `/api/candidate/aptitude/history` is called twice on dashboard. Pages show confident empty/zero states while loading (e.g. `TOTAL REPORTS 0`, `Loading your skills...`, `No recommendations available yet`, `Attempts: 0`) before resolving — use neutral skeletons.
- **Root-cause note:** several production defects (C2, possibly C3) are already fixed in the local working tree but uncommitted/undeployed (`git status` shows `backend/routes/interview_routes.py` modified). Deployment drift is a process bug in itself.

---

## 7. What works (verified, not just assumed)

- All 20 public/legal/auth routes returned 200 (or correct 404/redirect); no broken images; `robots.txt` and `sitemap.xml` valid; `/careers` → `/career` alias works.
- Theme toggle persists (`localStorage.tp_theme`, `data-theme`); notifications and profile menus open/close; mobile menu exposes all 6 candidate links.
- Practice: job title suggestions, JD generation (~1.4 KB), paste/upload tabs work; low-balance CTA correctly disabled.
- Aptitude, interview, report, practice and wallet filters/search work; turn accordion and stage filters work.
- Contact form native validation blocks empty required fields; no data was submitted.
- Wallet passbook renders 10 transactions with consistent closing balances; Add Credits modal opens/cancels.
- Responsive at 390×844: **no document-level horizontal overflow** on any audited page; aptitude table is inside a horizontal scroll container.
- Report page fetches scorecard, session, questions and report endpoints; the UI uses the session/scorecard data while the report endpoint is stale (C2).

---

## 8. Scope / intentionally not tested

Payments and checkout (real charges), starting new interviews or aptitude tests (spends credits/changes data), uploading/saving resume, skills or profile edits, logging out (session could not be restored without the user), recruiter/super-admin authenticated screens (only a candidate account was available), and destructive admin actions. These are **untested**, not passed.

---

## 9. Regression status vs 23-Nov report

*Point-in-time production status at the time of the original audit; remediation status for the local working tree is in §11.*

| Earlier finding | Status today |
|---|---|
| 90/100 = REJECT | **Still true** |
| Report API null answers / "No spoken response" | **Still true** |
| Hardcoded 45 min / TechCorp / today's date | **Still true** |
| Interviewer greeting quoted as candidate strength | **Still true** |
| Timeouts scored as 1/1/1 | **Still true** |
| Readiness locked / conflicting | **Still true** (now three different values) |
| Permanent "Generating benchmark answer" + Hinglish | **Still true** |
| Resume preview 401 | **Still true** |
| Invalid aptitude questions/keys | **Still true** |
| Completed lobby live + false free-demo quota | **Still true** |
| Wallet rate/quota/recharge contradictions | **Still true** |
| Payment methods cosmetic | **Still true** |
| `/signup` broken | **Still true** (404 logged in, login redirect logged out) |
| FAQ link dead | **Still true** |
| Contact fake phone numbers | **Still true** |
| Career "We're Hiring" with 0 roles | **Still true** |
| Duplicate `<title>` branding | **Still true** |
| `NPS` typo | **Still true** |
| Internal IDs / proctoring note in report | **Still true** |
| LiveKit token on passive report page | **Still true** |
| Dashboard recent activity empty in API but populated in UI | **Still true** |
| Share buttons give no feedback | **Still true** |
| Week number wrong | **Fixed** (`Week 48` on 25 Nov is correct) |
| Dashboard checklist ticking | **Partially fixed** (items render, link/copy still wrong — L8) |

---

## 10. Recommended fix order

1. **Blocker:** deploy the already-fixed backend mapping, then make `/session`, `/scorecard`, `/report` and `/interviews` read one source of truth; add contract tests for score/recommendation/answer/role/date/duration.
2. Stop scoring zero-answer and timed-out turns; segregate demo sessions; reconcile `finished_with_zero_turns`.
3. Fix candidate-visible date rendering (use `completedAt`, not `now`) and remove hardcoded job context.
4. Gate terminal lobbies and stop minting LiveKit tokens on report pages.
5. Align readiness value across dashboard/skills/API; fix quota and wallet copy.
6. Repair aptitude question bank with an automated validator (duplicate options, derivation vs key, answer text sanity).
7. Public-site cleanup: `/signup`, FAQ anchor, contact data, duplicate titles, `NPS`, career copy, form labels, consent-aware analytics.

---

## 11. Remediation status (local working tree)

The working tree contains uncommitted fixes; some remediation also landed in the existing HEAD commit `1bdc049`. No commit, push, reset, review, or merge was performed in this session. The production site in §2–§10 has **not** been redeployed, so production verification still requires a deployment of this tree. `Chrome` means a re-test in real Chrome against the locally running app (`http://localhost:3000`) with a short-lived, backend-signed candidate `tp_session` cookie; no destructive actions were performed. `Regression` means the automated backend/frontend suites passed after the fix.

**Validation after the final edits:** `python -m pytest backend/tests -q` → **155 passed**; `npm test` → **63 pass / 0 fail**; `npm run build` → **succeeded**; `npm run lint` → **0 errors / 380 pre-existing warnings**; `npx tsc --noEmit --incremental false` → **clean**. The final Chrome sweep covered dashboard, reports, interview report, wallet, aptitude list/report, interviews, profile, pricing loading/error states, and all public/legal/auth fixes: **0 unexpected failed API requests, 0 console errors, 0 duplicate DOM ids, 0 unlabeled controls, no LiveKit token/RTC call on the report page, no GA call without consent, no document-level horizontal overflow at the tested width**.

| ID | Status | Verification note |
|---|---|---|
| C1 | **Fixed — Chrome verified** | Score/recommendation now derive from one contract: session `dd612247…` is `90` / `STRONG_HIRE` in API, report UI and interviews list. |
| C2 | **Fixed — Chrome verified** | `/report` now mirrors real `history[].answer` and scores; UI and API both show real answers and `9/9/9`, not “No spoken response recorded”. |
| C3 | **Fixed — Chrome verified** | `derive_job_context()` uses stored session/config only; report shows real `10 min`, `22 Nov 2026`, and no fabricated company. |
| C4 | **Fixed — Chrome verified** | Candidate lists/reports render `completedAt`; rows show `11/22/2026`, not today. |
| C5 | **Fixed — Regression verified** | Zero-answer sessions are not published as scored/completed; report generation fails closed with `409` when no valid paper can be assembled. |
| C6 | **Fixed — Chrome verified** | `Demo #2` badge and “Seeded practice data — not a verified recruiter assessment” banner; demos no longer count as verified assessments. |
| C7 | **Fixed — Chrome verified** | One derived role from the invitation/session context; report and list agree on `Backend Systems Engineer`. |
| H1 | **Fixed — Chrome verified** | Dashboard uses the authoritative candidate API value: readiness `88`; “locked” copy removed. |
| H2 | **Fixed — Chrome verified** | Completed lobby redirects to `/report`; no media preflight or false `2 Available` quota. |
| H3 | **Fixed — Chrome verified** | Owner-only same-origin resume proxy now parses signed Cloudinary raw URLs correctly and reads `CLOUDINARY_URL`; fetch returns `200 application/pdf` with `%PDF-` bytes. |
| H4 | **Fixed — Regression verified** | Active question generation validates duplicate/equivalent options, derivation vs key, and answer sanity; invalid legacy items are quarantined by the cleanup script. Historical scorecards remain immutable but are validated on read. |
| H5 | **Fixed — Regression verified** | Timeout/no-answer turns are excluded from scores and `answered_turns`; cached scorecards containing them are rebuilt on read. |
| H6 | **Fixed — code verified** | Benchmark answers render an honest “not available” state; Hinglish placeholder and permanent “Generating…” copy removed. |
| H7 | **Fixed — code verified** | Strengths/evidence quote `history[].answer` only, never the interviewer greeting. |
| H8 | **Fixed — Chrome/code verified** | Candidate report payload omits internal/recruiter/org IDs and engineering notes; proctoring data is reserved for recruiter/admin callers. |
| H9 | **Fixed — Chrome verified** | Final passive-page sweep made no `livekit-media-token` request and opened no RTC connection. |
| H10 | **Fixed — Chrome verified** | Profile shows “Demo profile” banner; seeded bio/social links are hidden from candidate display and lobby anchors. |
| H11 | **Fixed — Chrome verified** | Share actions use one clipboard helper and show `Link Copied!` confirmation. |
| H12 | **Fixed — Chrome/code verified** | Candidate session/report DTOs are minimized; operational fields are gated by `is_internal_caller()`. |
| M1 | **Fixed — Chrome verified** | Reports page: `TOTAL REPORTS 9` = `Interview 2 + Practice 4 + Aptitude 3`. |
| M2 | **Fixed — Chrome verified** | Aptitude page: `Completed attempts: 2`; only completed attempts feed trend/table. |
| M3 | **Fixed — Chrome verified** | Percentile copy is `29.2 percentile`, not `29.2th`. |
| M4 | **Fixed — Chrome verified** | Wallet shows `₹2 (2 credits)`, canonical `₹0.50 / min (0.5 credits/min · 2 min/₹1)`, honest ledger labels; header shows `₹2 / 2 cr`. |
| M5 | **Fixed — Chrome verified** | One authoritative quota: dashboard and wallet both show `0 of 2`; terminal lobby no longer advertises demos. |
| M6 | **Fixed — UI verified** | UPI opens the Mayank order/QR/UTR flow; Card/NetBanking use Razorpay order/script/verify. Checkout submission was intentionally not executed. |
| M7 | **Fixed — Chrome verified** | Contact page uses honest support data and DST-aware hours; fake reserved phone numbers removed. |
| M8 | **Fixed — Chrome verified** | Footer points to `/services#faq`; anchor exists and works while logged in. |
| M9 | **Fixed — Chrome verified** | `/signup` redirects to `/register`. |
| M10 | **Fixed — Chrome verified** | Career page copy is consistent with zero open roles. |
| M11 | **Fixed — Chrome verified** | Insight copy says `NLP parsing`. |
| M12 | **Fixed — Chrome verified** | Legal/public/candidate titles have one brand suffix. |
| M13 | **Fixed — Chrome verified** | Contact form fields have associated labels; accessibility snapshot no longer exposes placeholder-only names. |
| M14 | **Fixed — Chrome verified** | `BrandLogo` gradient ids are unique; `/pricing` and `/contact` have 0 duplicate ids. |
| M15 | **Fixed — code verified** | Analytics is opt-in, fails closed, and uses `npa: true`. Local GA ID is unset, so no live GA request could be emitted in the sweep. |
| L1 | **Fixed — Chrome verified** | Report has one `<h1>` (`Technical Performance Dossier`); terminal lobby redirects instead of rendering zero `<h1>`. |
| L2 | **Fixed — Chrome verified** | Heading-jump sweep returned `[]` on `/pricing`, `/contact`, `/verify-otp`, reports and legal pages. |
| L3 | **Fixed — Chrome verified** | File inputs have `aria-label`s; unlabeled control count is `0`. |
| L4 | **Fixed — Chrome verified** | Decorative blobs are clipped; no 390×844 document-level horizontal overflow. |
| L5 | **Fixed — Chrome verified** | Bounded notification backfill adds stable interview-completion items; dropdown shows recent dates beyond `11/17`. |
| L6 | **Fixed — Chrome verified** | Recommendation chips render `strong hire: 2`, not raw `hire: 1 • reject: 8`. |
| L7 | **Fixed — Chrome verified** | Competency map says `2 scored sessions` and counts five competencies consistently. |
| L8 | **Fixed — Chrome verified** | Checklist uses authoritative readiness/completion, and the resume-proxy link no longer points at a raw authenticated asset. |
| L9 | **Fixed — code verified** | DEL control character removed from lobby resume anchors. |

**Remaining non-code blockers:** recruiter/super-admin authenticated screens could not be exercised (no credentials were available), and production still shows the original audit findings until the current tree is deployed.

---

## 12. Loading-state and data-fetch architecture verification

| Check | Result | Chrome / regression evidence |
|---|---|---|
| Shared skeleton primitives | **Fixed — Chrome verified** | `Skeleton` now supports `as="span"` so inline skeletons no longer nest a `<div>` inside `<p>`; the dashboard hydration error is gone. |
| Slow data pages show skeletons | **Chrome verified** | Pricing was re-opened through a client-side navigation with `/api/packages` delayed by 1.5s: 20 skeleton nodes and “Loading the latest practice packs…” appeared, then real API plans replaced them. |
| Failed data pages do not invent data | **Chrome verified** | Forcing `/api/packages` to return HTTP 500 shows “Pricing is temporarily unavailable…” and no fabricated plan cards. |
| Candidate dashboard one shared load | **Chrome verified** | With the QA session correctly scoping `apiJson` via `tp_user`, `/candidate/dashboard`, `/profile`, `/interviews`, `/aptitude/history`, and `/invitations` each appear exactly once on first load; scorecards are deduped by `apiJson`. |
| No fake zero/loading fallbacks | **Fixed — code verified** | Dashboard, recruiter stats, wallet packs, pricing, super-admin settings, dossier webhook config/logs, live monitor, and recording page now render `—`, explicit unavailable copy, or skeletons instead of invented values. |
| Recurring header polls | **Chrome verified** | `/profile`, `/notifications`, and `/billing/wallet` are cached by the existing `apiJson` TTLs; later tab polls reuse those entries rather than issuing fresh GETs on every render. |

No destructive actions were performed: no payments, interview starts, aptitude submissions, profile saves, logout, or privileged admin writes.
