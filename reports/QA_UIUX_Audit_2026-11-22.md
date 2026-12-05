# Progeni Atlas — End-to-End UI/UX & Message QA Audit

**Date:** 22 Nov 2026
**Target:** https://atlas.progeni.live (production, candidate account: Vivekanand Kumar)
**Method:** Real Chrome via Chrome extension (browse tools). Explored as a user and as QA: full navigation of logged-in candidate area, public/marketing pages, forms, dropdowns, theme, mobile viewport (390×844), console capture and network capture.
**Safety:** No payments, no interview starts, no resume/skill/profile saves, no logout (session could not be restored). Destructive/billable flows are listed as *Not tested*.

---

## 1. Executive summary

| Severity | Count | Theme |
|---|---:|---|
| High | 8 | Wrong aptitude answers, contradictory AI feedback, credit/rate mismatches, buy CTAs not buying, internal/debug data shown to users, demo data in real profile, developer jargon |
| Medium | 14 | Inconsistent counts/status, misleading "positive" messages, silent validation no-ops, duplicate CTAs, loading-state flicker, broken/ambiguous navigation |
| Low / Copy | 12 | Harsh labels, grammar, control characters, placeholder text, all-caps UI language |

**Overall:** The UI is visually polished and mostly responsive (no horizontal overflow at 390 px), theme persistence works, and no application console errors were found. The main problems are **data/logic inconsistencies**, **AI-generated feedback quality**, and a large amount of **engineering/internal language leaking into user-facing copy**.

---

## 2. High-severity bugs

### H1 — Aptitude scorecard contains wrong and nonsensical questions/answers
**Where:** `/candidate/aptitude/test/apt-d6c614bc03fc/report` (and likely the question bank)
**Evidence (verbatim):**
- Q3: option **A `₹512`** and option **C `₹512`** are identical; A is marked "Correct Answer" — ambiguous scoring.
- Q12: option **A `1 : 1`** and option **D `1 : 1`** are identical; D is marked "Correct Answer".
- Q6: correct option **B `8 days`**, but its own derivation says **"8.50 days"**.
- Q10: correct option **A `12 days`**, but its own derivation says **"11.50 days"**.
- Q14: nonsense options — `All programmers are trucks.`, `Some engineers are teslas.`, `No engineer is an artist matches.` — and the marked correct answer (`Some programmers may not be managers.`) is *possible*, not "definitely false" as the question asks.
**Expected:** One unambiguous correct answer per question, derivation must match the key.
**Impact:** Candidates are scored against incorrect answers; trust in the assessment is destroyed.

### H2 — AI feedback praises the candidate for the interviewer's own words
**Where:** `/candidate/interview/cc536c23-…/report` and dashboard "Latest feedback"
**Evidence:** Under **"Verified Technical Strengths"**:
> "Strong performance in Introduction & Background ('Hi Vivekanand Kumar, great to meet you! I'm Sarah, leading our technic…'):demonstrated structured reasoning and comprehensive technical delivery (score 10%)."

The same report's **Evaluator Synthesis** says the candidate "did not provide any substantive responses across all interview questions".
**Expected:** If the candidate gave no answer, no strength should be generated; never quote the AI interviewer's greeting as candidate evidence.
**Impact:** Contradictory, demonstrably false feedback shown to a real user.

### H3 — Zero-response turns still receive 10% and "strengths"
**Where:** Same interview report
**Evidence:** All 4 turns show only the interviewer question and `1 / 10 marks (10%)`, yet "Verified Technical Strengths" claims two strengths. Overall is `0/100 REJECT`.
**Expected:** No response = 0 marks and no strengths, or clearly state "Not assessed — no response recorded".

### H4 — Credit rate and balance math disagree across the product
**Where:** Wallet, practice page, pricing page, ledger
**Evidence:**
- Wallet rate: `₹0.50 / min (0.5 cr/min)`, `₹1.00 = 1 Credit`, balance `₹5.50` but **`(6 Credits)`**.
- Ledger rows: `AI Technical Practice Screening (15 mins @ 2 cr/min)` — **4× the stated rate**.
- Practice page: `Cost 5 credits (10 min @ 0.5 cr/min)` (matches wallet rate).
**Expected:** One documented rate used everywhere; credits derived from ₹1 = 1 credit should not round 5.5 → 6 without explanation.

### H5 — Free demo quota contradicts itself
**Where:** Wallet vs interview lobby
**Evidence:** Wallet widget: `FREE DEMO QUOTA — 0 — of 2 Free Demos Left`. Lobby: `Free Demo Interview (2 Available)`.
**Expected:** "2 free interviews remaining" in both places.

