# Progeni Atlas — Live E2E Sweep in Chrome (29 Nov 2026)

**Target:** `https://atlas.progeni.live`
**Method:** read-only browser sweep in the connected Chrome; one tab opened and closed; **no login/logout, payment, interview start, aptitude submission, profile save, registration/OTP submission or admin action**.
**Important:** This reports **production state only**. The local commits in this working tree are *not deployed*, so `LOCAL-FIXED / DEPLOY-UNVERIFIED` items below are still broken live.

---

## 1. Status legend

| Status | Meaning |
|---|---|
| ✅ `PROD-FIXED` | Confirmed working on production during this sweep |
| ❌ `PROD-BROKEN` | Confirmed broken on production during this sweep |
| 🟡 `LOCAL-FIXED / DEPLOY-UNVERIFIED` | Fixed in the local commits; production still shows the old behavior |
| ⚪ `OPEN` / `UNTESTED` | Needs a product decision, credentials, or a state-changing flow that was intentionally avoided |

---

## 2. Result summary

| # | Check | Observed on production | Status |
|---|---|---|---|
| 1 | `/signup` | Redirects to `/register` (account-type chooser) | ✅ PROD-FIXED |
| 2 | `/careers` alias | Redirects to `/career` | ✅ PROD-FIXED |
| 3 | `/#faq` direct load | `location.hash = #faq`, element `id="faq"` exists, `scrollY ≈ 6727` | ✅ PROD-FIXED |
| 4 | FAQ accordion | “What is Progeni Atlas?” opens; FAQ text 1,582 → 1,945 chars | ✅ PROD-FIXED |
| 5 | `/api/packages` on `/pricing` | HTTP 200 (~0.5–2.5 s); initial “Loading free trial details…” is transient | ✅ PROD-FIXED |
| 6 | `/contact` | Real team mailboxes shown (`sales@progeni.live`, product support, etc.) | ✅ PROD-FIXED |
| 7 | `/robots.txt` | Present; allows public pages/llms, disallows `/api/`, `/candidate/`, `/recruiter/`, `/super-admin/`, `/admin/` | ✅ PROD-FIXED |
| 8 | Analytics / GA | No `google*` request captured | ✅ PROD-FIXED |
| 9 | Role gates (anonymous) | `/candidate/dashboard`, `/candidate/wallet`, `/candidate/profile`, `/recruiter`, `/super-admin`, `/admin` all → `/login?next=…` with “Please sign in to continue.” No privileged data rendered | ✅ PROD-FIXED |
| 10 | Console | No console errors on homepage, pricing, career, contact, login/register or FAQ | ✅ PROD-FIXED |
| 11 | `/pricing` copy | Live: `TRANSPARENT PRICING // NO SUBSCRIPTIONS, PAY ONLY AS YOU PRACTICE` (uppercase dev-style banner) | ❌ PROD-BROKEN / 🟡 local fixed (M19) |
| 12 | Paid Buy CTA deep-link | Live hrefs are bare `/candidate/wallet` (3×), no `?pack=<id>`; clicking/navigating lands on `/login?next=%2Fcandidate%2Fwallet` | ❌ PROD-BROKEN / 🟡 local fixed (H12) |
| 13 | `/career` + `/careers` | Live: `JOIN OUR GLOBAL TEAM`, `View Careers`, `Showing 0 active roles across all departments`, `No openings right now` while zero roles are listed | ❌ PROD-BROKEN / 🟡 local fixed (M12) |
| 14 | `/verify-otp` direct load | Redirects to `/register` account-type chooser; no explicit “no pending verification” message on production | 🟡 LOCAL-FIXED / DEPLOY-UNVERIFIED (M23) / ⚪ needs product decision |
| 15 | Anonymous unknown route | `/not-a-real-page-404` → `/login?next=%2Fnot-a-real-page-404` instead of the 404 page | ⚪ OPEN (by current design — see §4) |
| 16 | Consent banner | Not visible in this browser profile; `localStorage`/`sessionStorage` empty (may already be accepted via cookie) | ⚪ UNTESTED |
| 17 | Authenticated candidate/recruiter/admin flows | No credentials available | ⚪ UNTESTED |

