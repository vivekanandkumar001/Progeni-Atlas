"""P2 recruiter analytics: aggregation, privacy and cohort suppression."""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.interview.analytics import MIN_COHORT, build_interview_analytics, percentile  # noqa: E402

NOW = datetime(2026, 12, 12, 10, 0, tzinfo=timezone.utc)


class FakeCursor:
    def __init__(self, docs):
        self.docs = list(docs)

    def limit(self, n):
        self.docs = self.docs[:n]
        return self

    def __iter__(self):
        return iter(self.docs)


class FakeCollection:
    def __init__(self, docs):
        self.docs = docs

    def find(self, query=None, projection=None):
        return FakeCursor(self.docs)


class FakeDB:
    def __init__(self, sessions, proctoring, events):
        self.colls = {
            "interview_sessions": FakeCollection(sessions),
            "proctoring_events": FakeCollection(proctoring),
            "interview_agent_events": FakeCollection(events),
        }

    def __getitem__(self, name):
        return self.colls[name]


def _session(i, *, created_at, score, probe, red_flag=False):
    return {
        "id": f"s{i}",
        "org_id": "org-1",
        "status": "completed",
        "created_at": created_at,
        "job_title": "Backend Engineer" if i < 5 else "Frontend Engineer",
        "candidate_email": "cand@example.com",
        "candidate_name": "Ravi",
        "scorecard": {"overall_score": score},
        "history": [{
            "stage": "Technical Core",
            "action_decision": "PROBE_FURTHER" if probe else "PASS",
            "is_follow_up": probe,
            "scores": {"relevance": 7, "depth": 6, "correctness": 8},
            "red_flags": ["vague"] if red_flag else [],
        }],
    }


def test_percentile_nearest_rank():
    assert percentile([], 50) is None
    assert percentile([1000, 1500, 2000], 50) == 1500
    assert percentile([1000, 1500, 2000], 95) == 2000


def test_analytics_aggregates_without_pii_and_suppresses_small_cohorts():
    sessions = []
    for i in range(6):
        sessions.append(_session(i, created_at=NOW.isoformat(), score=70 + i, probe=bool(i % 2), red_flag=i == 0))
    sessions.append(_session(99, created_at=(NOW - timedelta(days=90)).isoformat(), score=10, probe=False))
    proctoring = [
        {"session_id": "s0", "event_type": "tab_switch"},
        {"session_id": "s1", "event_type": "tab_switch"},
        {"session_id": "s2", "event_type": "paste_event"},
    ]
    events = [
        {"session_id": "s0", "type": "turn_metrics", "payload": {"cost_inr": 1.0, "voice_to_voice_ms": 1000}},
        {"session_id": "s1", "type": "turn_metrics", "payload": {"cost_inr": 2.0, "voice_to_voice_ms": 1500}},
        {"session_id": "s2", "type": "turn_metrics", "payload": {"cost_inr": 3.0, "voice_to_voice_ms": 2000}},
    ]
    report = build_interview_analytics(FakeDB(sessions, proctoring, events), org_id="org-1", days=30, now=NOW)

    assert report["sessions"] == 6                      # 90-day-old session excluded
    assert report["completed_sessions"] == 6
    assert report["avg_score"] == 72.5
    assert report["probe_rate"] == 0.5
    assert report["probe_score_lift"] == 0.0
    assert report["red_flag_clusters"] == [{"flag": "vague", "count": 1}]
    assert report["stage_coverage"] == {"Technical Core": 6}
    assert report["proctoring_events"] == {"tab_switch": 2, "paste_event": 1}
    assert report["voice_cost_inr"] == 6.0
    assert report["voice_latency_ms"] == {"p50": 1500, "p95": 2000, "samples": 3}
    assert report["cohorts"] == [{"cohort": "Backend Engineer", "sessions": 5, "avg_score": 72.0}]
    assert report["cohorts_suppressed"] == 1
    assert MIN_COHORT == 5

    serialized = json.dumps(report)
    assert "cand@example.com" not in serialized
    assert "Ravi" not in serialized
    assert "org-1" not in serialized
