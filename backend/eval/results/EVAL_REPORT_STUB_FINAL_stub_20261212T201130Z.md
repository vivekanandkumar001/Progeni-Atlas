# Interviewer evaluation report

- mode: **stub**
- started: 2026-12-12T20:11:28Z
- clock: one monotonic `time.perf_counter` per process

## Stage latency - 3/3 turns

> One monotonic clock; energy VAD because the product Silero wrapper is measured separately.

| turn | fixture | vad_endpoint_ms | stt_final_ms | llm_ttft_ms | tts_ttfb_ms | first_audio_ms | turn_total_ms | cost INR |
|---|---|---|---|---|---|---|---|---|
| 1 | stub_tone | 3300 | 5.42 | 231.61 | 280.96 | 281.01 | 359 | 0.0407 |
| 2 | stub_tone | 3300 | 7.92 | 26.18 | 75.95 | 75.98 | 150 | 0.0427 |
| 3 | stub_tone | 3300 | 4.45 | 14.27 | 64.23 | 64.26 | 131 | 0.0445 |

```json
{
  "mode": "stub",
  "realtime": false,
  "turns_requested": 3,
  "turns_completed": 3,
  "failures": [],
  "summary": {
    "vad_endpoint_ms": {
      "n": 3,
      "p50": 3300.0,
      "p95": 3300.0,
      "min": 3300.0,
      "max": 3300.0,
      "mean": 3300.0
    },
    "stt_final_ms": {
      "n": 3,
      "p50": 5.42,
      "p95": 7.92,
      "min": 4.45,
      "max": 7.92,
      "mean": 5.93
    },
    "llm_ttft_ms": {
      "n": 3,
      "p50": 26.18,
      "p95": 231.61,
      "min": 14.27,
      "max": 231.61,
      "mean": 90.69
    },
    "tts_ttfb_ms": {
      "n": 3,
      "p50": 75.95,
      "p95": 280.96,
      "min": 64.23,
      "max": 280.96,
      "mean": 140.38
    },
    "first_audio_ms": {
      "n": 3,
      "p50": 75.98,
      "p95": 281.01,
      "min": 64.26,
      "max": 281.01,
      "mean": 140.42
    },
    "turn_total_ms": {
      "n": 3,
      "p50": 150.0,
      "p95": 359.0,
      "min": 131.0,
      "max": 359.0,
      "mean": 213.33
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

