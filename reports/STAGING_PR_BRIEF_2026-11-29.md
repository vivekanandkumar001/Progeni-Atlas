# Progeni Atlas — Staging PR Brief (29 Nov 2026)

**Base:** `0f5d864` (`chore(web): update lucide-react declarations, pricing page, and api types`)
**Head:** `672d1a7` (`feat(recording): add question jump bookmarks to recruiter playback`)
**Size:** 10 local commits, 63 files, +5,597 / −3,034 lines.
**Audience:** reviewer + DevOps/staging owner.
**Status:** ✅ local commits created · ⛔ **no push, no PR, no deploy, no production re-verification.**

Related source-of-truth docs: `MASTER_GAP_LIST_VS_INDUSTRY_2026-11-29.md` (82 issues), `REMEDIATION_PLAN_2026-11-29.md`, `IMPLEMENTATION_LOG_2026-11-29.md`.

---

## 1. One-paragraph summary

This tranche restores the deleted backend test suite and fixes CI, unifies the evaluation contract so one interview produces the same role/date/score/recommendation on every surface (and fails closed when there are no answers), hardens auth and candidate commerce flows, replaces misleading public copy, splits the recruiter dossier monolith into components/hooks, and adds chunked interview-video recording with recruiter playback bookmarks. A follow-up **uncommitted latency tranche** (see §8) removes one redundant TTS round-trip per spoken turn, shares the TTS cache across buffered/streaming routes, accepts both idempotency key names, and aborts timed-out STT uploads — transcript authority and provider fallbacks are unchanged. All work is verified locally by 163 backend tests, 72 frontend tests, typecheck, lint and a production build — but it is **not deployed**, and anything behind login is **not production-verified**.

---

## 2. Commit map — review in this order

| # | Commit | Scope | Why / what to review | Master IDs |
|---|---|---|---|---|
| 1 | `24fea9c` | `chore(ci)` | Restored 16 deleted `backend/tests/*` files; CI: `pip install -U pip`, removed duplicate `cd backend`, `pytest --strict-markers`, errors-only pylint, concurrency cancel, **new frontend job** (`npm ci` → test → lint → tsc → build). Added `backend/scripts/.gitignore` so local debug scripts stay out of history. | P1–P4 |
| 2 | `3f5498e` | `fix(evaluation)` | **Highest risk.** One canonical job context + score + recommendation across `/session`, list, `/scorecard`, `/report`; zero-answer and timeout gating; candidate DTO no longer leaks `sessionId`, proctoring data or internal dossier ref. New services `code_execution_service.py`, `recording_service.py`; new tests `test_evaluation_contract.py`, `test_recording_service.py`. | C1–C4, C7 |
| 3 | `974dff9` | `feat(auth)` | Registration/login hardening, `OAuthButtons`, `register.ts` validation. Review auth redirects and error copy carefully. | H1–H4, M23 |
| 4 | `302678d` | `fix(candidate-ux)` | Pricing Buy → wallet `?pack=`; no paid-pack preselect; one `Add Credits` CTA; Add Skill shows `role="alert"` errors; wallet empty state; onboarding copy; 6 source-guard tests. | H12, H14, M5, M18, M30 |
| 5 | `17c8ecd` | `feat(interview-ui)` | Room/preflight/practice states, camera-mic preview, skeletons, HeroStrip. | H6, H7, M6, M20 |
| 6 | `fe62b3e` | `fix(public-site)` | Honest pricing/career copy, accessible nav, 404 single CTA, contact/footer/FAQ/SEO/llms/robots. These are the fixes that were **live-broken on 29 Nov** — deploy first for visible impact. | M8, M12, M19, L10 |
| 7 | `3482d98` | `feat(recruiter)` | Dossier page split into `components/` + `hooks/useDossiersData`; dashboard data normalization; integrations/live/recording/profile/rubrics pages. Large diff — review for behavior drift, not just formatting. | H9, M14–M17 |
| 8 | `c9e2812` | `feat(super-admin)` | Settings shell + platform controls hardening. Needs real credentials for U5 sign-off. | H11, M31–M33 |
| 9 | `3e5185d` | `feat(interview-ui)` | `useInterviewSessionRecorder`: MediaRecorder chunks → `/recording/upload`, finalize with question bookmarks, playback URL. | Recording gap |
| 10 | `672d1a7` | `feat(recording)` | Recruiter playback “Question Timeline Jump” + `InterviewRecordingResponse.questionBookmarks` type. | Recording gap |

