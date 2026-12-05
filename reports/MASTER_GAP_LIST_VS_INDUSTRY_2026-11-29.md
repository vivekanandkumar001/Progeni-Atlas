# Progeni Atlas (atlas.progeni.live) — Master Gap List vs Industry-Grade Software

**Date:** 29 Nov 2026
**Target:** https://atlas.progeni.live (production)
**Sources:** `QA_UIUX_Audit_2026-11-22.md`, `QA_FULL_WEBSITE_2026-11-23.md`, `QA_FULL_WEBSITE_2026-11-25.md`, `INDUSTRY_FIELDS_COMPARISON_2026-11-24.md`, plus a fresh read-only live sweep on 29 Nov 2026 and current working-tree code checks.
**Method:** Browser walkthroughs, console/network capture, same-origin read-only API comparison, responsive checks at 390×844, code root-cause checks. No payments, interview starts, test submissions, profile saves, logout, or privileged actions were performed.

---

## 0. Important status note

- The 25 Nov report documented fixes in the **local working tree** but said production had **not** been redeployed. On 29 Nov a live sweep confirms that **public-site fixes have now been deployed** (`/signup` redirect, FAQ anchor, `NLP` typo, unique page titles, real contact data, consent banner, no GA request before consent, `robots.txt`, footer copy).
- The **candidate / recruiter / super-admin authenticated areas could not be re-verified** in this session because no login session was available. Their status below is therefore `LOCAL-FIXED / DEPLOY-UNVERIFIED` (based on the 25 Nov Chrome verification of the local tree), not a fresh production pass.
- Two items were **re-confirmed broken on production today** from public pages: pricing “Buy …” CTAs and developer-style pricing copy.
- Current working tree also has **16 deleted backend test files** and many uncommitted modifications — a process risk, not an app bug.

### Legend

| Mark | Meaning |
|---|---|
| 🔴 **PROD-BROKEN** | Confirmed broken on live production on 29 Nov |
| 🟡 **LOCAL-FIXED / DEPLOY-UNVERIFIED** | Fixed in local tree per 25 Nov report; production authenticated state not re-checked |
| 🟠 **OPEN** | Still present in local code or explicitly not fixed |
| 🟢 **PROD-FIXED** | Confirmed fixed on live production on 29 Nov |
| ⚪ **UNTESTED** | Intentionally not exercised (money, credits, destructive actions, no credentials) |

---

## 1. What industry-grade software does differently

| # | Dimension | Industry norm (LinkedIn Recruiter, Greenhouse/Lever/Workday, HackerRank/CodeSignal-class assessment tools) | Progeni Atlas gap |
|---|---|---|---|
| 1 | **Single source of truth** | One canonical evaluation contract; session, scorecard, report and list endpoints derive from the same stored event. Contract tests run in CI. | Same session returned different score/answer/role/date/duration from `/session`, `/scorecard`, `/report`, `/interviews` and UI (C1–C7). 🟡 |
| 2 | **Valid assessment content** | Item bank with uniqueness checks, key validation, derivation/key parity, pilot stats, periodic review. | Duplicate options, derivation ≠ key, nonsense syllogism options; candidates scored against wrong answers (H4). 🟡 |
| 3 | **Scoring integrity** | Unanswered/timed-out items are *not assessed*, never scored as 1/10; recommendation thresholds documented and explainable. | Timeouts scored 1/1/1; zero-answer sessions published as completed with strengths; 90/100 = `REJECT`. 🟡 |
| 4 | **Evidence quality** | Feedback quotes only candidate-authored artefacts; reviewer can trace each claim to a transcript turn. | Interviewer's greeting quoted as candidate strength. 🟡 |
| 5 | **Demo vs real data** | Demos live in a sandbox tenant or carry an unmistakable “sample” label; never counted in real metrics. | `is_demo: true` session counted in “Interviews done: 9”; `alex-morgan-dev` links and 5-year bio in a real 1st-year profile. 🟡 |
| 6 | **Commerce** | Buy CTA opens checkout with the chosen pack preselected; one rate card; integer credits; real payment methods; receipts. | `Buy … (₹49/₹99/₹199)` all link to `/candidate/wallet`; rate ₹0.50/min vs 2 cr/min ledger rows; 2.5 credits vs “1₹ = 1 credit”; Card/NetBanking cosmetic. 🔴/🟡 |
| 7 | **UX writing / information architecture** | Plain language, human-readable references, no raw IDs, no debug notes, no internal jargon, consistent locale. | `SESSION ID: …`, `Checkpoint ID`, `PARAMETER #1`, `REJECT`, `rubric scoring`, `Paytm Passbook`, USB IDs, `29.2th`, Hinglish placeholder answer. 🟡/🟠 |
| 8 | **Loading & states** | Neutral skeletons until data resolves; no confident zero/empty states; errors fail closed. | “TOTAL REPORTS 0”, “No skills saved yet”, “Attempts: 0” flashing before real data; permanent “Generating benchmark answer…”. 🟡 |
| 9 | **Accessibility** | WCAG 2.2 AA: one `<h1>`, ordered headings, programmatic labels, unique DOM ids, focus/aria states. | 2 `<h1>` on reports, 0 on lobby; heading jumps; placeholder-only labels; duplicate ids; unlabeled file input. 🟡/🟢 |
| 10 | **Security & privacy** | Consent-gated analytics, no tokens in URLs/console, least-privilege DTOs per role, terminal sessions refuse media tokens. | LiveKit token minted on passive report page and logged in console; internal IDs/proctoring data in candidate payloads; GA with `npa=0` and no consent UI. 🟡/🟢 |
| 11 | **Structured reference data** | Versioned taxonomies (NAICS/ISIC/LinkedIn industry tree), governed dropdowns, IDs round-tripped, admin “Other”. | `industry` was free text with no code/version/validation; taxonomy added locally; blueprints misnamed as “industry”. 🟡 |
| 12 | **Delivery process** | Committed code, deployed build parity, CI contract tests, regression suite intact. | Deployment drift caused old bugs to persist in production; 16 backend test files currently deleted in the working tree. 🟠 |

