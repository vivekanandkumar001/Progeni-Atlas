"""Aggregate realtime-agent turn metrics into p50/p95 and check the P0 SLO.

Turn metrics are persisted by the agent runtime in ``interview_agent_events``
as ``turn_metrics`` events (see ``agent_runtime/session.py``). This script
reads them (or an offline JSON export) and prints one row per stage.

Usage (from the repo root)::

    backend/venv/Scripts/python.exe backend/scripts/agent_latency_report.py --since 7d
    backend/venv/Scripts/python.exe backend/scripts/agent_latency_report.py --session <id>
    backend/venv/Scripts/python.exe backend/scripts/agent_latency_report.py --file metrics.json --json

Exit code is 1 when the voice-to-voice SLO fails, so CI/cron can gate on it.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "backend"))

from agent_runtime.metrics import summarize  # noqa: E402

EVENTS_COLLECTION = "interview_agent_events"
EVENT_TYPE = "turn_metrics"

# P0 gate: client-confirmed voice-to-voice latency.
SLO_P50_MS = 1200
SLO_P95_MS = 2500

DISPLAY_KEYS = (
    "voice_to_voice_ms",
    "e2e_ms",
    "cost_inr",
    "vad_end_ms",
    "stt_final_ms",
    "llm_ttft_ms",
    "tts_ttfb_ms",
    "question_tts_ttfb_ms",
    "question_first_audio_ms",
    "playback_start_ms",
    "turn_total_ms",
)


def parse_since(raw: str) -> float:
    """Accept ``7d`` / ``24h`` / ``30m`` or an ISO-8601 timestamp."""
    value = (raw or "").strip().lower()
    if not value:
        return 0.0
    unit = value[-1]
    if unit in ("d", "h", "m", "s") and value[:-1].replace(".", "", 1).isdigit():
        seconds = {"d": 86400, "h": 3600, "m": 60, "s": 1}[unit] * float(value[:-1])
        return time.time() - seconds
    try:
        return datetime.fromisoformat(raw).replace(tzinfo=datetime.now().astimezone().tzinfo).timestamp()
    except ValueError as exc:
        raise SystemExit(f"Invalid --since value: {raw!r} (use 7d, 24h or ISO-8601)") from exc


def load_from_mongo(*, since_ts: float, session_id: str | None, limit: int) -> list[dict]:
    from core.db import get_mongo_db

    db = get_mongo_db()
    if db is None:
        raise SystemExit("MongoDB is not configured; pass --file with exported metrics instead.")
    query: dict = {"type": EVENT_TYPE}
    if session_id:
        query["session_id"] = session_id
    if since_ts:
        query["ts"] = {"$gte": since_ts}
    cursor = db[EVENTS_COLLECTION].find(query).sort("ts", -1).limit(limit)
    return [doc.get("payload") or {} for doc in cursor]


def load_from_file(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and "samples" in data:
        return data["samples"]
    if isinstance(data, dict):
        return [data]
    if not isinstance(data, list):
        raise SystemExit("--file must contain a JSON list of metric objects")
    return [item for item in data if isinstance(item, dict)]


def render(summary: dict) -> str:
    lines = [f"samples: {summary.get('samples', 0)}", "", f"{'metric':<22}{'n':>6}{'p50':>10}{'p95':>10}"]
    for key in DISPLAY_KEYS:
        row = summary.get(key)
        if not isinstance(row, dict):
            continue
        p50 = row.get("p50")
        p95 = row.get("p95")
        if key == "cost_inr":
            fmt = lambda v: "-" if v is None else f"INR {v:.2f}"
        else:
            fmt = lambda v: "-" if v is None else f"{v:.0f}ms"
        lines.append(f"{key:<22}{row.get('count', 0):>6}{fmt(p50):>10}{fmt(p95):>10}")
    return "\n".join(lines)


def slo_status(summary: dict) -> tuple[bool, str]:
    row = summary.get("voice_to_voice_ms") or {}
    p50, p95 = row.get("p50"), row.get("p95")
    if p50 is None or p95 is None:
        return False, "voice_to_voice_ms: no samples yet (need playback acks)"
    ok = p50 <= SLO_P50_MS and p95 <= SLO_P95_MS
    return ok, f"voice_to_voice_ms: p50={p50:.0f}ms (<= {SLO_P50_MS}) p95={p95:.0f}ms (<= {SLO_P95_MS}) -> {'PASS' if ok else 'FAIL'}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--since", default="7d", help="7d, 24h or ISO-8601 (default: 7d)")
    parser.add_argument("--session", help="only this interview session id")
    parser.add_argument("--limit", type=int, default=5000)
    parser.add_argument("--file", type=Path, help="offline JSON export instead of MongoDB")
    parser.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)

    if args.file:
        samples = load_from_file(args.file)
    else:
        samples = load_from_mongo(
            since_ts=parse_since(args.since), session_id=args.session, limit=args.limit
        )

    summary = summarize(samples)
    ok, status = slo_status(summary)
    total_cost = round(sum(float(s.get("cost_inr") or 0) for s in samples), 2)
    if args.json:
        print(json.dumps({
            "summary": summary,
            "total_cost_inr": total_cost,
            "slo_ok": ok,
            "slo": status,
        }, indent=2))
    else:
        print(render(summary))
        print()
        print(status)
        # Plain "INR" instead of the rupee glyph: Windows consoles are cp1252.
        print(f"estimated cost: INR {total_cost:.2f} across {len(samples)} turns"
              + (f" (INR {total_cost / len(samples):.2f}/turn)" if samples else ""))
        if not summary.get("samples"):
            print("No turn metrics found. Is AGENT_VOICE_LOOP on and playback ack flowing?")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
