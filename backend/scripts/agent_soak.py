"""Run the agent load test in rounds for a soak window (default 72h).

Each round shells out to ``agent_load_test.py`` (so a hung round can be seen
and the process never accumulates state), appends one JSON line to the log,
and stops early when consecutive rounds fail.

Usage (from the repo root, with the agent running)::

    # real 72-hour soak
    backend/venv/Scripts/python.exe backend/scripts/agent_soak.py --hours 72 --sessions 50

    # local smoke (a few seconds)
    backend/venv/Scripts/python.exe backend/scripts/agent_soak.py --hours 0.002 --sessions 5 --frames 5 --interval 0
"""
from __future__ import annotations

import argparse
import ast
import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
LOAD_SCRIPT = REPO_ROOT / "backend" / "scripts" / "agent_load_test.py"


def aggregate(rounds: list[dict]) -> dict:
    """Summarize per-round load-test output without inventing missing values."""
    good = [r for r in rounds if not r.get("errors")]
    p95 = [r["rtt_ms_p95"] for r in good if isinstance(r.get("rtt_ms_p95"), (int, float))]
    p99 = [r["rtt_ms_p99"] for r in good if isinstance(r.get("rtt_ms_p99"), (int, float))]
    return {
        "rounds": len(rounds),
        "failed_rounds": len(rounds) - len(good),
        "sessions": sum(int(r.get("sessions") or 0) for r in good),
        "frames": sum(int(r.get("frames") or 0) for r in good),
        "rtt_ms_p95_avg": round(statistics.mean(p95), 2) if p95 else None,
        "rtt_ms_p99_max": round(max(p99), 2) if p99 else None,
        "rtt_ms_p95_max": round(max(p95), 2) if p95 else None,
    }


async def run(args: argparse.Namespace) -> int:
    deadline = time.monotonic() + max(0.0, args.hours) * 3600
    log = Path(args.log)
    log.parent.mkdir(parents=True, exist_ok=True)
    rounds: list[dict] = []
    consecutive_failures = 0
    round_index = 0

    while time.monotonic() < deadline:
        round_index += 1
        started = time.monotonic()
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            str(LOAD_SCRIPT),
            "--url", args.url,
            "--sessions", str(args.sessions),
            "--frames", str(args.frames),
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        output, _ = await process.communicate()
        raw = (output or b"").decode("utf-8", errors="replace").strip()
        try:
            result = ast.literal_eval(raw.splitlines()[-1])
            assert isinstance(result, dict)
        except Exception:
            result = {"errors": [f"unparseable output: {raw[:300]}"]}
        result["round"] = round_index
        result["elapsed_s"] = round(time.monotonic() - started, 2)
        rounds.append(result)
        with log.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(result) + "\n")
        print(json.dumps({k: result.get(k) for k in ("round", "sessions", "frames", "errors", "rtt_ms_p95")}))

        consecutive_failures = consecutive_failures + 1 if result.get("errors") else 0
        if consecutive_failures >= args.max_failures:
            print(f"stopping after {consecutive_failures} consecutive failed rounds")
            break
        if args.interval:
            await asyncio.sleep(args.interval)

    summary = aggregate(rounds)
    summary["hours"] = args.hours
    summary["url"] = args.url
    summary["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    Path(args.summary).write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    return 0 if summary["failed_rounds"] == 0 else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="ws://127.0.0.1:8012")
    parser.add_argument("--hours", type=float, default=72.0)
    parser.add_argument("--interval", type=float, default=60.0, help="seconds between rounds")
    parser.add_argument("--sessions", type=int, default=50)
    parser.add_argument("--frames", type=int, default=30)
    parser.add_argument("--max-failures", type=int, default=3)
    parser.add_argument("--log", default=str(REPO_ROOT / "reports" / "agent_soak.jsonl"))
    parser.add_argument("--summary", default=str(REPO_ROOT / "reports" / "agent_soak_summary.json"))
    return asyncio.run(run(parser.parse_args(argv)))


if __name__ == "__main__":
    sys.exit(main())