**Bottom line:** the visual layer is close to industry standard (polished, responsive, working theme/menus/filters, security headers, no app JS exceptions). The gap is in **trustworthiness of the evaluation data, commerce correctness, and engineering/QA discipline** — the parts that decide whether a hiring decision can be based on the report.

---

## 2. Master problem register (deduplicated)

### 2.1 Critical — data cannot be trusted

| ID | Problem | Status |
|---|---|---|
| C1 | `90 / 100` shown with `REJECT` recommendation and “Score of record”; no threshold or reason. | 🟡 |
| C2 | `/report` returns “No spoken response recorded.” + null scores while session/scorecard/UI show the real answer and 9/9/9. | 🟡 |
| C3 | Report API hardcodes 45-minute duration, fake companies (`TechCorp Systems`, `Progeni Atlas Assessment Drive`) and today's date for every session. | 🟡 |
| C4 | All 9 completed interviews display today's date although API `completedAt` is 17/22/24 Nov; lobby shows a third date. | 🟡 |
| C5 | Zero-answer sessions (`history: []`, `answered_turns: 0`) scored, praised and listed as completed; `finished_with_zero_turns` on sessions with real answers. | 🟡 |
| C6 | Demo/seed sessions (`is_demo: true`) counted as real verified assessments in dashboard and competency map. | 🟡 |
| C7 | One session has five role titles (job config, question text, scorecard, report API, UI header, interviews list). | 🟡 |
| C8 | Aptitude bank invalid: duplicate options (Q3 `₹512` twice, Q12 `1:1` twice, Q6 `10 days` twice), derivation ≠ key (8.50 vs 8, 11.50 vs 12, 30% vs 27.5%), nonsense Q14 options with contradictory key. | 🟡 |
| C9 | Timeouts stored as answers with `1/1/1` and included in `answered_turns`; praise generated from them. | 🟡 |
| C10 | “Verified Technical Strengths” quotes the AI interviewer's greeting as the candidate's answer. | 🟡 |

### 2.2 High — correctness, billing, privacy

