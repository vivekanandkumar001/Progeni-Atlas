# Model routing A/B rollout (eval-gated)

`agent_runtime/model_router.py` routes each LLM call:

- **Arm A (control)**: always the routine model.
- **Arm B (routed)**: routine model, escalated to the stronger model when the
  turn evidence says the cheap model is likely to struggle:
  `red_flags`, an active probe / follow-up, `difficulty_level >= 4`,
  a forced escalation (the verification second pass), and never after the
  session budget is exhausted.

Sessions are bucketed by `sha1("model:" + session_id) % 100`, so a session
stays in one arm for its whole life.

## Telemetry you can rely on

Per LLM call (new):

```
progeni_agent_routing_decision{arm,model,escalated,reason}   counter
```

`reason` is one of `none`, `routine`, `red_flags`, `probe`, `difficulty`,
`forced`, or `disabled`. Per turn (existing): `agent_model_used{model}`,
`agent_routing_arm{arm}`, `agent_cost_inr`, `agent_voice_to_voice_ms`,
`agent_turn_total_ms`. The turn summary event also carries
`routing_escalated` and `routing_reason`.

## Environment matrix

| Stage | `AGENT_MODEL_POLICY` | `AGENT_ROUTING_AB_PERCENT` | Notes |
|---|---|---|---|
| Baseline | `static` | `0` | Current behaviour, capture eval numbers |
| Canary | `ab` | `10` | Watch decision labels + cost |
| Ramp 1 | `ab` | `25` | Re-run eval gates |
| Ramp 2 | `ab` | `50` | Re-run eval gates |
| Full | `ab` | `100` | Keep monitoring |

Also set `AGENT_MODEL_ROUTINE` and `AGENT_MODEL_ESCALATE` explicitly.
Rollback is one env flip: `AGENT_MODEL_POLICY=static` (applies to new sessions).

## Baseline (before any ramp)

From `backend/` with real provider keys:

```
python -m eval.run_all --mode real --only quality,latency --budget-inr 25 --report-name ROUTING_BASELINE
python scripts/eval_interviewer.py --provider gemini --json
```

Record: decision agreement, score MAE per dimension, probe consistency,
`voice_to_voice` p50/p95, cost per session. Stub mode proves wiring only:

```
python -m eval.run_all --mode stub
```

## Gate criteria (all must hold at every stage)

| Metric | Gate |
|---|---|
| Decision agreement (quality) | Arm B >= baseline - 0.03 |
| Score MAE (relevance/depth/correctness) | Arm B <= baseline + 0.3 each |
| Probe consistency | Not worse than baseline |
| Escalation on probe/red-flag turns | >= 80% of such calls |
| Escalation on routine turns | <= 20% |
| Cost per session | Arm B <= Arm A + 10% |
| `voice_to_voice_ms` p95 | Arm B <= Arm A + 150 ms |

If any gate fails: stop the ramp, inspect `agent_routing_decision` labels, and
roll back with `AGENT_MODEL_POLICY=static`.

## Analysing a stage

From `/metrics` (Prometheus text) or `METRICS.snapshot()`:

- Escalation rate per reason:
  `sum(progeni_agent_routing_decision{escalated="true"}) by (reason)`
  over `sum(progeni_agent_routing_decision)`
- Arm split: `progeni_agent_routing_arm`
- Cost and latency per arm as histogram quantiles
  (`progeni_agent_cost_inr_sum`, `progeni_agent_voice_to_voice_ms_bucket`).

## Known limits

- The bucket is per session, not per turn: short eval runs have few sessions,
  so A/B comparisons need enough sessions before trusting the numbers.
- The escalation signals come from the turn context (`red_flags`,
  `pending_probe`, `difficulty_level`); a session that never sets them only
  ever exercises the routine path.
- `budget_exhausted` always wins: no escalation after the cap, even in arm B.
