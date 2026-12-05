# Progeni Atlas — Full-Website QA / User / Developer Audit

**Date:** 23 Nov 2026
**Target:** https://atlas.progeni.live (production)
**Browser:** Real Chrome driven through the Chrome extension (browse MCP); logged in as `Vivekanand Kumar` (candidate).
**Method:** End-user walkthroughs, QA interaction testing, Chrome console/network capture, same-origin read-only API inspection, responsive emulation (390×844), and code-level root-cause checks in the local checkout.
**Safety:** No payments, no new interview starts, no resume/profile/skill saves, no test submissions, no logout. Only read-only API calls and non-destructive UI controls were used.

---

## 1. Executive summary

| Severity | Count (deduplicated) | Main themes |
|---|---:|---|
| Critical | 6 | Scores/recommendations contradict evidence; reports show 45-minute generic data for 10-minute sessions; fabricated scores for zero-answer sessions; demo data counted as real |
| High | 11 | AI feedback quotes interviewer as candidate; 401 resume preview; completed lobbies still active; aptitude questions broken; hardcoded UI values; permanent loading state; timeouts scored as answers; Hinglish copy; internal IDs exposed |
| Medium | 18 | Count/date/role mismatches; wallet rate/quota/recharge contradictions; cosmetic payment methods; stale loading states; FAQ/contact/signup defects; LiveKit on passive pages; no feedback on actions |
| Low / Copy | 16 | Grammar, duplicated `<title>` branding, placeholder data, duplicated CTAs, decorative overflow, wrong week number, heading semantics |

**Overall:** The site looks polished, navigation/theme/menus/filters work, there are no application JavaScript exceptions, and security headers are correctly configured. However, the **evaluation/reporting data layer is not trustworthy**: the same session returns different scores, answers, roles, durations and dates from different endpoints. Several strings visible to candidates are hardcoded, generated from the interviewer's own words, or left as untranslated placeholders. This is the highest-priority area to fix before real hiring decisions are made.

---

## 2. Critical findings (confirmed)

### C1 — Score of record 90/100, recommendation `REJECT` on the same report
**Where:** `/candidate/interview/dd612247-f020-4bd1-ac7b-3e850af5049d/report`
**Evidence (UI):** `OVERALL COMPETENCY RATING — 90 / 100 — REJECT — Score of record`.
**Evidence (API):** `GET /api/v1/interview-sessions/dd612247…/scorecard` → `overall_score: 90`, `recommendation: "REJECT"`; session → `overall_score: 90`, `final_recommendation: "REJECT"`.
**Expected:** Recommendation consistent with documented threshold (90 should not be REJECT) or an explicit reason shown.
**Impact:** A candidate can be rejected despite the highest displayed score.

### C2 — Same session: answer and 9/10 scores exist, but report says “No spoken response recorded” with null scores
**Where:** session `dd612247…`, report page + APIs.
**Evidence:**
- `GET /api/v1/interview-sessions/dd612247…` → `history[0].answer` = “In my current role I reduced checkout latency by splitting a Node.js monolith…”; `scores: {correctness:9, depth:9, relevance:9}`; `answered_turns: 1`.
- `GET /api/v1/interview-sessions/dd612247…/report` → `turnReviews[0].candidateAnswerSummary: "No spoken response recorded."`, `scores: {relevance:null, depth:null, correctness:null}`.
- The report page nevertheless displays the real answer and `9 / 10 marks (90%)` in the expanded turn — because the page reads a different endpoint from the report API.
**Expected:** One source of truth; report API must map stored history.
**Root cause (code):** `backend/routes/interview_routes.py` has `_map_history_turn_reviews()` (line 317) that maps `answer`/`scores` correctly, and the report route calls it at line 3788 — but the deployed production build returns the older shape, indicating deployed backend is out of sync with the working tree. Verify deployment before further logic changes.

