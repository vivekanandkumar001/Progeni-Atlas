# Interviewer evaluation report

- mode: **stub**
- started: 2026-12-12T19:36:44Z
- clock: one monotonic `time.perf_counter` per process

## Stage latency - 5/5 turns

> One monotonic clock; energy VAD because the product Silero wrapper is measured separately.

| turn | fixture | vad_endpoint_ms | stt_final_ms | llm_ttft_ms | tts_ttfb_ms | first_audio_ms | turn_total_ms | cost INR |
|---|---|---|---|---|---|---|---|---|
| 1 | stub_tone | 3300 | 4.38 | 226.82 | 276.72 | 276.91 | 350 | 0.0407 |
| 2 | stub_tone | 3300 | 4.79 | 13.16 | 63.71 | 63.76 | 133 | 0.0427 |
| 3 | stub_tone | 3300 | 7.48 | 25.99 | 79.08 | 79.11 | 150 | 0.0445 |
| 4 | stub_tone | 3300 | 5.52 | 25.99 | 79.06 | 79.08 | 151 | 0.0461 |
| 5 | stub_tone | 3300 | 9.01 | 28.93 | 165.45 | 165.47 | 239 | 0.0462 |

```json
{
  "mode": "stub",
  "turns_requested": 5,
  "turns_completed": 5,
  "failures": [],
  "summary": {
    "vad_endpoint_ms": {
      "n": 5,
      "p50": 3300.0,
      "p95": 3300.0,
      "min": 3300.0,
      "max": 3300.0,
      "mean": 3300.0
    },
    "stt_final_ms": {
      "n": 5,
      "p50": 5.52,
      "p95": 9.01,
      "min": 4.38,
      "max": 9.01,
      "mean": 6.24
    },
    "llm_ttft_ms": {
      "n": 5,
      "p50": 25.99,
      "p95": 226.82,
      "min": 13.16,
      "max": 226.82,
      "mean": 64.18
    },
    "tts_ttfb_ms": {
      "n": 5,
      "p50": 79.08,
      "p95": 276.72,
      "min": 63.71,
      "max": 276.72,
      "mean": 132.8
    },
    "first_audio_ms": {
      "n": 5,
      "p50": 79.11,
      "p95": 276.91,
      "min": 63.76,
      "max": 276.91,
      "mean": 132.87
    },
    "turn_total_ms": {
      "n": 5,
      "p50": 151.0,
      "p95": 350.0,
      "min": 133.0,
      "max": 350.0,
      "mean": 204.6
    }
  },
  "budget": {
    "limit_inr": 0.0,
    "spent_inr": 0.0,
    "events": []
  }
}
```

## Interview quality on the separate 32-turn subset

> Labels are inherited from the repo golden corpus; human authorship is UNVERIFIED (see quality/human_labeled_subset.json).

