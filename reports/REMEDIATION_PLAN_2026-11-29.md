# Progeni Atlas — Remediation & Industry-Parity Plan

**Date:** 29 Nov 2026
**Input:** `MASTER_GAP_LIST_VS_INDUSTRY_2026-11-29.md` (82 items: 10 Critical, 16 High, 33 Medium, 10 Low, 6 Untested, 7 Process)
**Goal:** Make evaluation data trustworthy, commerce correct, UX plain-language and accessible, and delivery process industry-grade.
**Scope note:** This is a plan only. No application code was changed while writing it.

---

## 0. Ground truth before planning (verified today)

| Observation | Impact on plan |
|---|---|
| **All 16 backend test files are deleted** from the working tree (`backend/tests/` does not exist; HEAD still has them). | Nothing can be called "fixed" until tests are restored. CI `pytest tests/` currently fails. |
| `.github/workflows/backend-ci.yml` has `python -m pip install upgrade pip` (missing `-U`) and no frontend job. | CI is red/broken; fix in Sprint 0. |
| No Playwright spec files exist although `@playwright/test` is installed. | E2E coverage must be created, not just run. |
| Large uncommitted change set across backend/frontend; 20+ untracked debug scripts. | Cannot deploy safely until changes are split into reviewable commits. |
| Public fixes are deployed; candidate-side fixes are deploy-unverified. | Sprint 0 must include an authenticated production re-test. |
| No recruiter/super-admin credentials available. | U5 must be scheduled with the product owner, not assumed done. |

---

## 1. Definition of Done — "industry level" in measurable terms

| Area | Target | Measurable check |
|---|---|---|
| Evaluation truth | One canonical contract for score, recommendation, answer, role, date, duration | 100% parity across `/session`, `/scorecard`, `/report`, `/interviews`, UI; automated contract tests |
| Question quality | 0 invalid items in active bank | Validator blocks duplicate/equivalent options, derivation ≠ key, answer-sanity; nightly scan = 0 |
| Scoring integrity | 0 unassessed turns scored | Timeouts/zero-answer = `null`/not assessed; no praise generated from them |
| Evidence integrity | 0 claims sourced from interviewer text | Strengths quote `history[].answer` only; unit test with greeting-only transcript |
| Demo hygiene | 0 demo sessions in real metrics | `is_demo` segregated; seeded profile links hidden; real profile required fields enforced |
| Commerce | 1 rate card, integer credits, working checkout | Buy CTA preselects pack → checkout → receipt; 0 rate contradictions; no cosmetic payment tabs |
| Candidate UX copy | 0 internal IDs/jargon in candidate payload/UI | Automated string scan for `SESSION ID`, `Checkpoint ID`, `REJECT`, `Dossier`, `cr`, USB IDs, debug notes |
| Accessibility | WCAG 2.2 AA on public + candidate pages | Lighthouse/axe: 0 serious/critical violations, 1 `<h1>`/page, 0 unlabeled controls, 0 duplicate ids |
| Privacy/security | Consent-gated analytics, no tokens on passive pages | Network capture: 0 GA before consent, 0 media-token POST on report pages, 0 tokens in console |
| Delivery | Green CI on every PR, deploy parity, rollback < 5 min | CI pass rate ≥ 95%; staging == deployed HEAD; release tag + rollback drill |
| Runtime quality | 0 app console errors, 0 failed API calls | Production browser sweep after each release |

---

## 2. Roadmap (12 weeks, parallel workstreams)

### Sprint 0 — Stabilize & unblock (Week 1, 3–5 days)

| # | Action | Owner | Exit criterion |
|---|---|---|---|
| 0.1 | Restore tests: `git checkout HEAD -- backend/tests` (review diffs against new code before re-adding). | Backend | `backend/tests/` exists; `python -m pytest backend/tests -q` runs |
| 0.2 | Fix CI typo (`pip install -U pip`), remove duplicated `cd backend`, pin pytest, add `pytest --strict-markers`. | DevOps | CI job green on a test branch |
| 0.3 | Add frontend CI job: `npm ci && npm test && npm run lint && npm run build && npx tsc --noEmit --incremental false`. | DevOps | PR checks show both jobs |
| 0.4 | Triage the uncommitted diff into logical commits: eval/report, wallet/billing, public pages, recruiter, infra. Delete or move untracked debug scripts out of the repo. | Tech lead | `git status` clean except intentional work; each commit reviewable |
| 0.5 | Deploy current tree to staging behind a release tag; run the 25 Nov candidate Chrome checklist against staging with a test account. | QA + DevOps | Signed checklist: which of C1–C10, H1–H16 are actually fixed |
| 0.6 | Freeze feature work; start a daily 15-min triage. | Tech lead | No new features until Sprint 1 exit |