### C3 — Report API hardcodes 45-minute duration, “TechCorp Systems” and today’s date for every session
**Where:** all 8 completed reports fetched via `/api/v1/interview-sessions/{id}/report`.
**Evidence:** Every response contains `jobContext: {"companyName": "TechCorp Systems" | "Progeni Atlas Assessment Drive", "durationMinutes": 45, "interviewDate": "November 23, 2026"}`.
Counter-evidence: session `dd612247…` has `config.max_duration_seconds: 600`, `duration_minutes: 10`, `created_at: 2026-10-26`, `finished_at: 2026-11-22`; the UI itself says `Technical · 10 min · 11/23/2026`.
**Root cause (code):** `backend/routes/interview_routes.py` lines 3723–3728 hardcode `roleTitle: "Software & Systems Engineer"`, `companyName: "TechCorp Systems"`, `interviewDate: datetime.now()`, `durationMinutes: 45`.
**Impact:** Recruiters/candidates see false metadata on a “verified evaluation report”.

### C4 — Five different role titles for one session
**Where:** session `dd612247…`.
**Evidence:** job config `Full Stack Developer` / JD; question text `Software Systems Engineer`; scorecard summary `Backend Systems Engineer`; report API `Software & Systems Engineer`; report header `Software Engineer Assessment`; interviews list `Software Engineering Systems Engineer`.
**Expected:** One role label propagated from the invitation.

### C5 — Fabricated scores for zero-answer sessions, listed as completed
**Where:** sessions `171d3b72…`, `5b503f32…`, `cb5649c7…`, `ce5d0c79…`.
**Evidence:**
- `history: []`, `answered_turns: 0`, scorecard `overall_score: 0`, report `reportStatus: "pending"`, `transcriptStatus: "pending"`.
- Yet dashboard/report shows `13%`, `0%`, `0%`, `0%` as “AI interview completed”; report API returns `overallScore: 13.3` and `0.27` for two of them.
- Scorecard strength: `Demonstrated working engagement across all 0 assessed technical topics.`
**Expected:** Unanswered/expired sessions must not be scored, listed as completed, or counted as “scored sessions”.

### C6 — Demo/seed sessions counted in a real user's profile
**Where:** session `dd612247…`, dashboard.
**Evidence:** session API → `config.is_demo: true`, `config.demo_number: 2`, `completed_reason: "finished_with_zero_turns"` (despite 1 answered turn); the session appears in “Recent activity” and contributes to `Interviews done: 9`, `Total scored sessions`.
**Expected:** Segregate demo data from real assessments or label it clearly.

---

## 3. High-severity findings (confirmed)

### H1 — AI “strength” quotes the interviewer's greeting as the candidate's answer
**Where:** report `dd612247…`, “Verified Technical Strengths”.
**Evidence:** `Strong performance in Introduction & Background ('Hi Vivekanand Kumar, great to meet you! I'm Sarah, leading our technic…'): demonstrated structured reasoning and comprehensive technical delivery (score 90%).` The quoted text is `questions[0].prompt_text`, not `history[0].answer`. Same pattern on `cc536c23…` with `score 10%` while all turns were timeouts.
**Impact:** Demonstrably false evidence in a hiring report.

### H2 — Readiness score hardcoded as locked in UI although API returns 88
**Where:** `/candidate/dashboard`.
**Evidence:** UI: `Readiness score — Unlocks after 1st interview` (9 interviews completed). `GET /api/candidate/dashboard` → `readinessScore: 88`, `profile_completion: 85`.
**Root cause (code):** `frontend/web/src/components/dashboard/SnapshotStrip.tsx` line 52 hardcodes `{ label: 'Readiness score', value: '—', sub: 'Unlocks after 1st interview' }`.
**Expected:** Render the API value.

### H3 — Permanent “Generating senior engineer benchmark answer…” state
**Where:** report `dd612247…`, turn #1 → “✨ Exemplary Model Answer (10 / 10 Benchmark)”.
**Evidence:** After expanding the turn, `10/10 Target Response / Generating senior engineer benchmark answer for this question…` stayed unchanged for >8 s; `wait_for textGone` timed out; no network request and no console error occurred.
**Expected:** Show an answer, or a clear “not available” state.

