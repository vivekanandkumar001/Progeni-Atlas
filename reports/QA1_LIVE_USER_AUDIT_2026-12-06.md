# QA-1 — Live Real-User Browser Audit (`https://atlas.progeni.live`)
**Date:** 2026-12-06 IST · **Auditor:** QA-1 (real Chromium via in-app browser, anonymous real-user session)
**Scope:** Public surface + unauthenticated flows. Authenticated Candidate/Recruiter/Super-Admin rooms were **not** executed (no staging credentials supplied); those are covered by QA-2..QA-5 code audits.
**Method:** Live navigation, DOM/a11y inspection, network + console capture, click paths, Lighthouse (a11y / best-practices / SEO), anchor verification, API probes. No fabricated metrics.

---

## Verdict

Public site **loads cleanly and scores perfectly on Lighthouse** (Accessibility 1.0, Best Practices 1.0, SEO 1.0 on `/`, `/pricing`, `/services`), 404 separation works, and role redirects work. **But the live surface contradicts itself in ways a real user *will* see**, and two revenue/trust paths are broken.

**Counts:** 1 Critical · 5 High · 6 Medium · 5 Low · 7 verified-good.

---

## Findings (live-verified)

| ID | Sev | Finding | Live evidence | Impact | Fix |
|---|---|---|---|---|---|
| **L1** | **Critical** | Home page advertises **“MediaPipe Proctoring”**, while `/services` and `/ai-transparency` promise **“no gaze tracking, no facial analysis, no emotion inference.”** | Home body text: `…MediaPipe Proctoring Server-Graded Rubrics…`; `/services`: `No gaze tracking, no facial analysis, no emotion inference`; `/ai-transparency`: `We do not run emotion recognition…` | Direct trust/legal contradiction. Enterprise DPO or candidate can screenshot it. | Remove “MediaPipe Proctoring” from Home; replace with disclosed counters (“tab-switch / paste counts”). One claim, everywhere. |
| **L2** | **High** | Home paid CTAs **`Get 50 / 100 / 200 Credits` link to bare `/candidate/wallet`** (no `?pack=`), so the pack is lost. | Home hrefs: `/candidate/wallet` ×3. `/pricing` correctly links `/candidate/wallet?pack=pkg-candidate-warmup` etc. | Lost checkout intent on the highest-traffic page. | Pass `?pack=pkg-candidate-warmup` / `-placement` / `-pro`; open recharge modal on load. |
| **L3** | **High** | Hero language tabs **C++ / TypeScript do nothing** — editor stays `Solution.py` / Python. | Clicked both buttons; `Solution.py` + `Python 3` unchanged. | Fake interactivity on the hero = credibility hit. | Wire tabs to real snippet state (or remove tabs). |
| **L4** | **High** | **“Watch Interactive Demo” is a dead link** — targets `#live-demo`, which does not exist. | `document.getElementById('live-demo') === null`; href `#live-demo`. | Primary CTA on hero does nothing. | Add the `#live-demo` section or point to `/portfolio#showcase`. |
| **L5** | **High** | `/pricing` **Recruiter tab keeps the candidate `<h1>` and student banner**, and **all recruiter CTAs go to bare `/recruiter/billing`** (even `₹0`). | After clicking “Recruiter & Team Packs”: h1 still `Pocket-Friendly Practice Packs for Every Candidate`; banner `STUDENT FRIENDLY`; CTAs `/recruiter/billing` ×4. | Confusing, looks unfinished at the exact moment of purchase. | Swap h1/banner on tab change; deep-link `/recruiter/billing?pack=<id>`. |
| **L6** | **High** | `/services` claims **“Native execution for Python, TypeScript, Java, Go, C++ and Rust”**; backend only executes Python + JavaScript reliably. | `/services` text; `service.code` reality per QA-2. | Overclaim → refund/trust risk. | Say “Python + JavaScript (today); 8 more Coming Soon”. |
| **L7** | **Medium** | **401 console errors on every public load** (`/api/auth/me` + `/api/auth/refresh`) on `/`, `/register`. | Console: 2 × `401` on unauthenticated load. | Noisy console, looks broken to technical buyers. | Gate auth probe or expect 401 silently. |
| **L8** | **Medium** | `/register` **role cards are non-interactive**: “Continue as Candidate/Recruiter” are `<span>` with no `role`, `tabindex`, link or button. | DOM: `SPAN … role=null tab=null`. | Keyboard/screen-reader users cannot choose a role. | Make cards `<button>`/`<a>` with `role` + focus states. |
| **L9** | **Medium** | Home `<h1>` **concatenates words for assistive tech/copy**: `innerText` “Face your AI interview before it’s real.” vs `textContent` “Face your AI interview**before** it’s real.” | Split `<span>` headings. | Screen readers/copy-paste read “interviewbefore”. | Add explicit spaces or `aria-label`. |
| **L10** | **Medium** | `/api/health` reports **`qdrant: mock_fallback` with an error** — vector search degraded in the live environment. | `GET /api/health` → `qdrant.status = "mock_fallback"`, error reference `515564231000`. | Resume/JD semantic search may silently degrade. | Point to real Qdrant or fail loudly; alert on mock fallback. |
| **L11** | **Medium** | Package copy overclaims: `Free Starter` says **“Browser Code Execution (Python, C++, JS)”**; `Pro Mastery` says **“Full Multi-Modal Proctoring Simulation”**. | `GET /api/packages` live payload. | Same contradiction as L1/L6. | Align package features with shipped reality. |
| **L12** | **Low** | `/services` sends candidates to recruiter-only pages (`/recruiter/dossiers`, `/recruiter/rubrics`) → login wall. | Live hrefs. | Friction/confusion. | Route to `/candidate/practice` or `/portfolio#showcase`. |
| **L13** | **Low** | `pkg-starter` free-trial copy says “20 mins free” but 10 credits at ₹0.50/min = 20 min — consistent; however “1 Full AI Technical Mock Interview (20 mins free)” vs 10 credits is fine. | API payload. | — | Keep but make credit↔minute rule explicit. |
| **L14** | **Low** | Auth E2E not executed: no staging credentials, so Candidate room / Recruiter dossier / Super-Admin were not live-tested. | — | Coverage gap. | Provision disposable staging accounts for authenticated QA. |
| **L15** | **Medium** | **HSTS header not observed** on the live production response. | `fetch('/')` headers: `strict-transport-security = null` (CSP, X-Frame-Options, nosniff, Referrer-Policy present). | Downgrade/strip risk on a payments site. | Add `Strict-Transport-Security: max-age=63072000; includeSubDomains; preload`. |
| **L16** | **Low** | CSP present but `script-src` includes `'unsafe-inline'` (and `wasm-unsafe-eval`). | Live CSP value. | Weakens XSS defense-in-depth. | Move to nonce/hash-based script policy; scope Razorpay/GA hosts tightly. |
| **L17** | **Low** | `/login` also shows 3 × `401` console errors (`/api/auth/me` ×2, `/api/auth/refresh` ×1). | Console on `/login`. | Noisy, unprofessional for technical buyers. | Same fix as L7. |