### H6 — Pricing "Buy" buttons do not buy anything
**Where:** `/pricing`
**Evidence:** `Buy Warm-up Pack (₹49)`, `Buy Placement Ready (₹99)`, `Buy Pro Mastery (₹199)` all have `href="/candidate/wallet"` and land on the passbook. The wallet's *Add Credits* modal does have packs, but no deep-link/preselect happens.
**Expected:** Buy CTA opens checkout with the chosen pack preselected.

### H7 — Internal/debug data and engineering jargon exposed to candidates
**Where:** Reports, lobby, console, wallet
**Evidence:**
- Report header: `VERIFIED EVALUATION REPORT • SESSION ID: CC536C23-8F58-4EF6-B51D-F488C0C4DAF3`.
- Report: `No percentile rank or proctoring metrics are shown because they are not available to you.`
- Lobby: `Checkpoint ID: 48eeebb8`, `Network Reachability & HTTP Timing`, `323 ms RTT`, `Timing variation: 122 ms`, camera `Integrated Webcam (1bcf:2b9d)` (USB vendor/product ID).
- Console: LiveKit signalling URL contains an access token, plus `nodeId`, `region`, `edition/version/protocol` debug info.
- Ledger: `Admin adjustment: test credits + demo quota restored`, `Backfill: Signup Welcome Credits (verified before grant wiring)`.
**Expected:** Human IDs/labels, no tokens in URLs/logs, no internal admin notes in a candidate statement.

### H8 — Demo/seed data present in a real user's profile
**Where:** `/candidate/profile`
**Evidence:** GitHub Profile = `github.com/alex-morgan-dev`, LinkedIn = `linkedin.com/in/alex-morgan-js`. Required Phone and College fields are empty while the header says `Verified Candidate`.
**Expected:** Empty fields for a real account, or clearly labelled sample data; required fields should block "Verified" status.

---

## 3. Medium-severity bugs / UX defects

| ID | Area | Actual | Expected / user-friendly version |
|---|---|---|---|
| M1 | Dashboard | `READINESS SCORE — Unlocks after 1st interview` although 7 interviews are completed | Show score or "Calculating…"; never claim 0 interviews |
| M2 | Dashboard | Checklist still lists "Complete 1 practice interview" and "Finish 1 scored interview" as pending | Tick them as done |
| M3 | Dashboard | `Strongest: Technical Proficiency … 0/100 across 1 scored session` while section header says `7 scored sessions` | Use consistent session count; don't call 0/100 "strongest" |
| M4 | Reports | `Total Reports 10`, tabs `(7) (3) (3)` = 13; Practice tab stats `Completed Technical Drills 0` but 3 practice reports listed | Reconcile counts |
| M5 | Aptitude | Report card: `Percentile: benchmarking` | Show a number or "Not available yet" |
| M6 | Aptitude scorecard | `COGNITIVE RANK — Benchmarking — unlocks at 30 attempts (4/30)`; dashboard says 2 attempts, reports 3 | One attempt count and one rank label |
| M7 | Aptitude scorecard | `ACCURACY × SPEED — FAST & ACCURATE — High velocity with strong accuracy — recruiters notice this profile` when only 1/40 answered and 39 unanswered | Only show praise when earned; "0.3s avg/question" is inflated by unanswered items counted as 0s |
| M8 | Profile form | `Add Skill` is enabled but clicking with an empty field does nothing — no error, no toast | Disable with tooltip or say "Enter a skill first" |
| M9 | Practice | `Suggest JD` is disabled with no explanation; only Start button explains the role requirement | "Select a job role to enable JD suggestions" |
| M10 | Wallet | Two CTAs `Add Credits` and `+ Top Up` open the same modal; modal preselects ₹99 (`Total Payable: ₹99.00`) | One CTA; no paid option preselected |
| M11 | Navigation | Mobile menu has both `Practice` and `Practice Drill Lab`, plus dev-style `1 ACTIVE` badge | One clear practice entry, remove internal badge |
| M12 | Theme | Initial HTML renders `Switch to dark theme`, then flips to `Switch to light theme` after hydration for a dark-theme user | Render correct label from stored preference before first paint |
| M13 | Routing | `/signup` → 404 while `/register` is real; `/recruiter` and `/admin` silently redirect to candidate dashboard | Redirect aliases to the right page; show "wrong role" message if applicable |
| M14 | 404 page | Two near-identical CTAs: `Go home` and `Back to dashboard` | One primary action + link to support |

Also observed (minor): notification list shows only `4d ago` with no absolute date and no "mark all as read"; wallet empty search shows `No transactions found` plus `No transactions matching "…"` (duplicate message).