### H4 — Unprofessional Hinglish copy inside verified report
**Where:** same model-answer section.
**Evidence:** `Kya best answer hona chahiye tha — Production-grade response demonstrating deep engineering mastery:`
**Expected:** Professional, consistent English (or full localization, not mixed).

### H5 — Question timeouts are stored as scored answers
**Where:** session `830653b2…` / `cc536c23…`.
**Evidence:** `830653b2…` history includes `answer: "No response recorded within the allotted question time limit"` with `scores: {1,1,1}` and `answered_turns` includes it; `cc536c23…` has 4 such turns, all 1/1/1, yet scorecard praises “Introduction & Background … score 10%”.
**Expected:** Timeouts = not assessed (0/null), not a scored `1`.

### H6 — 90/100 “verified” report still exposes internal IDs and internal-only notes
**Where:** report header and synthesis.
**Evidence:** `VERIFIED EVALUATION REPORT • SESSION ID: DD612247-F020-…`; `No percentile rank or proctoring metrics are shown because they are not available to you.` (the report API actually contains proctoring data with `flagged: true`, `overallIntegrityScore: 60`, 10 events).
**Expected:** Human-readable reference, no engineering/debug explanations, and a defined disclosure policy.

### H7 — Report page mints a LiveKit media token for a completed session
**Where:** network on the static report page: `POST /api/v1/interview-sessions/dd612247…/livekit-media-token` → 200.
**Expected:** No media token should be created/needed when viewing a completed report.

### H8 — “Share This Report” gives no feedback
**Where:** report page.
**Evidence:** Clicking the button produced no toast, no dialog, no visible URL change, no network request.
**Expected:** Confirm “link copied” or show a share dialog.

---

## 4. Medium / low findings (confirmed)

| ID | Area | Evidence | Expected |
|---|---|---|---|
| M1 | Dashboard | `Recent activity` links to reports whose API says `reportStatus: pending`, `transcriptStatus: pending` | Hide or label as “not scored” |
| M2 | Dashboard | `strongest` competency values are 92/100 while overall is REJECT/90 | Align narrative with score |
| M3 | Report filter | `All (4)`, but only turn #1 has marks; others show `Marks pending` | Explain unscored turns consistently |
| M4 | Report | `AI Adaptive` badge on every turn even unanswered ones | Only show when applicable |
| M5 | Report | Header date `10/26/2026` (config scheduled date), evaluator synthesis “Backend Systems Engineer”, report API date “November 23, 2026” | Use one authoritative date/role |
| M6 | APIs | `GET /api/candidate/dashboard` → `recent_interviews: []` while the UI shows 6 recent items and `/api/candidate/interviews` shows 9 completed sessions | Single, consistent data source |
| M7 | APIs | Different sessions return mutually inconsistent numbers: `overall_score: 90` (session) vs `overall_score: 0` (scorecard for a zero-answer session) vs `overallScore: 13.3` (report for the same zero-answer session) | Contract tests across endpoints |
| M8 | Mobile report | Decorative blob extends to x=437 at 390 px viewport (clipped; no document overflow) | Constrain decorative elements |
| L1 | Report | `Exemplary Model Answer (10 / 10 Benchmark)` heading with no benchmark answer shown | Remove until implemented |

---

## 5. Developer / security audit (Chrome console + network)

**Clean baseline:** No application console errors, uncaught exceptions, or failed `/api/*` requests were observed across dashboard, reports, wallet, interviews, report, lobby, `/pricing`, `/contact` and role-gate URLs. Slowest API calls were lobby `lobby-info` / `state` at ~2–3.3 s. Security headers are present (`HSTS`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, CSP with `frame-ancestors 'self'`, `Referrer-Policy`, `Permissions-Policy`); no wildcard-with-credentials CORS misconfiguration was found; no secrets were found in 25 loaded JS bundles. Role gates redirect candidates safely from `/recruiter`, `/super-admin` and `/admin` to `/candidate/dashboard` without fetching privileged data.