| ID | Problem | Status |
|---|---|---|
| H1 | Readiness score has three values: dashboard “Unlocks after 1st interview” (9 done), skills `20`, API `88`. | 🟡 |
| H2 | Completed/expired lobby still shows pre-flight, “Enter Video Interview Room” and false “Free Demo (2 Available)”. | 🟡 |
| H3 | Resume `Preview File` opens Cloudinary authenticated URL → HTTP 401. | 🟡 |
| H4 | Permanent `Generating senior engineer benchmark answer…` with Hinglish placeholder `Kya best answer hona chahiye tha…`. | 🟡 |
| H5 | Candidate report exposes `SESSION ID`, “not available to you” engineering notes, USB IDs, checkpoint IDs, raw RTT/jitter, admin ledger notes. | 🟡 |
| H6 | `POST /livekit-media-token` fired and RTC connected on a static completed-report page; access token in console WSS URL. | 🟡 |
| H7 | Placeholder persona data in live candidate profile: `github.com/alex-morgan-dev`, `linkedin.com/in/alex-morgan-js`, 5-year bio for a 1st-year student. | 🟡 |
| H8 | `Share This Report` / `Share Scorecard` gave no toast, dialog, clipboard confirmation or network request. | 🟡 |
| H9 | Candidate report/session APIs expose internal IDs, org/recruiter IDs and proctoring data; role gate is UI-only for payload shape. | 🟡 |
| H10 | Wallet rate/quota/rounding contradictions: `₹0.50/min` vs ledger `2 cr/min`; `₹5.50` shown as `(6 Credits)`; `₹1 = 1 Credit` vs fractional credits. | 🟡 |
| H11 | Free-demo count differs: dashboard `2 remaining`, wallet `0`, lobby `2 Available`. | 🟡 |
| H12 | Pricing `Buy Warm-up Pack (₹49)`, `Buy Placement Ready (₹99)`, `Buy Pro Mastery (₹199)` all `href="/candidate/wallet"`; no pack preselect/deep link. **Re-confirmed live 29 Nov and still present in local code.** | 🔴/🟠 |
| H13 | Payment method tabs cosmetic — Cards/NetBanking only change highlight; CTA stays “Pay ₹99 via UPI Gateway”. Locally split into UPI/Razorpay but checkout unexecuted. | 🟡/⚪ |
| H14 | Two wallet CTAs (`Add Credits`, `+ Top Up`) open the same modal; paid ₹99 pack preselected by default (`selectedPack = 0`). Still in local code. | 🟠 |
| H15 | Required Phone/College empty while header says `Verified Candidate`. | 🟡 |
| H16 | `\x7f` DEL control character before parsed resume bullets in lobby anchors. | 🟡 |

### 2.3 Medium — consistency, copy, a11y

| ID | Problem | Status |
|---|---|---|
| M1 | Reports tab counts: `TOTAL 12` vs `9 + 4 + 3 = 16`. | 🟡 |
| M2 | Aptitude attempt counts: page `2`, table `3`, scorecard `4/30` unlock. | 🟡 |
| M3 | `29.2th` percentile grammar. | 🟢 (live) |
| M4 | Wallet recharge attribution claims “verified online UPI recharges” while only admin adjustment + backfill rows exist. | 🟡 |
| M5 | `Add Skill` enabled but empty input is a silent no-op (`if (!trimmed) return;`, no message). Still in local code. | 🟠 |
| M6 | `Suggest JD` disabled with no explanation — now has `title="Enter a job title first"` locally; needs UI-level re-test. | 🟡 |
| M7 | Mobile nav duplicate practice entry and dev-style `1 ACTIVE` badge — live nav now has one candidate card + “Practice Drill Lab”; badge not seen. | 🟢 (partial) |
| M8 | 404 page has two near-identical CTAs (`Go home`, `Back to dashboard`). | 🟠 |
| M9 | `/signup` was 404; now redirects to `/register`. | 🟢 (live) |
| M10 | Footer `Frequently Asked Questions` → `/#faq` dead; now `/services#faq` with real anchor. | 🟢 (live) |
| M11 | Contact page used `+1 (800) 555-PULSE`, `+44 20 7946 0912`, year-round `EST`; now real emails + UTC hours. | 🟢 (live) |
| M12 | “We're Hiring” footer while 0 open roles; footer fixed, career page still says `View Careers` + `Showing 0 active roles` + `No openings right now`. | 🟠 (partial) |
| M13 | Duplicate `<title>` brand suffix on legal/public pages (`… | Progeni Atlas | Progeni Atlas`). | 🟢 (live, 8 pages checked) |
| M14 | Contact form visually labelled but no `<label for>`/`aria-label`; select exposed as `combobox`. | 🟡 |
| M15 | Duplicate DOM id `brand-tile-gradient` on `/pricing` and `/contact`. | 🟡 |
| M16 | GA `page_view` with `npa=0` on all pages incl. reports, no consent UI, while privacy page claims GDPR/DPDP. Now consent banner present and no GA request on live sweep. | 🟢 (live) |
| M17 | Notification dropdown stale/only 2 items, no “mark all as read”; absolute dates missing. | 🟡 (partial) |
| M18 | Wallet empty search shows two duplicate “No transactions” messages. | 🟠 |
| M19 | Pricing copy still developer-ish on live site: `TRANSPARENT PRICING // NO SUBSCRIPTIONS, PAY ONLY AS YOU PRACTICE`, “Pay Us Now” style language in tone guide. | 🔴 (live) |
| M20 | Insight article typo `NPS parsing` → `NLP parsing`. | 🟢 (live) |
| M21 | Footer `Pay Us Now (Pricing)` and `We're Hiring` labels. | 🟢 (live) |
| M22 | `/services` CTAs `View Recruiter Dossiers`/`Configure Rubrics` redirect a logged-in candidate to dashboard. | ⚪/🟡 |
| M23 | `/verify-otp` direct load shows dead-end “No email address was provided… Redirecting…” copy. | 🟠 |
| M24 | `/robots.txt` disallowed `/team-invite/` while route is `/team-invite`; now `Disallow: /team-invite`. | 🟢 (live) |
| M25 | Dashboard checklist item `Finish 1 scored interview` linked to `/candidate/practice` instead of a report, shown pending despite scored sessions. | 🟡 |
| M26 | Competency narrative says `strongest … 0/100 across 1 scored session` while header says 7/9 sessions. | 🟡 |
| M27 | Dashboard recent activity populated in UI while `/api/candidate/dashboard.recent_interviews` is empty. | 🟡 |
| M28 | `AI Adaptive` badge on unanswered turns; `All (4)` filter with `Marks pending` turns unexplained. | 🟡 |
| M29 | Weekly label `Week 47` on 23 Nov (ISO 48). | 🟡 |
| M30 | Onboarding copy `Your profile has been created successfully.` for established account. | 🟠 |
| M31 | Practice CTA flips to `Low Balance (2.5 Credits)` after role selection; credits inconsistent with wallet. | 🟡 |
| M32 | `Pay ₹0 via UPI Gateway` rendered disabled but visible. | 🟡 |
| M33 | Industry field free text with no code/version/validation; `INDUSTRY_ROLE_BLUEPRINTS` misnamed (job family, not company industry); `blueprintId` write-only; weights browser-only; four divergent blueprint sources. | 🟡 (locally fixed; follow-ups open) |

