"""Per-turn latency report from persisted interview telemetry.

``TurnMetrics`` summaries are written to ``interview_sessions.history[].telemetry``
by the agent commit path (vad_end, stt_final, llm_ttft, tts_ttfb, e2e,
voice_to_voice, turn_total...). This script aggregates them so latency work is
judged on real data, not assumptions.

Usage (from backend/):
    .\\venv\\Scripts\\python.exe eval\\turn_latency_report.py
    .\\venv\\Scripts\\python.exe eval\\turn_latency_report.py --json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from eval.common import summarize  # noqa: E402

STAGES = (
    "vad_end_ms",
    "stt_final_ms",
    "llm_ttft_ms",
    "tts_ttfb_ms",
    "e2e_ms",
    "voice_to_voice_ms",
    "turn_total_ms",
    "playback_start_ms",
    "playback_end_ms",
)


def collect(limit_sessions: int = 5000) -> dict:
    from dotenv import load_dotenv

    load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))

    from core.db import get_mongo_db, init_mongo_db

    init_mongo_db()
    db = get_mongo_db()
    if db is None:
        raise SystemExit("MongoDB is not available (check backend/.env)")

    values: dict[str, list[float]] = defaultdict(list)
    sessions_seen = 0
    turns_with_telemetry = 0

    cursor = (
        db.interview_sessions
        .find({"history.telemetry": {"$exists": True}}, {"_id": 0, "history.telemetry": 1})
        .limit(limit_sessions)
    )
    for doc in cursor:
        sessions_seen += 1
        for item in doc.get("history") or []:
            telemetry = item.get("telemetry") if isinstance(item, dict) else None
            if not isinstance(telemetry, dict) or not telemetry:
                continue
            turns_with_telemetry += 1
            for stage in STAGES:
                value = telemetry.get(stage)
                if isinstance(value, (int, float)):
                    values[stage].append(float(value))

    return {
        "sessions_scanned": sessions_seen,
        "turns_with_telemetry": turns_with_telemetry,
        "stages": {stage: summarize(values[stage]) for stage in STAGES if values[stage]},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args()

    payload = collect()
    if args.json:
        print(json.dumps(payload, indent=2))
        return 0

    print(f"Sessions scanned: {payload['sessions_scanned']}")
    print(f"Turns with telemetry: {payload['turns_with_telemetry']}")
    if not payload["stages"]:
        print(
            "\nNo per-turn telemetry stored yet.\n"
            "history[].telemetry is written by agent turn commits; run interviews on a\n"
            "deployment with the telemetry fix and re-run this report."
        )
        return 0

    print(f"\n{'stage':20s} {'n':>5s} {'p50':>9s} {'p95':>9s} {'mean':>9s} {'max':>9s}")
    for stage, stats in payload["stages"].items():
        print(
            f"{stage:20s} {stats['n']:5d} {stats['p50']:9.0f} {stats['p95']:9.0f} "
            f"{stats['mean']:9.0f} {stats['max']:9.0f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