### D1 — Medium: Free-demo quota differs between dashboard and wallet APIs
`GET /api/candidate/dashboard` → `free_demos_remaining: 2`, `free_demos_used: 0`; `GET /api/billing/wallet` → `demoQuota.remaining: 0`, `completed: 2`, `totalAllowed: 2`; wallet UI: `0 of 2 Free Demos Left`. The dashboard can promise free interviews that billing no longer honors.

### D2 — Medium: Expired/completed lobby still issues media token and connects to LiveKit
**Where:** `/candidate/interview/48eeebb8…/lobby`, `GET /api/interview/{id}/state`, `POST /api/v1/interview-sessions/{id}/livekit-media-token`.
Interviews API says `expired`; `/state` returns `state: COMPLETED`, `finished: true`; nevertheless the full camera/mic pre-flight is shown, the token POST returns 200, and LiveKit connects to the realtime room. Terminal sessions should redirect to the report and refuse token issuance.

### D3 — Low: Reports header total does not match tabs
`/candidate/reports`: `TOTAL REPORTS 12` while tabs show `Interview Reports (9) + Practice Reports (4) + Aptitude Reports (3) = 16` (APIs confirm 9/4/3).

### D4 — Low: Heading semantics
Lobby pages have **0 `<h1>`**; report pages have **2 `<h1>`** (`Technical Performance Dossier` + `Progeni Atlas` brand mark). One descriptive `h1` per page expected. Page `<title>` on reports is generic `Candidate Portal | Progeni Atlas`; dashboard title duplicates the brand.

### D5 — Low: Placeholder persona data in production profile API
`GET /api/candidate/profile` for a `1st Year` B.Tech candidate contains a bio claiming `over 5 years of experience` and links `github.com/alex-morgan-dev`, `linkedin.com/in/alex-morgan-js`. Recruiter-facing identity/data-integrity risk.

### D6 — Observations (not confirmed bugs)
- `localStorage.tp_user` stores `email`, `fullName`, `role`, `id`; `sessionStorage.api_cache` held ~31 KB / 12 cached API responses (profile, wallet) with TTL. High-value XSS targets, not a confirmed leak.
- LiveKit console info logs include signalling WSS URL with `access_token` query parameter (value redacted in capture). Console logging of connection material should be suppressed in production.
- HSTS `max-age` differs between document/static responses (180 days) and `/api/ping` (1 year); a cached static asset still serves an older CSP containing `'unsafe-eval'` and `cdn.jsdelivr.net` (stale CDN cache, browsers ignore CSP on subresources). Main CSP still allows `'unsafe-inline'` scripts and broad `img-src https:`.
- Metadata: candidate pages correctly `noindex, nofollow`; `lang="en"` throughout; no broken images.

---

## 5b. Public / marketing / legal / auth pages

**Checked and OK:** all 23 routes (status/redirects), no broken images, no JS exceptions, working in-page anchors except `#faq`, native form validation on `/contact`, `/team-invite`, `/forgot-password`, correct `/careers → /career` alias, valid `sitemap.xml`/`robots.txt`, no horizontal overflow at 390×844, and no `TODO`/`TBD`/lorem markers in legal content. Login/register forms could not be inspected because the authenticated session redirects them to the dashboard.