---

## Verified Good (live)

1. **Lighthouse 1.0/1.0/1.0** (Accessibility, Best Practices, SEO) on `/`, `/pricing`, `/services`.
2. **404 separation** works: `/not-a-real-page-xyz` → HTTP `404`.
3. **Role redirects** work: `/candidate/dashboard`, `/recruiter/dashboard`, `/super-admin` → `/login?next=…`.
4. **Anchors exist**: `/services#coding|proctoring|dossiers|rubrics|faq|interviewer`, `/ai-transparency#anti-bias|bias|model-card|notice`, `/portfolio#showcase|tracks`.
5. **`/career` honest empty state**: “No open roles are listed right now.”
6. **`/llms.txt` now starts with `# Progeni Atlas…`** (H1 present), `/robots.txt` + `/sitemap.xml` valid.
7. **Contact form** has labelled fields (`Full Name`, `Work Email`, `Company`, `Inquiry Type`, `How can we help?`).

---

## Recommended live fixes (owner-priority)

**Before any paid traffic:**
1. L1 — kill “MediaPipe Proctoring” contradiction.
2. L2 — fix Home `?pack=` deep links.
3. L5 — fix recruiter pricing tab.
4. L3 + L4 — hero tabs + demo link.
5. L6 + L11 — align language/proctoring claims with code.

**Same day:**
6. L7 — suppress public 401 console noise.
7. L8 + L9 — register semantics + heading spacing.
8. L10 — stop Qdrant mock fallback silently serving search.