**Sprint 0 exit:** green CI, clean tree, staging == reviewed commit, authenticated verification baseline recorded. Nothing is marked "fixed" without it.

---

### Sprint 1 — Trust the evaluation (Weeks 2–3) — Critical path

| Workstream | Tickets from master list | Deliverable |
|---|---|---|
| **E1 — One evaluation contract** | C1, C2, C3, C4, C7 | A single `EvaluationSummary`/`TurnReview` DTO used by `/session`, `/scorecard`, `/report`, `/interviews` and UI. Derive job context (role/company/date/duration) only from stored session/config. Delete hardcoded `datetime.now()`, `TechCorp Systems`, `45 minutes`. Add contract tests asserting field-by-field parity for 5 fixture sessions. |
| **E2 — Scoring policy** | C5, C9, C10, H5, M28 | Explicit policy doc + code: timeout/no-answer ⇒ `not_assessed`, 0/null, excluded from averages and `answered_turns`; strengths/evidence generated only from `history[].answer`; badge/filter copy reflects unassessed turns. Rebuild cached scorecards on read. |
| **E3 — Question bank integrity** | C8 | Validator at generation + write time (duplicate/equivalent options, derivation vs key, answer sanity, category sanity). Quarantine migration for invalid legacy items with audit log. Nightly job reports count. Historical scorecards remain immutable but flagged on read. |
| **E4 — Recommendation explainability** | C1 | Documented thresholds (`STRONG_HIRE/HIRE/NEEDS_IMPROVEMENT/REJECT`) and a candidate-readable reason string. Score and decision can never contradict silently. |
| **E5 — Demo/real segregation** | C6, H7, H15 | Demo sessions excluded from all real metrics and labelled `Demo #n`; seeded bio/social links hidden; Phone/College required before "Verified" badge. |

**Exit criteria:** 0 contract mismatches in automated sweep; 0 invalid active questions; 0 scored timeouts; 0 interviewer-sourced strengths; demo data absent from real aggregates.

---

### Sprint 2 — Commerce + candidate UX (Weeks 4–5)

| Workstream | Tickets | Deliverable |
|---|---|---|
| **B1 — Checkout correctness** | H12, H13, H14, H10, H11, M4, M31, M32 | Pricing CTA deep-links to wallet with chosen pack preselected (`?pack=…`); one top-up CTA; no paid default; single rate card shared by wallet/practice/ledger; integer credits with rounding note; Card/NetBanking real via Razorpay order/verify; remove ₹0 button; receipts. |
| **U1 — Interaction feedback** | H8, M5, M6, M8, M17, M18, M30, M25 | Share clipboard confirmation; Add Skill validation message; Suggest JD tooltip (already local — verify); single 404 CTA; notification "mark all as read" + absolute dates; one wallet empty message; honest onboarding copy; checklist link to report. |
| **U2 — Plain language + loading** | H5, L9, L10, M19 | Apply 22-Nov §5 rewrite table: human-readable report reference, no session/checkpoint IDs, no USB IDs/RTT, `Needs improvement` instead of `REJECT`, `Score breakdown` instead of `Rubric Scorecard`, `credits` instead of `cr`, remove `TRANSPARENT PRICING // …`. Replace confident zero/empty states with skeletons/`—`. |
| **U3 — Accessibility** | L1, L2, L3, M14, M15 | One `<h1>` per page, ordered headings, `<label for>`/aria on contact form and file input, unique DOM ids. Most are locally fixed — verify in browser, then add lint rule/axe check. |

**Exit criteria:** checkout journey passes with a ₹1 test pack; 0 rate/quota contradictions; 0 jargon strings in candidate HTML/API; axe serious/critical = 0.

---

### Sprint 3 — Privacy, security, role gates (Week 6)

| Workstream | Tickets | Deliverable |
|---|---|---|
| **S1 — Passive pages** | H6, H9, P6, P7 | No media token/RTC on completed report or lobby; token never logged; candidate DTOs minimized (`is_internal_caller()` gate); consent-aware analytics verified in production (already public-fixed); tighten CSP; document localStorage/sessionStorage policy. |
| **S2 — Role audit** | U5, H9 | With recruiter + super-admin credentials, walk every `/recruiter/*` and `/super-admin/*` screen; check 401/redirect, payload leakage, destructive actions in a sandbox tenant. Produce a supplementary report; fix findings before release. |
| **S3 — Observability** | P1, P2 | Structured audit log for score changes, demo flags, billing grants; dashboards for error rate, p95 API latency, scoring failures; alerts on contract-test failure and invalid-question count > 0. |