| Sev | URL | Verbatim observation | Expected vs actual |
|---|---|---|---|
| Medium | `/signup` | HTTP 404, H1 `Page not found`, console `Failed to load resource: … 404 ()` | Still broken (known issue from 22-Nov). Footer “Sign Up Free” correctly points to `/register`, but the plausible URL is dead. |
| Medium | Footer link `Frequently Asked Questions` on every public page | `href="/#faq"`; lands at `/candidate/dashboard#faq` with no element having `id="faq"` | FAQ link sends logged-in users to the dashboard and shows no FAQ. Root `/` also 307-redirects to the dashboard despite being priority 1 in sitemap. |
| Medium | `/contact` | `+1 (800) 555-PULSE`, `+44 20 7946 0912 (UK/EU)`, `9:00 AM – 6:00 PM EST` | Fictional/reserved phone ranges and `EST` used year-round on a live production contact page. |
| Low | `/privacy`, `/terms`, `/refund`, `/ai-transparency`, `/portfolio`, `/forgot-password`, `/team-invite`, dashboard | `Privacy Policy \| Progeni Atlas \| Progeni Atlas`, `Candidate Home \| Progeni Atlas — Progeni Atlas` etc. | Duplicated site suffix / mixed separators in `<title>`. |
| Low | `/insights/natural-language-search` | `the sentence becomes tokens; a parser builds its grammatical structure (NPS parsing).` | `NPS` is a typo for `NLP`. |
| Low | `/verify-otp` | `Verification Email Required No email address was provided for verification. Redirecting to registration...` on a direct 200 load | Dead-end copy; actual redirect happens client-side to the dashboard for authenticated users. |
| Low | `/career` | `View Open Roles (0)`, `Showing 0 active roles across all departments`, `No openings right now`, while footer says `Career We're Hiring` | Contradictory hiring message. |
| Low | Public footer | `Pay Us Now (Pricing) → /pricing` | Unprofessional/ambiguous label for a navigation link. |
| Low | `/services` | `View Recruiter Dossiers → /recruiter/dossiers`, `Configure Rubrics → /recruiter/rubrics` | Both CTAs redirect a logged-in candidate to `/candidate/dashboard`; advertised content unreachable in that session. |
| Low | `/robots.txt` | `Disallow: /team-invite/` while real route is `/team-invite` (200) | Disallow rule does not match the reachable invitation route. |

---

## 5c. Candidate area (end-user walkthrough)

**Checked and OK:** `/candidate` → dashboard alias; theme toggle persists; notification and profile menus open/close; mobile menu has 7 working links and no horizontal overflow on dashboard/practice/reports/skills/wallet; 9 practice drills load and Beginner/Advanced/search/topic filters work; `Suggest JD` generates content; interview/aptitude report filters work; wallet passbook filters/search work; Add Credits modal opens/cancels and disables ₹0 payment; no JS exceptions. The prior checklist issue is **fixed** (`4/5 · 80%`, scored-interview item ticked).

### CAND-H1 — Resume “Preview File” returns HTTP 401
`/candidate/profile` → `Resume Cloud Storage` → `javascript_developer_resume.pdf / 4.1 KB • 10/17/2026 / PARSED / Preview File`. The link opens a Cloudinary authenticated raw URL that renders `This page isn’t working — HTTP ERROR 401`. A parsed resume must be previewable by its owner.

### CAND-H2 — Completed session lobby is still live and contradicts quota
`/candidate/interview/830653b2…/lobby` shows `Pre-Flight Diagnostic Lobby`, `Free Demo Interview (2 Available)`, `Enter Video Interview Room`, even though the same ID has a completed `88 / 100 — HIRE` report and the wallet says `0 of 2 Free Demos Left`. Terminal sessions should be read-only/expired, with no “2 Available” promise.

### CAND-H3 — Aptitude question bank contains invalid questions and mismatched keys
`/candidate/aptitude/test/apt-d6c614bc03fc/report`: Q14 asks which conclusion is `DEFINITELY FALSE` and offers `All programmers are trucks.`, `Some engineers are teslas.`, `No engineer is an artist matches.`; Q3 options A and C are both `₹512`; Q12 options A and D are both `1 : 1`; Q6 derivation says `8.50 days` but key says `8 days`; Q10 says `11.50 days` but key says `12 days`; Q7 says `30.00%` but key says `27.50%`. Candidates are scored against incorrect keys.