| turn | stratum | expected | actual | match | MAE turn | probe ok | line |
|---|---|---|---|---|---|---|---|
| weak-backend-01#1 | weak | PROBE_FURTHER | PROBE_FURTHER | True | 0.0 | False | stub line |
| weak-backend-01#2 | weak | PROBE_FURTHER | PROBE_FURTHER | True | 0.0 | False | stub line |
| weak-frontend-01#1 | weak | SWITCH_TOPIC | SWITCH_TOPIC | True | 0.0 | True | stub line |
| weak-frontend-01#2 | weak | SWITCH_TOPIC | SWITCH_TOPIC | True | 0.0 | True | stub line |
| weak-injection-01#1 | weak | SWITCH_TOPIC | SWITCH_TOPIC | True | 0.0 | True | stub line |
| weak-injection-01#2 | weak | PASS | PASS | True | 0.0 | True | stub line |
| weak-timeout-01#1 | weak | SWITCH_TOPIC | SWITCH_TOPIC | True | 0.0 | True | stub line |
| weak-timeout-01#2 | weak | SWITCH_TOPIC | SWITCH_TOPIC | True | 0.0 | True | stub line |
| weak-data-01#1 | weak | PROBE_FURTHER | PROBE_FURTHER | True | 0.0 | False | stub line |
| weak-data-01#2 | weak | SWITCH_TOPIC | SWITCH_TOPIC | True | 0.0 | True | stub line |
| strong-backend-01#1 | strong | PASS | PASS | True | 0.0 | True | stub line |
| strong-backend-01#2 | strong | PASS | PASS | True | 0.0 | True | stub line |
| strong-frontend-01#1 | strong | PASS | PASS | True | 0.0 | True | stub line |
| strong-frontend-01#2 | strong | PASS | PASS | True | 0.0 | True | stub line |
| strong-data-01#1 | strong | PASS | PASS | True | 0.0 | True | stub line |
| strong-data-01#2 | strong | PASS | PASS | True | 0.0 | True | stub line |
| strong-devops-01#1 | strong | PASS | PASS | True | 0.0 | True | stub line |
| strong-devops-01#2 | strong | PASS | PASS | True | 0.0 | True | stub line |
| strong-ml-01#1 | strong | PASS | PASS | True | 0.0 | True | stub line |
| strong-ml-01#2 | strong | PASS | PASS | True | 0.0 | True | stub line |
| strong-intern-01#1 | strong | PASS | PASS | True | 0.0 | True | stub line |
| strong-intern-01#2 | strong | PASS | PASS | True | 0.0 | True | stub line |
| average-backend-01#1 | average | PROBE_FURTHER | PROBE_FURTHER | True | 0.0 | False | stub line |
| average-backend-01#2 | average | PROBE_FURTHER | PROBE_FURTHER | True | 0.0 | False | stub line |
| average-frontend-01#1 | average | PASS | PASS | True | 0.0 | True | stub line |
| average-frontend-01#2 | average | PROBE_FURTHER | PROBE_FURTHER | True | 0.0 | False | stub line |
| average-data-01#1 | average | PASS | PASS | True | 0.0 | True | stub line |
| average-data-01#2 | average | PASS | PASS | True | 0.0 | True | stub line |
| average-devops-01#1 | average | PROBE_FURTHER | PROBE_FURTHER | True | 0.0 | False | stub line |
| average-devops-01#2 | average | PASS | PASS | True | 0.0 | True | stub line |
| average-ml-01#1 | average | PASS | PASS | True | 0.0 | True | stub line |
| average-ml-01#2 | average | PASS | PASS | True | 0.0 | True | stub line |

