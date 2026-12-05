# Local Dev Server — Chrome Extension Check (29 Nov 2026)

**Method:** real Chrome via the connected `browse` extension → local Next dev server on `http://localhost:3100`.
**Scope:** read-only public pages + console. **No login, interview start, submit, save, payment or any state-changing action.**
**Status:** `LOCAL VERIFIED (UI/console only)` — this is **not** a latency measurement and **not** a production re-check. Production statuses are unchanged.

---

## 1. Setup

- `npm run dev -- -p 3100` started in the background from `frontend/web` (predev copied MediaPipe assets).
- Local Flask backend on `127.0.0.1:5000` was **not running**. Per `next.config.ts`, dev `/api/*` rewrites target that host, so API-backed widgets returned 502. This is an environment gap, not a product regression.
- Console capture was enabled before navigating; tab was closed and capture stopped afterwards.

## 2. Results

| Page | HTTP | Observed | Verdict |
|---|---|---|---|
| `/` | 200 | Full homepage renders; headings, FAQ groups, footer links present. Console: only React DevTools info + HMR connected. | ✅ clean |
| `/pricing` | 200 | H1 `Pocket-Friendly Practice Packs for Every Candidate`; new copy `SIMPLE ONE-TIME PACKS. PAY ONLY WHEN YOU PRACTISE.`; **no** `NO SUBSCRIPTIONS, PAY ONLY AS YOU PRACTICE`. Pack cards show a loading state because `/api/packages` is 502 locally. | ✅ local copy fix visible |
| `/career` | 200 | H1 `How we make hiring decisions clearer`; **no** `JOIN OUR GLOBAL TEAM`, **no** `Showing 0 active roles` / `No openings right now`. `/api/careers/openings` is 502 locally, so no roles are listed. | ✅ local copy fix visible |
| `/signup` | 200 → redirect | Lands on `/register` with the account-type chooser. | ✅ redirect intact |
| `/this-page-does-not-exist` | 200 → redirect | Lands on `/login?next=%2Fthis-page-does-not-exist`. Known open UX decision (non-public paths are protected by `proxy.ts`), unchanged. | ⚪ open by design |

## 3. Console

No React/JS exceptions, no hydration errors, no uncaught errors. All `error` entries were `Failed to load resource: 502` for `/api/packages` (×2 pages), `/api/careers/openings` (×2) and `/api/auth/me` (×2) — expected with no local backend. One `WebSocket … failed: Page entered Back-Forward Cache` is a dev-only HMR message from navigating away, not an app failure.

## 4. What this does *not* prove

- **No spoken-turn latency measurement.** The room requires an interview start, which is out of scope; `window.__progeniAudioTimeline` therefore stayed unexercised.
- **No backend verification.** Local Flask was down, so `/speak/stream` cache hits and dual idempotency keys were not exercised in the browser. They remain covered by `backend/tests/test_turn_latency.py` only.
- **No authenticated flows** (candidate/recruiter/super-admin) and no payments/OTP/submissions/saves.
- **No production re-verification.** The latency code is still uncommitted and undeployed; production remains as recorded in `LIVE_E2E_SWEEP_CHROME_2026-11-29.md`.

## 5. Cleanup

Browser tab opened for this check was closed and console capture stopped. Dev server process was stopped. No files were staged, committed, pushed or deployed by this check.
