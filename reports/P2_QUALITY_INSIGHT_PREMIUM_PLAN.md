# P2 Plan - 4 Weeks: Quality per Rupee + Recruiter Insight + Premium Voice

**Goal:** Same or better interview quality at lower LLM cost; recruiter analytics; enterprise-only premium realtime voice. No default cost increase.

**Team:** Dev A (voice/agent), Dev B (backend/analytics), Frontend, QA part-time.

## Exit criteria

- **Model routing:** LLM cost >= 30% down, decision agreement <= 1 point worse on the golden set, deterministic per-session assignment, kill switch.
- **Re-planning:** one bounded call every 2 turns, max 2/session, arc length unchanged, probe relevance no regression.
- **Recruiter analytics:** role-gated endpoint + page; probe quality, red flags, stage coverage, cohort compare, cost/interview; zero PII in aggregates (k-anonymity >= 5).
- **Premium S2S:** provider-agnostic adapter, enterprise-only flag, per-minute metering + hard cap, cascade fallback, never default.
- Practice rollout stays at the P1 level; every P2 feature defaults OFF.

## Week-by-week

| Week | Dev A | Dev B | Frontend | QA |
|---|---|---|---|---|
| 1 | `ModelRouter`: policy, deterministic bucketing, registry, `model_used` metric | Re-planning design: hook after turn commit, idempotency, caps; `app/interview/core/replan.py` skeleton | Analytics page shell + role gate | Baseline golden eval + cost capture |
| 2 | Routing A/B staging; extend `scripts/shadow_compare.py`; kill switch | Re-planning implementation: future questions only, max 2, eval | Analytics charts | A/B agreement + cost; re-plan eval |
| 3 | S2S adapter protocol + fake providers; metering/cap | Recruiter analytics aggregation endpoint + tests | Cohort compare + cost UI | PII/role-gate audit |
| 4 | Gemini Live / OpenAI Realtime adapter behind enterprise flag; fallback; benchmark | S2S billing meter + org cap; docs | Premium gating UI | Latency/cost benchmark, soak, go/no-go |

## Workstream 1: Eval-driven model routing

- `agent_runtime/model_router.py`: `ModelPolicy`, `bucket(session_id)`, `escalation_reason(signals)`, `RoutingLLM`.
- Env: `AGENT_MODEL_POLICY=static|ab`, `AGENT_ROUTING_AB_PERCENT=20`, `AGENT_MODEL_ROUTINE`, `AGENT_MODEL_ESCALATE`.
- Escalate on: forced (second pass), red flags, follow-up/probe, difficulty >= 4.
- Metrics: `model_used`, `routing_arm`, `escalated`.
- Extend `scripts/shadow_compare.py` to compare model pairs on the same stored turns.
- Kill switch: `AGENT_MODEL_POLICY=static`.

**Acceptance:** 20% staging for 1 week; LLM INR/session >= 30% down; agreement >= baseline - 1; p95 +<= 150 ms; rollback tested.

## Workstream 2: Session-level re-planning (bounded)

- `app/interview/core/replan.py`: `should_replan()`, `build_replan_prompt()`, `apply_replan()`.
- Hook after turn commit in `agent_routes.agent_commit_turn` and the legacy `/answer`; idempotency key `replan:{session}:{turn}`.
- Env: `AGENT_REPLAN_ENABLED`, `AGENT_REPLAN_EVERY_TURNS=2`, `AGENT_REPLAN_MAX=2`.
- Validation: same count/phases, future turns only, never duplicate asked questions.
- Failure is a no-op; never blocks the turn.

**Acceptance:** max 2 calls/session; asked questions immutable; idempotent; no arc length change; eval no regression; kill switch.

## Workstream 3: Recruiter analytics

- `GET /api/recruiter/analytics/interviews?range=30d&role=&cohort=`.
- Sources: `interview_sessions.history`, `scorecard`, `proctoring_events`, `interview_agent_events` (cost).
- Metrics: sessions, completion, avg score, probe rate, probe->score lift, red-flag clusters, stage coverage, fallback rate, cost/interview, p50/p95 voice latency.
- Aggregate only, k-anonymity >= 5, org-scoped; candidate gets 403.
- Frontend `frontend/web/src/app/recruiter/analytics/page.tsx` with range/role filters, charts, cohort compare, cost card, CSV export.

**Acceptance:** aggregation test with fake DB; role/org gate 403; no PII fields; empty state; < 500 ms on indexed fields.

## Workstream 4: Premium speech-to-speech (enterprise only)

- `agent_runtime/s2s.py`: `SpeechToSpeechAdapter` protocol, `gemini_live` / `openai_realtime` adapters, fake-provider tests.
- Gating: `AGENT_S2S_ENABLED=false`, org entitlement (`config.s2s_tier`), `AGENT_S2S_MAX_MINUTES`.
- Metering: per-minute usage, `cost_inr`, org wallet deduction.
- Fallback to the cascade loop on error/timeout/cap with no dead air.
- Benchmark voice-to-voice p50/p95 and cost/min against the cascade.
- Super-admin-controlled org toggle.

**Acceptance:** enterprise-only; hard cap enforced; fallback tested; meter +-5%; never default; benchmark documented.

## Budget impact

| Item | Variable | Fixed |
|---|---|---|
| Routing A/B | -INR 0.5 to -1.0/session (LLM) | INR 0 |
| Re-planning | +INR 0.1-0.2/session | INR 0 |
| Recruiter analytics | INR 0 | INR 0 (existing infra) |
| Premium S2S | Provider rate (verify; industry ~$0.05-0.15/min) | INR 0 |
| **Net P2** | **-INR 0.3 to -0.9/session** | **INR 0** |

S2S enterprise pricing is separate: cost + margin, minimum 10-minute pack.

## Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Routing lowers quality | Bad interviews | Golden gate, shadow compare, 20% cap, kill switch |
| Re-planning breaks the arc | Broken flow | Validate phases/count, future-only, max 2, no-op on failure |
| Analytics PII leak | Compliance | Aggregates only, k-anonymity, role-gate tests |
| S2S cost blowup | Loss | Enterprise flag, hard cap, metering, fallback, no default |
| Provider API churn | Outage | Adapter protocol, cascade fallback |
| Small A/B sample | Wrong decision | 2-week window, minimum 50 sessions, sequential test |

## Definition of Done

- [ ] Routing A/B with kill switch + cost/quality report
- [ ] Re-planning bounded, idempotent, eval-backed
- [ ] Recruiter analytics endpoint + page + PII tests
- [ ] S2S adapter + enterprise gate + cap + fallback + benchmark
- [ ] All features default OFF (routing only at 20% staging)
- [ ] Golden eval no regression
- [ ] Full backend suite green (except the known aptitude failure)
- [ ] P2 go/no-go report