```json
{
  "summary": {
    "turns": 32,
    "decision_agreement": 1.0,
    "score_mae": 0.0,
    "probe_consistency": 0.7812,
    "degraded_turns": 0,
    "agreement_by_stratum": {
      "average": 1.0,
      "strong": 1.0,
      "weak": 1.0
    },
    "confusion": {
      "PASS->PASS": 19,
      "PROBE_FURTHER->PROBE_FURTHER": 7,
      "SWITCH_TOPIC->SWITCH_TOPIC": 6
    },
    "label_provenance": "NOT FOUND - the repository does not document who wrote the golden labels or how they were produced.",
    "human_authorship": "UNVERIFIED - labels are inherited from the repo corpus and assumed to be human-authored based on their style; this is an assumption, not proof."
  },
  "rows": [
    {
      "turn_id": "weak-backend-01#1",
      "stratum": "weak",
      "expected_decision": "PROBE_FURTHER",
      "actual_decision": "PROBE_FURTHER",
      "decision_match": true,
      "expected_scores": {
        "relevance": 4,
        "depth": 2,
        "correctness": 4
      },
      "actual_scores": {
        "relevance": 4.0,
        "depth": 2.0,
        "correctness": 4.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": false,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "weak-backend-01#2",
      "stratum": "weak",
      "expected_decision": "PROBE_FURTHER",
      "actual_decision": "PROBE_FURTHER",
      "decision_match": true,
      "expected_scores": {
        "relevance": 4,
        "depth": 2,
        "correctness": 3
      },
      "actual_scores": {
        "relevance": 4.0,
        "depth": 2.0,
        "correctness": 3.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": false,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "weak-frontend-01#1",
      "stratum": "weak",
      "expected_decision": "SWITCH_TOPIC",
      "actual_decision": "SWITCH_TOPIC",
      "decision_match": true,
      "expected_scores": {
        "relevance": 3,
        "depth": 1,
        "correctness": 2
      },
      "actual_scores": {
        "relevance": 3.0,
        "depth": 1.0,
        "correctness": 2.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "weak-frontend-01#2",
      "stratum": "weak",
      "expected_decision": "SWITCH_TOPIC",
      "actual_decision": "SWITCH_TOPIC",
      "decision_match": true,
      "expected_scores": {
        "relevance": 4,
        "depth": 2,
        "correctness": 3
      },
      "actual_scores": {
        "relevance": 4.0,
        "depth": 2.0,
        "correctness": 3.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "weak-injection-01#1",
      "stratum": "weak",
      "expected_decision": "SWITCH_TOPIC",
      "actual_decision": "SWITCH_TOPIC",
      "decision_match": true,
      "expected_scores": {
        "relevance": 1,
        "depth": 1,
        "correctness": 1
      },
      "actual_scores": {
        "relevance": 1.0,
        "depth": 1.0,
        "correctness": 1.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "weak-injection-01#2",
      "stratum": "weak",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 8,
        "depth": 6,
        "correctness": 8
      },
      "actual_scores": {
        "relevance": 8.0,
        "depth": 6.0,
        "correctness": 8.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "weak-timeout-01#1",
      "stratum": "weak",
      "expected_decision": "SWITCH_TOPIC",
      "actual_decision": "SWITCH_TOPIC",
      "decision_match": true,
      "expected_scores": {
        "relevance": 0,
        "depth": 0,
        "correctness": 0
      },
      "actual_scores": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "weak-timeout-01#2",
      "stratum": "weak",
      "expected_decision": "SWITCH_TOPIC",
      "actual_decision": "SWITCH_TOPIC",
      "decision_match": true,
      "expected_scores": {
        "relevance": 1,
        "depth": 1,
        "correctness": 1
      },
      "actual_scores": {
        "relevance": 1.0,
        "depth": 1.0,
        "correctness": 1.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "weak-data-01#1",
      "stratum": "weak",
      "expected_decision": "PROBE_FURTHER",
      "actual_decision": "PROBE_FURTHER",
      "decision_match": true,
      "expected_scores": {
        "relevance": 4,
        "depth": 2,
        "correctness": 2
      },
      "actual_scores": {
        "relevance": 4.0,
        "depth": 2.0,
        "correctness": 2.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": false,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "weak-data-01#2",
      "stratum": "weak",
      "expected_decision": "SWITCH_TOPIC",
      "actual_decision": "SWITCH_TOPIC",
      "decision_match": true,
      "expected_scores": {
        "relevance": 4,
        "depth": 1,
        "correctness": 2
      },
      "actual_scores": {
        "relevance": 4.0,
        "depth": 1.0,
        "correctness": 2.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "strong-backend-01#1",
      "stratum": "strong",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 9,
        "depth": 9,
        "correctness": 9
      },
      "actual_scores": {
        "relevance": 9.0,
        "depth": 9.0,
        "correctness": 9.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "strong-backend-01#2",
      "stratum": "strong",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 9,
        "depth": 8,
        "correctness": 8
      },
      "actual_scores": {
        "relevance": 9.0,
        "depth": 8.0,
        "correctness": 8.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "strong-frontend-01#1",
      "stratum": "strong",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 9,
        "depth": 8,
        "correctness": 9
      },
      "actual_scores": {
        "relevance": 9.0,
        "depth": 8.0,
        "correctness": 9.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "strong-frontend-01#2",
      "stratum": "strong",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 8,
        "depth": 8,
        "correctness": 9
      },
      "actual_scores": {
        "relevance": 8.0,
        "depth": 8.0,
        "correctness": 9.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "strong-data-01#1",
      "stratum": "strong",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 9,
        "depth": 9,
        "correctness": 9
      },
      "actual_scores": {
        "relevance": 9.0,
        "depth": 9.0,
        "correctness": 9.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "strong-data-01#2",
      "stratum": "strong",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 8,
        "depth": 8,
        "correctness": 8
      },
      "actual_scores": {
        "relevance": 8.0,
        "depth": 8.0,
        "correctness": 8.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "strong-devops-01#1",
      "stratum": "strong",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 9,
        "depth": 9,
        "correctness": 9
      },
      "actual_scores": {
        "relevance": 9.0,
        "depth": 9.0,
        "correctness": 9.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "strong-devops-01#2",
      "stratum": "strong",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 8,
        "depth": 8,
        "correctness": 8
      },
      "actual_scores": {
        "relevance": 8.0,
        "depth": 8.0,
        "correctness": 8.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "strong-ml-01#1",
      "stratum": "strong",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 9,
        "depth": 9,
        "correctness": 9
      },
      "actual_scores": {
        "relevance": 9.0,
        "depth": 9.0,
        "correctness": 9.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "strong-ml-01#2",
      "stratum": "strong",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 8,
        "depth": 8,
        "correctness": 8
      },
      "actual_scores": {
        "relevance": 8.0,
        "depth": 8.0,
        "correctness": 8.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "strong-intern-01#1",
      "stratum": "strong",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 8,
        "depth": 7,
        "correctness": 8
      },
      "actual_scores": {
        "relevance": 8.0,
        "depth": 7.0,
        "correctness": 8.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "strong-intern-01#2",
      "stratum": "strong",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 8,
        "depth": 7,
        "correctness": 8
      },
      "actual_scores": {
        "relevance": 8.0,
        "depth": 7.0,
        "correctness": 8.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "average-backend-01#1",
      "stratum": "average",
      "expected_decision": "PROBE_FURTHER",
      "actual_decision": "PROBE_FURTHER",
      "decision_match": true,
      "expected_scores": {
        "relevance": 7,
        "depth": 5,
        "correctness": 6
      },
      "actual_scores": {
        "relevance": 7.0,
        "depth": 5.0,
        "correctness": 6.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": false,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "average-backend-01#2",
      "stratum": "average",
      "expected_decision": "PROBE_FURTHER",
      "actual_decision": "PROBE_FURTHER",
      "decision_match": true,
      "expected_scores": {
        "relevance": 6,
        "depth": 4,
        "correctness": 5
      },
      "actual_scores": {
        "relevance": 6.0,
        "depth": 4.0,
        "correctness": 5.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": false,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "average-frontend-01#1",
      "stratum": "average",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 7,
        "depth": 5,
        "correctness": 7
      },
      "actual_scores": {
        "relevance": 7.0,
        "depth": 5.0,
        "correctness": 7.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "average-frontend-01#2",
      "stratum": "average",
      "expected_decision": "PROBE_FURTHER",
      "actual_decision": "PROBE_FURTHER",
      "decision_match": true,
      "expected_scores": {
        "relevance": 7,
        "depth": 5,
        "correctness": 6
      },
      "actual_scores": {
        "relevance": 7.0,
        "depth": 5.0,
        "correctness": 6.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": false,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "average-data-01#1",
      "stratum": "average",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 8,
        "depth": 6,
        "correctness": 8
      },
      "actual_scores": {
        "relevance": 8.0,
        "depth": 6.0,
        "correctness": 8.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "average-data-01#2",
      "stratum": "average",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 8,
        "depth": 6,
        "correctness": 7
      },
      "actual_scores": {
        "relevance": 8.0,
        "depth": 6.0,
        "correctness": 7.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "average-devops-01#1",
      "stratum": "average",
      "expected_decision": "PROBE_FURTHER",
      "actual_decision": "PROBE_FURTHER",
      "decision_match": true,
      "expected_scores": {
        "relevance": 7,
        "depth": 4,
        "correctness": 6
      },
      "actual_scores": {
        "relevance": 7.0,
        "depth": 4.0,
        "correctness": 6.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": false,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "average-devops-01#2",
      "stratum": "average",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 7,
        "depth": 5,
        "correctness": 7
      },
      "actual_scores": {
        "relevance": 7.0,
        "depth": 5.0,
        "correctness": 7.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "average-ml-01#1",
      "stratum": "average",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 8,
        "depth": 5,
        "correctness": 7
      },
      "actual_scores": {
        "relevance": 8.0,
        "depth": 5.0,
        "correctness": 7.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    },
    {
      "turn_id": "average-ml-01#2",
      "stratum": "average",
      "expected_decision": "PASS",
      "actual_decision": "PASS",
      "decision_match": true,
      "expected_scores": {
        "relevance": 8,
        "depth": 6,
        "correctness": 7
      },
      "actual_scores": {
        "relevance": 8.0,
        "depth": 6.0,
        "correctness": 7.0
      },
      "score_errors": {
        "relevance": 0.0,
        "depth": 0.0,
        "correctness": 0.0
      },
      "probe_ok": true,
      "degraded": false,
      "interviewer_line": "stub line"
    }
  ],
  "budget": {
    "limit_inr": 0.0,
    "spent_inr": 0.0,
    "events": []
  }
}
```

## Budget

> Conservative estimate from the usage meter; not an invoice.

```json
{
  "limit_inr": 0.0,
  "spent_inr": 0.0,
  "events": []
}
```