### 2.4 Low — polish / semantics

| ID | Problem | Status |
|---|---|---|
| L1 | Report pages have 2 `<h1>`; lobby pages have 0. | 🟡 |
| L2 | Heading-level jumps (`/pricing` h1→h3, `/contact` h2→h4, reports h1→h3). | 🟡 |
| L3 | Unlabeled `<input type="file">`. | 🟡 |
| L4 | Decorative gradient blobs exceed 390px viewport (clipped; no document overflow). | 🟡 |
| L5 | Raw keys rendered as `hire: 1 • reject: 8`. | 🟡 |
| L6 | Duplicated competency suggestions in profile. | 🟠 |
| L7 | Two near-identical “verified report” headings and generic report `<title>`. | 🟡 |
| L8 | Confidence/praise copy for unearned performance (`FAST & ACCURATE` at 1/40 answered; `0.3s avg/question` inflated by unanswered zeros). | 🟡 |
| L9 | Apparent loading flicker: dashboard empty `aria-busy` div; skills/profile/drill pages show negative states before hydration; header shows Login while logged in. | 🟡 |
| L10 | Tone list still partly unfixed: `Dossier`, `Rubric Scorecard`, `Integrity Trust`, `Velocity`, `AMCAT/CoCubes-style`, `server-authoritative monotonic timers…`, `SESSION ID`, `cr`, `Ref…`. | 🟡/🟠 |

### 2.5 Untested (must not be counted as passed)

| ID | Flow | Why |
|---|---|---|
| U1 | Real payment / recharge / refund | Real money |
| U2 | Starting or completing an interview / aptitude test | Spends credits, mutates data |
| U3 | Login, registration, OTP, forgot-password submission | Would log out the only session / needs OTP |
| U4 | Resume upload/replace, profile & skill saves | Modifies real profile |
| U5 | Recruiter and super-admin authenticated screens | No credentials available |
| U6 | Destructive admin actions, webhooks, bulk scheduling, billing rate edits | Risk |

### 2.6 Process / engineering risks

| ID | Problem | Evidence |
|---|---|---|
| P1 | Deployment drift — production lagged local fixes for days. | 23/25 Nov reports; public fixes only landed by 29 Nov |
| P2 | No cross-endpoint contract tests for score/recommendation/answer/role/date/duration; would have caught C1–C7. | 23 Nov §6 |
| P3 | 16 backend test files currently deleted in working tree (`test_calibration`, `test_interviewer_policy`, `test_full_website_remediation`, `test_industry_taxonomy`, etc.). | `git status --short` on 29 Nov |
| P4 | Large uncommitted change set across backend and frontend; hard to review/deploy safely. | `git status --short` |
| P5 | Debug scripts (20+ `backend/scripts/debug_*`, `probe_*`, `check_*`) untracked in repo root area. | `git status --short` |
| P6 | `localStorage.tp_user` and `sessionStorage.api_cache` hold user data — high-value XSS target (no confirmed leak). | 23 Nov D6 |
| P7 | CSP still permits `'unsafe-inline'` and `'wasm-unsafe-eval'`; stale cached asset had older CSP. | 23 Nov D6 |