---

### Sprint 4 — Industry parity features (Weeks 7–9)

| Workstream | Tickets | Deliverable |
|---|---|---|
| **I1 — Reference data** | M33 | Finish NAICS work: rename `INDUSTRY_ROLE_BLUEPRINTS` → `ROLE_FAMILY_BLUEPRINTS` with one-release alias; thread industry into candidate JD generation and behavioural prompts; add `industrySubcode` (nullable); DB indexes; "average score by industry" analytics. |
| **I2 — Assessment credibility** | C8, C1 | Real norm pool with versioned percentiles (replace "benchmarking"/`29.2th`), published rubric version per report, reviewer/human-appeal path, immutable report snapshot with content hash. |
| **I3 — Enterprise readiness** | U5, M33 | ATS integration surface (Greenhouse/Lever-style webhooks already scaffolded — harden, retry, log), bulk candidate import with structured fields, org-level role/permission matrix, data retention/export tooling. |
| **I4 — E2E suite** | U1–U4, P2 | Playwright specs for: register→OTP→dashboard, practice→report, wallet→checkout (sandbox gateway), recruiter invite→candidate interview→report, accessibility smoke. Wire into CI. |

---

### Sprint 5 — Continuous excellence (Weeks 10–12, then ongoing)

| Workstream | Deliverable |
|---|---|
| **Q1 — QA gate** | Every PR must pass: unit + contract + e2e + axe + copy scan + browser checklist for touched surfaces. No merge on red. |
| **Q2 — Release discipline** | Release tag, changelog, staging→production promotion, 10-minute rollback drill, post-deploy smoke sweep (public + authenticated). No uncommitted hotfixes. |
| **Q3 — Monthly audit** | Re-run the master list as a regression suite; publish a scorecard with the KPIs from §1. |
| **Q4 — Localization & content ops** | Single en-US voice; i18n scaffolding before adding a second locale; FAQ/legal content reviewed quarterly. |

---

## 3. Ticket-to-sprint map (all 82 items covered)

| Sprint | Masters IDs | Count |
|---|---|---|
| 0 | P1–P7 (process), U1–U6 (baseline re-test scheduled) | 13 |
| 1 | C1–C10, H5, H7, H15, M28 | 14 |
| 2 | H8, H10–H14, M4–M5, M8, M10–M12, M17–M19, M25, M30–M32, L1–L3, L9–L10 | 27 |
| 3 | H6, H9, U5, P6–P7 (implementation) | 5 |
| 4 | M3, M13, M20–M21, M24, M33, U1–U4 | 12 |
| 5 | Remaining copy/IA polish + regression of all above | 11 |
| **Total** | | **82** |

---

## 4. Test & verification strategy

### 4.1 Automated gates (commands to standardise)

```bash
# Backend
git checkout HEAD -- backend/tests            # Sprint 0 only
python -m pytest backend/tests -q             # unit + contract + integration

# Frontend
npm ci
npm test                                      # tsx --test, 63 tests expected
npm run lint                                  # 0 errors; warnings tracked
npm run build
npx tsc --noEmit --incremental false
npx playwright test                           # new in Sprint 4
```

### 4.2 New test files to add

| File | Covers |
|---|---|
| `backend/tests/test_evaluation_contract.py` | C1, C2, C3, C4, C7 — parity across 4 endpoints for fixtures |
| `backend/tests/test_scoring_policy.py` | C5, C9, C10, H5 — timeout/zero-answer/greeting cases |
| `backend/tests/test_question_validator.py` | C8 — duplicate options, key/derivation mismatch, sanity |
| `backend/tests/test_dto_minimization.py` | H6, H9 — candidate payload has no internal/proctoring fields |
| `backend/tests/test_billing_consistency.py` | H10, H11, H12, H14 — one rate, integer credits, pack preselect |
| `frontend/web/src/lib/__tests__/copy-scan.test.mjs` | H5, L10, M19 — banned jargon/ID strings absent |
| `frontend/web/e2e/*.spec.ts` | U1–U4 critical journeys + axe smoke |

### 4.3 Manual browser regression (after every release)

Use the same route list as the master list:
`/`, `/signup`→`/register`, `/register`, `/login`, `/forgot-password`, `/verify-otp`, `/pricing`, `/contact`, `/career`, `/services`, `/privacy`, `/terms`, `/refund`, `/ai-transparency`, `/candidate/dashboard`, `/candidate/profile`, `/candidate/skills`, `/candidate/practice`, `/candidate/aptitude`, `/candidate/interviews`, `/candidate/reports`, `/candidate/wallet`, one interview lobby/report, recruiter dashboard/dossiers/rubrics/profile, super-admin users/billing/settings.