### CAND-H4 — Readiness values disagree across pages
Dashboard: `INTERVIEWS DONE 9`, `READINESS SCORE —`, `Unlocks after 1st interview`, top strip `Readiness locked`. Skills page: `READINESS 20 Developing Foundations`, `OVERALL STARS 0.3 / 5.0`, while one competency shows `MASTER 4.6 / 5.0`. API returns `readinessScore: 88`. One value should be used everywhere.

### CAND-M1 — Wallet balance/rate/recharge attribution contradictions
`/candidate/wallet`: header `₹2.50 / 2.5 cr`, card `AVAILABLE BALANCE ₹2.50 (3 Credits)`, `₹1.00 = 1 Credit`, `SPENT ON INTERVIEWS -₹127.50 (128 Credits)`, `TOTAL ADDED (RECHARGES) +₹20.00` described as `verified online UPI recharges` while the only two credits are `Admin adjustment: test credits + demo quota restored` and `Backfill: Signup Welcome Credits`. Stated rate `₹0.50 / min (0.5 cr/min)` conflicts with older rows `15 mins @ 2 cr/min`. Practice says a 10-minute session costs 5 credits and `you have enough for 0 more`, while the wallet shows 2.5 credits. Add Credits modal says `₹49 → 50 Credits` despite `₹1 = 1 Credit`, and `You will receive 1 Credits (~2 mins practice)`.

### CAND-M2 — Payment method buttons are cosmetic
`Add Credits → Cards/Net Banking` only moves the active highlight; CTA stays `Pay ₹99 via UPI Gateway` and copy stays `Secured by Progeni Atlas UPI (Google Pay, PhonePe, Paytm, BHIM, QR)`. No payment was attempted.

### CAND-M3 — Confident zero/empty states during loading
For several seconds, dashboard shows `Welcome to Progeni Atlas`, `Loading resume status…`, `No resume yet`; aptitude shows `Attempts: 0`, `No Test Attempts Yet`, `30 Minutes / 12 Items` before resolving to `Attempts: 2`, 3 scorecards, `60 Minutes / 40 Items`; skills shows `No recommendations available yet … Complete an interview session…` despite 9 completed interviews. Use neutral skeletons instead.

### CAND-M4 — Dates disagree across surfaces
Session `830653b2…`: report `Conducted on 11/22/2026`; interviews list/dashboard `11/23/2026`; lobby `Scheduled 11/23/2026, 10:05:57 PM`; wallet `22 Nov 2026, 06:14 pm`. Session `cc536c23…`: report `11/18/2026`, list `11/23/2026`. Timezone/date source must be unified.

### CAND-M5 — Stale notifications
Dashboard dropdown shows only two items, both `5d ago`, while the payload contained 4 notifications dated `2026-11-17` and 9 interviews are dated `11/23/2026`.

### CAND-M6 — LiveKit connection on passive pages
Console info on dashboard/reports: `connection state changed: disconnected -> connecting`, `signal connecting to wss://…livekit.cloud/rtc/v1?access_token=…`, `connected to Livekit Server…`. A read-only page should not open an RTC signalling session containing an access token.

### CAND-L1 — Polish
`Week 47 · Placement Prep` on 2026-11-23 (ISO week 48); `Best Percentile: 29.2th` vs `Percentile: 29.2%`; `/candidate/onboarding` says `Your profile has been created successfully.` for an established account; checklist `Finish 1 scored interview` links to `/candidate/practice` instead of a report; `Share Scorecard`/`Share This Report`/empty `Add Skill` give no feedback; practice CTA changes from `Start Practice Interview` to `Low Balance (2.5 Credits)` after role selection; `Pay ₹0 via UPI Gateway` is disabled but still shown.

---

## 6. Developer notes / root causes