---

## 3. Local verification matrix

| Check | Command | Result |
|---|---|---|
| Backend unit + contract + recording + latency | `python -m pytest backend/tests -q` | **163 passed** in 5.80 s |
| Frontend unit/source guards | `npm test` (in `frontend/web`) | **72 pass, 0 fail** |
| TypeScript | `npx tsc --noEmit --incremental false` | clean |
| Lint | `npm run lint` | **0 errors**, 387 pre-existing warnings |
| Production build | `npm run build` | compiled, **62/62** static pages |
| CI YAML parse | `yaml.safe_load` | jobs: `backend`, `frontend` |
| Whitespace | `git diff --check` | no whitespace errors (CRLF notices only) |
| Working tree | `git status --short` | clean except intentionally untracked `reports/` |

The backend contract tests use a mocked MongoDB + Flask test request context, so no external service, credential or state-changing API was touched.

---

## 4. Review focus (what could still be wrong)

1. **Evaluation parity (#2):** confirm `derive_job_context`, `resolve_recommendation` and the candidate DTO are used by *every* route, not just the ones under test. A legacy stored `REJECT` with score 90 must resolve to `STRONG_HIRE` unless a real human override exists.
2. **Payments (#4):** checkout is a **link**, not a transaction. Confirm no paid pack is preselected after `?pack=` handling changes and that the single recharge CTA is unambiguous.
3. **Auth (#3):** OAuth entry points must not create accounts without consent; verify redirect allow-list and error copy on staging.
4. **Recording (#9–#10):** MediaRecorder MIME fallbacks, chunk failure retry, authorization on upload/finalize/playback endpoints, and `questionBookmarks` shape must match the backend recorder service. Not exercised with a real camera/mic here.
5. **Recruiter/super-admin (#7–#8):** need real tenant-scoped credentials; check role gates, 401 redirects, and that no candidate/cross-tenant data leaks.
6. **Large diffs (#5–#8):** check for accidental behavior changes beyond the stated scope before approving.

---

## 5. Staging deployment checklist

**Pre-deploy**
- [ ] Merge/rebase the 10 commits onto the intended release branch; re-run §3 on that exact SHA.
- [ ] Confirm CI is green on both jobs (`backend`, `frontend`) in GitHub Actions.
- [ ] Provision staging candidate + recruiter + super-admin test accounts (U5 blocker).
- [ ] Keep `reports/` out of the release artifact; it is local-only audit material.

**Deploy**
- [ ] Deploy to **staging first**; tag the release SHA; record rollback SHA = `0f5d864`.
- [ ] Run backend migrations only if the release notes require them (none identified in this tranche).

**Post-deploy read-only smoke (no login needed)**
- [ ] `/pricing` — plain copy, paid Buy CTAs land on `/candidate/wallet?pack=...`.
- [ ] `/career` — no “Join Our Global Team” while zero roles are listed; honest empty state.
- [ ] `/404` — one primary CTA.
- [ ] `/signup` → `/register`, FAQ anchor, contact details, consent banner, `robots.txt`, no GA request.

**Authenticated smoke (credentials required)**
- [ ] Candidate: dashboard → interview report → scorecard → list: identical role/date/duration/score/recommendation; zero-answer session shows `pending`, not a fabricated score.
- [ ] Candidate: wallet shows no preselected paid pack, one `Add Credits`, `Credit Statement`, no `Paytm Passbook`.
- [ ] Profile: empty Add Skill shows “Enter a skill first.”; duplicate skill is rejected with a message.
- [ ] Interview: lobby preflight, room recording starts/stops, recruiter playback jumps to question bookmarks.
- [ ] Interview (latency tranche §8): two real voice turns; ack caption appears, **no spoken acknowledgement** before the next question; inspect `window.__progeniAudioTimeline` for `ANSWER_SUBMITTED → QUESTION_RECEIVED → speech start`. Retry a submit and confirm no duplicate turn/second LLM charge. Hinglish voice still uses the Hinglish audio.
- [ ] Recruiter + super-admin: role gates, tenant isolation, no console errors or failed `/api/*` calls.

**Explicitly do not test on staging without approval:** real payments/refunds, real OTP submission that logs out the only session, aptitude submission, resume/profile saves, destructive admin actions.

**Rollback:** redeploy `0f5d864`; revert the release commit; re-run the read-only smoke. No database schema changes were introduced, so no data rollback is expected.

---

## 6. Blockers / open items after this tranche

| Item | Status |
|---|---|
| Production deploy + post-deploy sweep | ⛔ Not done — these fixes are local only; 29 Nov public fixes remain the only deployed set |
| Authenticated verification (candidate/recruiter/super-admin) | ⛔ Blocked on credentials |
| Payments, recharge/refund, real interview/aptitude submission, profile save | ⚪ Untested by design |
| Playwright `.spec.ts` + axe checks | ⛔ Not created; only CI job framework + unit/contract/source guards exist |
| Remaining master-list items | ~60 items still open (see master list); this tranche did not touch all of them |
| Commit hygiene | ⚠️ 10 logical local commits exist, but an external action later staged 24 files (including `reports/`). This session did **not** create that index state; review `git diff --cached` before committing so audit artifacts are not swept in. |
| Latency tranche | ⚠️ `LOCAL-FIXED / DEPLOY-UNVERIFIED` — uncommitted, see §8 |
| Push / PR / code review / deploy | ⛔ Not done — awaiting user/owner action |

---

## 7. Notes for the reviewer

- `reports/` is intentionally **untracked**: it contains audit artifacts and should not enter product history without a credential-scrub pass. The four new documents in it (`MASTER_GAP_LIST_…`, `REMEDIATION_PLAN_…`, `IMPLEMENTATION_LOG_…`, this brief) are safe to attach to a PR as separate sanitized artifacts if the owner wants them.
- No secrets, `.env`, tokens or test-account credentials were added to any commit.
- This brief documents local evidence only; production state was not re-checked after these edits.

---

## 8. Uncommitted latency tranche (added after the 10 commits)

Full detail: `TURN_LATENCY_FIX_2026-11-29.md`. This code is **in the working tree only** — it is not part of head `672d1a7` and was not staged, committed, pushed or deployed.

| File | Change | Risk |
|---|---|---|
| `frontend/web/src/app/candidate/interview/[id]/room/page.tsx` | Skip acknowledgement TTS when a next question exists (caption kept); abort STT upload on the 3 s race timeout. | Low — state machine and transcript authority unchanged |
| `frontend/web/src/lib/hooks/useInterviewerSpeech.ts` | Voice-scoped RAM cache key; `logAudioEvent()` writes a bounded in-memory timeline + `performance.mark`. | Low — no network/storage/PII |
| `frontend/web/src/lib/api.ts` | `transcribeInterviewAudio()` accepts an `AbortSignal`. | Low — additive optional parameter |
| `backend/routes/interview_routes.py` | `/speak/stream` returns shared cache hits; `_tts_cache_key()` helper shared with `/speak`; `/answer` accepts `request_id` and `idempotencyKey`. | Low — cache-miss/fallback path untouched |
| `frontend/web/src/components/candidate-profile/BiometricPrivacyCard.tsx` | One apostrophe fix (`India’s`) to clear a lint error in an already-staged file. | Cosmetic |

**Review focus:** confirm the acknowledgement caption still renders, next-question TTS still fires `onSpeechStart`/`onSpeechEnd`, Hinglish audio is not served from an English cache entry, and a retried answer replay does not double-bill. **Staging gate:** run two real voice turns and read `window.__progeniAudioTimeline` before promoting. Not measured on a real device here — impact is structural, not a p50/p95 claim.