Checks per page: 0 console errors, 0 failed API requests, 0 duplicate DOM ids, 0 unlabeled controls, 1 `<h1>`, no 390px overflow, no GA before consent, no media token on passive pages, counts agree across surfaces.

### 4.4 Data migration rules

- Never overwrite historical scorecards; validate on read and flag.
- Demo/real segregation is additive (`is_demo` label + exclusion), not destructive.
- Profile demo data: hide from display, keep raw fields for audit, require user re-entry for required fields.
- Billing backfill: dry-run report first; no automatic credit mutation without sign-off.

---

## 5. Ownership (roles, not names)

| Role | Owns |
|---|---|
| Backend — Evaluation | E1–E5, question validator, scoring policy |
| Backend — Platform/Billing | B1, S1, I1, audit logging, indexes |
| Frontend — Candidate | U1–U3, wallet/pricing/report UI |
| Frontend — Public/Marketing | M9–M13, M20–M24, copy consistency |
| QA | Test restore, e2e suite, browser regression, scorecard |
| DevOps | CI/CD, staging, release tags, rollback, secrets |
| Product/Content | Thresholds, rubric version, tone guide, contact/career data |
| Security/Compliance | S2 role audit, consent, CSP, retention/export |

---

## 6. KPI scorecard (publish monthly)

| KPI | Now | Target |
|---|---:|---:|
| Contract parity across evaluation endpoints | 0% (historically conflicting) | 100% |
| Invalid active questions | >0 | 0 |
| Scored timeout / zero-answer turns | >0 | 0 |
| Internal jargon strings in candidate UI | >0 | 0 |
| Serious/critical a11y violations | >0 | 0 |
| Failed API requests in browser sweep | 0 (good) | 0 |
| Console errors | 0 (good) | 0 |
| Checkout success (sandbox) | untested | ≥ 99% |
| CI pass rate | currently broken | ≥ 95% |
| Rollback time | undefined | < 5 min |
| Backend test coverage | 0 files present | 16 restored + new suites |

---

## 7. Top risks & mitigations

| Risk | Mitigation |
|---|---|
| Restored tests conflict with new code | Review each failure individually; fix code, don't delete tests. `git diff HEAD -- backend/tests` before restore. |
| Score recomputation changes historical reports | Freeze old reports as immutable snapshots; add `recomputed_at` + reason; never mutate silently. |
| Billing fix causes double charge | Sandbox gateway, idempotency keys, dry-run ledger, manual sign-off before enabling real payments. |
| Demo data migration touches real profiles | Hide-then-migrate; user consent/re-entry for required fields; keep raw values for audit. |
| No recruiter credentials blocks U5 | Escalate in Sprint 0; if unavailable, production release of recruiter screens is blocked. |
| Deployment drift repeats | CI must deploy the exact tested commit; post-deploy smoke test; release tag recorded in status page. |
| Large uncommitted diff hides regressions | Split into ≤5 reviewable commits; each with its own test evidence. |

---

## 8. First 48 hours — concrete checklist

1. `git checkout HEAD -- backend/tests` and run `python -m pytest backend/tests -q`.
2. Fix `backend-ci.yml` typo and add frontend CI job.
3. Move/delete untracked debug scripts; split uncommitted changes into logical commits.
4. Deploy reviewed commit to staging; obtain a test candidate account; re-run C1–C10 & H1–H16 checklist.
5. Fix the three items still broken in local code: pricing Buy CTA (`frontend/web/src/app/pricing/page.tsx:101`), wallet duplicate CTA + `selectedPack = 0` (`frontend/web/src/app/candidate/wallet/page.tsx:76,462,520`), Add Skill silent no-op (`frontend/web/src/components/candidate-profile/SkillsTagsCard.tsx:35`).
6. Write `test_evaluation_contract.py` with 5 fixture sessions before touching scoring code.
7. Request recruiter/super-admin test credentials from the product owner.

---

## 9. What "done" looks like

A release is industry-grade only when:
- all 82 items are either **fixed + verified**, or **explicitly accepted with an owner and date**;
- CI is green on main and the deployed build equals that commit;
- the browser regression sweep returns zero console errors, zero failed API calls, zero jargon/ID leaks, zero a11y serious violations;
- a recruiter can make a hiring decision from a report without any contradictory field in it.

*Sources: `MASTER_GAP_LIST_VS_INDUSTRY_2026-11-29.md`, earlier QA reports, live browser sweep on 29 Nov, and `git status`/CI inspection on 29 Nov.*