1. **Deployed build drift:** several defects observed in production are already fixed in the local working tree (`_map_history_turn_reviews`, proctoring disclosure logic). Root cause is likely that `backend/routes/interview_routes.py` changes are uncommitted/undeployed (`git status` shows it modified). Deploy the reviewed backend before re-testing logic.
2. **Hardcoded product data:** `interview_routes.py:3723–3728` (job context), `SnapshotStrip.tsx:52` (readiness), `scorecard strengths` derived from `questions[0].prompt_text`.
3. **No contract tests between `/api/v1/interview-sessions/{id}`, `/scorecard`, `/report` and `/api/candidate/interviews`:** this would have caught C1–C7 immediately.
4. **Security headers are correctly set** (`HSTS`, `X-Content-Type-Options`, `X-Frame-Options`, CSP, `Referrer-Policy`), and no application console errors were seen on the report flow.

---

## 7. Regression check vs the 22-Nov QA reports

| Earlier finding | Status today |
|---|---|
| Readiness score locked despite interviews done | **Still true** (`—`, “Unlocks after 1st interview”) |
| Dashboard checklist not ticking | **Fixed** (`4/5 · 80%`, scored-interview item ticked) |
| Count mismatches across reports/aptitude | **Still true and broader** (12 vs 16, 2 vs 3 attempts) |
| Wallet rate / quota / credit math contradictions | **Still true** |
| Buy CTAs not buying | **Not tested** (payment intentionally avoided); payment-method switching is broken |
| Demo/placeholder profile data | **Still true** (`alex-morgan-dev`, 5-year bio on a 1st-year profile) |
| `/signup` 404 | **Still true** |
| Wrong aptitude answer keys | **Still true** |
| Internal/debug data in candidate UI | **Still true** (session ID, internal notes, LiveKit token logs) |

---

## 8. Scope / not tested

Payments and checkout (would incur real charges), starting new interviews (would spend credits), submitting aptitude tests, uploading/saving profile/resume/skills, logout (session could not be restored), destructive admin/recruiter actions. Those flows are listed as untested rather than passed.

---

## 9. Detailed appendix — verbatim API comparison for `dd612247…`

| Field | Session API | Scorecard API | Report API | UI |
|---|---|---|---|---|
| Score | 90 | 90 | 90 | 90 |
| Recommendation | REJECT | REJECT | REJECT | REJECT |
| Answer | full 5-sentence answer | — | “No spoken response recorded.” | shows full answer in turn accordion |
| Turn scores | 9/9/9 | — | null/null/null | 9/10 each |
| Duration | 10 min | — | 45 min | 10 min |
| Role | Full Stack Developer / Software Systems Engineer | Backend Systems Engineer | Software & Systems Engineer | Software Engineer Assessment |
| Date | created 10/26, finished 11/22 | generated 11/22 | November 23, 2026 | Conducted on 10/26/2026 |
| Mode | `is_demo: true`, `mode: real` | — | — | presented as verified |

---

## 10. Remediation tracker (23 Nov 2026)

| Workstream | Findings addressed | Status |
|---|---|---|
| **B1 — Backend report/scoring/gates** | C1–C5, H1, H5, H7, M1, M7, D1/D2 API side, stale notifications | In progress |
| **B2 — Backend aptitude/resume/wallet** | CAND-H1, CAND-H3, CAND-M1 API side, D5 data hygiene (migration script) | In progress |
| **F1 — Candidate frontend** | H2–H4, H6–H8, CAND-H2/H4, CAND-M2–M6, CAND-L1, D3/D4 | In progress |
| **F2 — Public pages/SEO/auth** | `/signup`, FAQ link, contact data, duplicate titles, `NPS` typo, `/verify-otp`, career CTA, footer copy, recruiter CTA note, `robots.txt` | In progress |
| **Integration** | Diff review, `npm run lint`, `npm test`, `npm run build`, backend `pytest`, Chrome-extension re-test | Pending |

No findings are marked fixed until tests and a Chrome-extension re-test pass.