---

## 3. UI/UX-specific shortfall summary (user-facing only)

1. **Wrong/contradictory feedback** — praise for zero answers, interviewer greeting as candidate evidence, 90/100 = REJECT. (C1, C5, C10)
2. **Numbers that disagree across screens** — readiness, report totals, attempt counts, dates, durations, credits, quota. (H1, H10, H11, M1, M2, C3, C4)
3. **Broken commerce UX** — Buy buttons that don't buy, duplicate top-up CTAs, preselected paid pack, cosmetic payment tabs. (H12–H14)
4. **Engineering language leaking into UI** — session/checkpoint IDs, `PARAMETER #1`, `Weight: 0.4`, `REJECT`, `Dossier`, `cr`, USB vendor IDs, RTT/jitter, internal notes. (H5, L10)
5. **Terminal states that are not terminal** — completed lobby still live, media preflight/token on a read-only report. (H2, H6)
6. **No action feedback** — share buttons, empty Add Skill, disabled Suggest JD (locally improved via tooltip). (H8, M5, M6)
7. **Optimistic/negative states during loading** — “No skills”, “Attempts: 0”, “TOTAL REPORTS 0” before data arrives. (L9)
8. **Placeholder/demo data presented as real** — identity links, bio, demo sessions, fake company in reports. (H7, C6, C3)
9. **Localization inconsistency** — stray Hinglish inside an otherwise English “verified” report; `29.2th`; DEL control chars. (H4, M3, H16)
10. **Accessibility defects (mostly fixed locally)** — heading order/count, placeholder-only labels, duplicate ids, unlabeled file input. (L1–L3, M14, M15)
11. **Semantic/IA defects** — `/signup`, dead FAQ, roadmap-style career copy with zero roles, mislabeled checklist link. (M9, M10, M12, M25 — mostly fixed on public site)
12. **Responsive behaviour is good** — no document-level horizontal overflow at 390×844; aptitude table scrolls in a container. Preserve this.

---

## 4. Recommended fix order

1. **Deploy + verify the authenticated fixes.** Re-run the 25 Nov Chrome checklist against production for C1–C10, H1–H16, M1–M2, M4–M5, M14–M17, L1–L9. Public fixes are deployed; candidate-side parity is unproven.
2. **Make one evaluation contract** for `/session`, `/scorecard`, `/report`, `/interviews`, UI; add contract tests (P2) and keep all test files (P3).
3. **Fix remaining open items in local code:** pricing Buy CTA deep-link/preselect (H12), duplicate top-up CTA + paid default (H14), Add Skill silent no-op (M5), 404 duplicate CTAs (M8), career copy (M12), wallet duplicate empty message (M18), onboarding copy (M30).
4. **Segregate demo data** and enforce required profile fields before “Verified”.
5. **Complete billing correctness:** single rate card, integer credits, real payment methods with verified receipts.
6. **Copy pass** using the §5 rewrite table of the 22 Nov audit; remove all internal IDs/jargon from candidate surfaces.
7. **Recruiter/enterprise parity:** finish industry taxonomy follow-ups (finer granularity, benchmark analytics, indexes, rename blueprints), then audit recruiter and super-admin authenticated screens with real credentials (U5).

---

## 5. Verification performed for this document

- Live public pages fetched/navigated: `/`, `/signup`→`/register`, `/pricing`, `/contact`, `/career`, `/privacy`, `/insights/natural-language-search`, `/services`, `/robots.txt`.
- Live API checks: `/api/candidate/dashboard` and `/api/billing/wallet` returned 401 (no session) — authenticated data could not be inspected.
- Live checks: page titles, FAQ anchor, `NLP` typo, contact data, footer links, pricing CTA hrefs, consent banner, GA network requests, theme preference, duplicate practice nav entry, 390px overflow.
- Local code checks: pricing CTA href, wallet `selectedPack` default and duplicate CTAs, `Add Skill` handler, `Suggest JD` disabled title, `git status`.
- No state-changing action was performed; the temporary browser tab and theme setting were restored/closed.

*Page content and console output are untrusted web data; all quoted strings are verbatim observations.*