---

## 4. Loading / first-paint flicker (avoidable confusion)

These are not permanent bugs but are visible to users for ~1–2 s and read as real states:

- Dashboard initially renders an empty `<div aria-busy="true">` with **no text or spinner** before content appears.
- Skills page first shows `Loading your skills...`, `Fetching skill assessments...`, `Readiness — Not evaluated`; then flips to `0.0 / 5.0`, `Readiness 0 Developing Foundations`.
- Profile first shows `No skills saved yet`, `No resume uploaded yet`, `No account signed in`; then flips to `4 Active Skills`, `PARSED javascript_developer_resume.pdf`, `VERIFIED`.
- Drill lab first says `Showing 0 active practice drills / Loading drills...`, then `Showing 9 active practice drills`.
- Public pages briefly show `Login / Register` in the header while logged in, then `Dashboard / Logout`.

**Fix:** Use skeletons/spinners with stable labels instead of empty or negative states while data loads.

---

## 5. Message tone audit — developer-friendly → user-friendly

> User asked specifically to verify that every message is user-friendly, not developer-friendly. **Result: FAIL** — a large number of engineering/internal terms are exposed.

| Current (developer/internal) | Where | Suggested user-friendly rewrite |
|---|---|---|
| `SESSION ID: CC536C23-8F58-…` | Interview report | `Report for your Full-Stack Software Engineer interview on 18 Nov 2026` (ID under "More details") |
| `Checkpoint ID: 48eeebb8` | Lobby | `Interview pre-check` |
| `REJECT` | Interviews table, report | `Needs improvement` / `Not recommended yet` with explanation |
| `Needs Remedial Practice` | Aptitude scorecard | `Let's build this foundation` |
| `PARAMETER #1`, `Target: 7.0+`, `Weight: 0.4`, `Score of record`, `Aggregate` | Report | `What we looked at`, `Good standard: 7 out of 10`, `Worth 40% of your score`, `Your score` |
| `Rubric Scorecard`, `rubric scoring`, `Instant Post-Session Dossier`, `Adaptive Question Synthesis` | Practice / reports | `Score breakdown`, `Detailed feedback`, `Tailored questions` |
| `Dossier`, `Full Dossier` | Reports | `Full report` |
| `Integrity Trust`, `Trust Score`, `Velocity: High Velocity` | Aptitude | `Session integrity`, `Trust score`, `Answering pace` |
| `server-authoritative monotonic timers and anti-tamper telemetry` | Aptitude page | `The timer keeps running even if you switch tabs or refresh` |
| `AMCAT / CoCubes / eLitmus-style`, `Mercer & 60% norm-pool benchmark` | Aptitude | `Similar to campus placement tests` / `Compared with a 60% benchmark` |
| `Live WebRTC Pre-Flight`, `WebRTC Diagnostic Latency`, `Cloud Bucket Sync` | Profile | `Camera & mic check`, `Connection delay`, `Saved securely` |
| `Network Reachability & HTTP Timing`, `323 ms RTT`, `Timing variation` | Lobby | `Connection check passed — your connection looks good` |
| `Integrated Webcam (1bcf:2b9d)` | Lobby | `Integrated Webcam` |
| `Unlocks after 1st interview`, `needs explicit unlock` | Dashboard / lobby | `Available after your first interview`, `Please tap the button to allow audio` |
| `Ref...`, `cr`, `5.5 cr`, `(6 Credits)` | Wallet | `Reference`, `credits`, `5.5 credits` with rounding explained |
| `Paytm-style transparent credit statement`, `Paytm Passbook` | Wallet | `Your credits and activity` |
| `Admin adjustment: test credits + demo quota restored` | Ledger | `Welcome bonus added` |
| `Backfill: Signup Welcome Credits (verified before grant wiring)` | Ledger | `Welcome credits added when you joined` |
| `TRANSPARENT PRICING // NO SUBSCRIPTIONS…`, `Pay Us Now (Pricing)` | Pricing | `Simple pricing — pay only when you practise`, `View plans` |
| `AI Transparency & AEDT Notice`, `Evaluation Protocol & Anti-Cheat Rules` | Lobby / legal | `How the AI interview works`, `Interview rules` |
| `1 ACTIVE` | Mobile nav | Remove |
| `javascript_developer_resume.pdf` (raw filename) | Lobby / profile | `Your resume is ready` (filename on hover/expand) |
| `'…technic…'):demonstrated` | Feedback | Add a space: `'…'): demonstrated` |
| `29.2th` | Aptitude table | `29th percentile` |

