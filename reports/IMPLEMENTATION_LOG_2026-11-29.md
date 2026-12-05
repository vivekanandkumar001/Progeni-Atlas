# Progeni Atlas — Implementation Log (29 Nov 2026)

**Scope:** Sprint 0 (stabilize/unblock) plus the still-open public/candidate UI items from the "first 48 hours" checklist.
**Related:** `MASTER_GAP_LIST_VS_INDUSTRY_2026-11-29.md`, `REMEDIATION_PLAN_2026-11-29.md`.
**Important:** This is local working-tree work. **Nothing was committed, pushed, deployed, or verified in production.** No payment, login, interview start, profile save, or destructive admin action was performed.

---

## 1. What was implemented

### 1.1 Test infrastructure restored (Sprint 0)

| Change | Why | Master IDs |
|---|---|---|
| Restored all 16 backend test files from `HEAD` (`git checkout HEAD -- backend/tests`) | `backend/tests/` had been deleted; CI could not run and no fix could be called verified | P2, P3 |
| Rewrote `.github/workflows/backend-ci.yml` | Fixed `python -m pip install upgrade pip` → `-U`; removed duplicated `cd backend`; added `pytest --strict-markers`; errors-only pylint; concurrency cancel; added a **frontend job** (`npm ci`, `npm test`, `npm run lint`, `tsc --noEmit`, `npm run build`) | P1, P4 |
| Added `backend/tests/test_evaluation_contract.py` (4 tests) | Locks one job context, score and recommendation across session summary, candidate list item and the real `/report` route via a mocked DB | C1–C4, C7, P2 |
| Added `backend/tests/test_recording_service.py` | Covers chunked video upload, finalization and ranged playback of interview recordings | Recording service |
| Added `frontend/web/src/lib/__tests__/ui-regressions.test.mjs` (6 tests) | Source-level regression guard for the UI fixes below | H12, H14, M5, M8, M12, M18, M19, M30 |

CI YAML parses cleanly with two jobs: `backend`, `frontend`.

### 1.2 Candidate commerce UX

| File | Change | Master IDs |
|---|---|---|
| `frontend/web/src/app/pricing/page.tsx` | Paid Buy CTAs now link to `/candidate/wallet?pack=<id>` instead of bare `/candidate/wallet`; wallet honours `?pack=`. | H12 |
| `frontend/web/src/app/pricing/page.tsx` | Replaced `Transparent Pricing // No Subscriptions, Pay Only As You Practice` with `Simple one-time packs. Pay only when you practise.` | M19 |
| `frontend/web/src/app/candidate/wallet/page.tsx` | `selectedPack` now starts as `null`; no popular/mid paid pack is preselected on load. | H14 |
| `frontend/web/src/app/candidate/wallet/page.tsx` | Removed the duplicate `+ Top Up` button; `Add Credits` is the single recharge CTA. | H14 |
| `frontend/web/src/app/candidate/wallet/page.tsx` | Replaced `Paytm Passbook` wording with `Credit Statement` / `Transaction history`. | L10 (partial) |
| `frontend/web/src/app/candidate/wallet/page.tsx` | Duplicate empty-state copy replaced with `Top up or complete a practice session to see activity here.` | M18 |

### 1.3 Candidate profile / navigation / public copy

| File | Change | Master IDs |
|---|---|---|
| `frontend/web/src/components/candidate-profile/SkillsTagsCard.tsx` | Empty `Add Skill` now shows `Enter a skill first.` in a `role="alert"`; duplicate skill shows `That skill is already in your list.`; input has `aria-label`/`aria-invalid`/`aria-describedby`. | M5 |
| `frontend/web/src/app/not-found.tsx` | Removed the near-identical second CTA (`Back to dashboard`); one primary `Go home` action plus a distinct text link to support. | M8 |
| `frontend/web/src/app/career/page.tsx` | Removed hiring claims while zero roles are listed: badge → `Careers at Progeni Atlas`, hero copy rewritten, zero-role CTA → `Learn about Progeni` (`/about`), count → `No open roles are listed right now.`, empty state → `No open roles listed`. | M12 |
| `frontend/web/src/app/candidate/onboarding/page.tsx` | `Your profile has been created successfully.` → `Your account is ready.`; first CTA → `Go to dashboard`. | M30 |
| `frontend/web/src/components/Navbar.tsx` | Removed stale screenshot/comment containing `Pay Us Now`. | L10 (partial) |

---

## 2. Verification performed

```text
python -m pytest backend/tests -q
  -> 160 passed in 8.41s   (was 155 before the new contract/recording tests)

cd frontend/web
npm test
  -> 69 tests, 69 pass, 0 fail   (was 63)
npx tsc --noEmit --incremental false
  -> clean
npm run lint
  -> 0 errors, 380 pre-existing warnings
npm run build
  -> compiled successfully, 62/62 static pages generated
git diff --check
  -> no whitespace errors (only CRLF/LF conversion notices)
```

The new backend report tests use a mocked MongoDB, a Flask test request context and a mocked authenticated candidate; no external service is contacted. They assert that a session with a stored legacy `REJECT` and score `90` produces `STRONG_HIRE` everywhere, that a zero-answer session produces `pending`/`null`, and that candidate report payloads omit `sessionId`, proctoring data and the internal dossier reference.

---

## 3. What is still not done

| Item | Status |
|---|---|
| Production deployment | **Not done.** The public fixes verified on 29 Nov are still the only deployed changes; these new changes are local only. |
| Authentication-required verification | **Not done.** No candidate/recruiter/super-admin credentials were available. C1–C10, H1–H16, M1–M2, M14–M17, L1–L9 remain `LOCAL-FIXED / DEPLOY-UNVERIFIED`. |
| Real checkout, payments, refunds | **Untested** by design (U1). |
| Real interview/aptitude submissions, profile saves | **Untested** by design (U2, U4). |
| Recruiter and super-admin role audit | **Not done** (U5). |
| Playwright E2E specs and axe checks | **Not created**; only the CI *job framework* and unit/contract/source-guard tests exist. |
| Remaining master-list items | M1–M4, M6–M7, M13–M17, M20–M29, M31–M33, L1–L8, L10 remainder, H2–H11, H13, H15–H16 are not newly changed in this tranche. |
| Working-tree hygiene | Still ~47 modified tracked files and 27+ untracked debug scripts. Splitting them into reviewable commits is still pending (P4, P5). |
| Commit / push / PR | **Not done** — no git write beyond restoring tracked test files and editing working-tree files. |

---

## 4. Suggested next step

1. Review the working-tree diff and split it into reviewable commits (evaluation, commerce, public pages, recruiter, infra).
2. Deploy a staging build from the reviewed commit and run the authenticated browser checklist.
3. Then write the Playwright specs (`register → OTP → dashboard`, `practice → report`, `wallet → sandbox checkout`, `recruiter invite → report`, axe smoke) and wire them into the frontend CI job.
4. Only after that promote to production and re-run the public smoke sweep.

*All claims above are limited to the local tree and the commands shown; production state was not re-checked after these edits.*