---

## 3. Details of the confirmed production issues

### 3.1 Pricing (H12, M19)
Live page text begins with:

> TRANSPARENT PRICING // NO SUBSCRIPTIONS, PAY ONLY AS YOU PRACTICE

The local fix replaces this with plain copy and links paid CTAs to `/candidate/wallet?pack=<id>`; the wallet then honours `?pack=`. **Production still has neither.** Buy CTA hrefs captured live: `/candidate/wallet`, `/candidate/wallet`, `/candidate/wallet`.

Route check (direct navigation to the CTA target, no purchase):
`/candidate/wallet` → `/login?next=%2Fcandidate%2Fwallet` — the gate itself works; the missing piece is the pack deep-link.

### 3.2 Careers (M12)
Live page simultaneously claims hiring and lists zero roles:

> JOIN OUR GLOBAL TEAM … View Careers … Showing 0 active roles across all departments … No openings right now

Local commit `fe62b3e` removes the hiring claim, changes the zero-role CTA to `Learn about Progeni` (`/about`), and shows `No open roles are listed right now.` / `No open roles listed`. **Not deployed.**

### 3.3 Direct `/verify-otp`
Production redirects anonymous direct loads to `/register`. The local tree has a clearer direct-load branch with a registration link; this needs deployment and a product decision on whether redirect-to-register is acceptable.

---

## 4. Why an anonymous 404 goes to login

`frontend/web/src/proxy.ts` runs on every non-asset route (`matcher` excludes `/api`, `_next`, static files, `robots.txt`, `sitemap.xml`, etc.). Any path not in `PUBLIC_EXACT`/`PUBLIC_PREFIXES` is treated as protected and redirected by `redirectToLogin()`. That includes typo URLs, so an anonymous 404 never reaches `not-found.tsx`. This is **current intended middleware behavior**, but it is worth a UX decision: a 404 page for unknown public URLs is usually preferable. Local `not-found.tsx` (single `Go home` CTA) therefore remains **deploy-unverified/unreachable anonymously**.

---

## 5. Lighthouse on production homepage

| Category | Score |
|---|---|
| Accessibility | **0.96** |
| Best Practices | **1.00** |
| SEO | **1.00** |

Failures reported:
1. `color-contrast` — some text/background pairs below sufficient contrast.
2. `label-content-name-mismatch` — visible label text differs from accessible name on some controls.

Neither was reproduced as a functional failure; both need a targeted a11y fix pass.

---

## 6. Harness/tool note

The browser `click` tool twice failed with `DOM.getNodeForLocation` when aiming at the pricing CTA and FAQ disclosure. This is a **browser-automation limitation, not a product bug**: page-side hit-testing showed the CTA visible, `pointer-events: auto`, with the top element being its own child `<span>`. Route verification was done by direct navigation, and the FAQ accordion was verified with a page-side click (text length 1,582 → 1,945).

---

## 7. Not tested by design / next steps

- **Untested:** login/logout, registration/OTP submission, payments/refunds, interview start, aptitude submission, resume/profile saves, destructive admin actions.
- **Blocked:** all authenticated candidate/recruiter/super-admin screens (no credentials).
- **Next:** deploy the reviewed commits to staging, then re-run this sweep plus the authenticated checklist in `STAGING_PR_BRIEF_2026-11-29.md`; confirm H12/M12/M19 flip to `PROD-FIXED` before production release.
- **Open:** decide the anonymous-404 policy, fix the two Lighthouse a11y findings, and supply test credentials.

*All observations above are from this live Chrome session on 29 Nov 2026; local builds were not deployed during the sweep.*