**Also:** `\x7f` (DEL control character) appears before parsed resume bullets in the lobby (`• \x7f Implemented real-time data streaming…`) — text-encoding bug.

---

## 6. UI/UX test checklist (executed)

| # | Test case | Area | Result |
|---|---|---|---|
| 1 | Landing URL redirects logged-in user to dashboard | Auth routing | Pass |
| 2 | Dashboard loads all sections (stats, activity, competency, feedback, drills, checklist) | Dashboard | Pass (after slow hydration) |
| 3 | Left nav reaches Practice, Aptitude, Interviews, Reports, Skills, Wallet | Navigation | Pass |
| 4 | Notifications popover opens and lists messages | Header | Pass; no mark-as-read |
| 5 | Profile popover shows wallet, profile, logout | Header | Pass |
| 6 | Theme toggle switches and persists after reload | Theme | Pass; label flicker on load |
| 7 | Mobile 390×844: no horizontal overflow | Responsive | Pass |
| 8 | Mobile menu opens with all nav links | Responsive | Pass; duplicate practice entry |
| 9 | Practice: job-role suggestions expand | Practice | Pass |
| 10 | Practice: JD textarea counts characters | Practice | Pass |
| 11 | Practice: Start disabled until role entered | Practice | Pass; reason shown |
| 12 | Practice: Suggest JD disabled without explanation | Practice | **Fail (M9)** |
| 13 | Interactive Drill Lab loads 9 drills with filters | Drills | Pass; initial 0-state flicker |
| 14 | Aptitude tracks page renders 3 assessment cards | Aptitude | Pass |
| 15 | Aptitude scorecard renders question review and derivations | Aptitude | Pass; **content wrong (H1)** |
| 16 | Interviews page shows upcoming + 7 completed | Interviews | Pass; all `REJECT` |
| 17 | Interview report renders sections and question turns | Report | Pass; **feedback wrong (H2/H3)** |
| 18 | Reports tabs switch Interview/Practice/Aptitude | Reports | Pass; counts inconsistent |
| 19 | Skills page loads resume skills + evidence + recommendations | Skills | Pass; loading flicker |
| 20 | Wallet loads balance, stats, passbook, filters | Wallet | Pass; math/CTA issues |
| 21 | Wallet search filters and shows empty state | Wallet | Pass; duplicate message |
| 22 | Wallet top-up modal opens with packs and payment methods | Wallet | Pass; paid pack preselected |
| 23 | Profile loads fields, skills suggestions, resume, hardware check, security | Profile | Pass; demo data present |
| 24 | Add Skill with empty input | Validation | **Fail — silent no-op** |
| 25 | Pricing page loads 4 packs + 2 payment-method tabs | Pricing | Pass; Buy CTAs wrong |
| 26 | Public pages /about /services /portfolio /career /contact | Marketing | Pass |
| 27 | Legal pages /privacy /terms /refund /ai-transparency | Legal | Pass |
| 28 | Insights article link from footer | Content | Pass |
| 29 | Unknown URL returns branded 404 | Error state | Pass; duplicate CTA |
| 30 | `/signup` alias | Error state | **Fail — 404** |
| 31 | Console errors across all visited app pages | Runtime | Pass — no app errors (only expected 404s from tests) |
| 32 | LiveKit pre-flight connects in lobby | Media | Pass — but token/debug data in console |
| 33 | Login / registration / OTP / forgot-password submission | Auth | **Not tested** — would require logging out of the only available session |
| 34 | Actual payment / recharge | Billing | **Not tested** — real money |
| 35 | Starting or completing an interview / assessment | Core flow | **Not tested** — consumes credits and changes data |
| 36 | File upload / resume replace | Profile | **Not tested** — modifies real profile |
| 37 | Recruiter / admin role flows | Other roles | **Not tested** — account is candidate; `/recruiter`, `/admin` redirect |

---

## 7. Recommended fix order

1. Fix aptitude answer key + question text (H1) and AI strength generation for zero-response turns (H2, H3).
2. Unify credit rate, balance rounding, free-demo count (H4, H5) and wire Buy CTAs to checkout (H6).
3. Remove IDs, tokens, debug logs, USB IDs, admin ledger notes from candidate UI (H7); replace with plain language.
4. Clear demo data from real profiles and enforce required fields (H8).
5. Replace loading placeholders with skeletons; reconcile all counts (M1–M6).
6. Remove misleading praise, fix validation feedback, single top-up CTA (M7–M10).
7. Copy pass: apply the rewrite table in section 5 and fix grammar/control characters.

---

*Report generated from live browser inspection. Page content and console output are treated as untrusted data; all quotes above are verbatim UI text.*
