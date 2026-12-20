"""STT word-error-rate by accent / noise category.

Providers
---------
* Groq (configured batch provider) - always attempted when ``GROQ_API_KEY`` exists.
* Deepgram streaming - only when ``DEEPGRAM_API_KEY`` exists; skipped otherwise
  (the report says why).

Ground truth is the Speech Accent Archive elicitation paragraph, which every
speaker reads verbatim, so WER is comparable across accents. Interruption
fixtures are excluded (two speakers, no single reference).
"""
from __future__ import annotations

import argparse
import json
import time

from eval.common import (
    FRAME_BYTES,
    backend_syspath,
    load_env,
    read_wav,
    word_error_rate,
)
from eval import fixtures


def _groq_wer(manifest: dict) -> tuple[list[dict], str]:
    backend_syspath()
    from core.stt_service import transcribe_file

    rows = []
    entries = list(fixtures.speech_bearing(manifest))
    for index, entry in enumerate(entries):
        path = fixtures.fixture_path(entry["id"])
        text, provider = "", ""
        attempts = 0
        while attempts < 3:
            attempts += 1
            started = time.perf_counter()
            text, provider = transcribe_file(str(path), language="en")
            elapsed = round((time.perf_counter() - started) * 1000)
            if provider:
                break
            # The configured Groq key is on a 20 RPM tier: back off and retry
            # instead of silently turning a rate limit into WER 1.0.
            time.sleep(20)
        wer = word_error_rate(entry["ground_truth"], text) if provider else None
        rows.append({
            "fixture": entry["id"],
            "category": entry["category"],
            "provider": provider or "FAILED",
            "wer": wer,
            "attempts": attempts,
            "latency_ms": elapsed,
            "reference_words": len(entry["ground_truth"].split()),
            "hypothesis": (text or "")[:300],
        })
        # stay under 20 requests/minute on the free tier
        if index < len(entries) - 1:
            time.sleep(3.2)
    return rows, ""


async def _deepgram_wer_async(manifest: dict) -> tuple[list[dict], str]:
    import os

    key = (os.environ.get("DEEPGRAM_API_KEY") or "").strip()
    if not key:
        return [], "DEEPGRAM_API_KEY is not set in this environment"
    from agent_runtime.stt import DeepgramSTT

    rows = []
    for entry in fixtures.speech_bearing(manifest):
        pcm, _ = read_wav(fixtures.fixture_path(entry["id"]))
        stream = DeepgramSTT(key, language="en-US")
        started = time.perf_counter()
        await stream.start()
        for offset in range(0, len(pcm) - FRAME_BYTES + 1, FRAME_BYTES):
            await stream.send(pcm[offset:offset + FRAME_BYTES])
        text = await stream.finish()
        await stream.cancel()
        elapsed = round((time.perf_counter() - started) * 1000)
        rows.append({
            "fixture": entry["id"],
            "category": entry["category"],
            "provider": "deepgram",
            "wer": word_error_rate(entry["ground_truth"], text),
            "latency_ms": elapsed,
            "hypothesis": (text or "")[:300],
        })
    return rows, ""


def _category_summary(rows: list[dict]) -> dict:
    buckets: dict[str, list[float]] = {}
    for row in rows:
        if row["wer"] is None:
            continue
        buckets.setdefault(row["category"], []).append(float(row["wer"]))
    return {
        name: {"n": len(values), "wer_mean": round(sum(values) / len(values), 4)}
        for name, values in sorted(buckets.items())
    }


def run(*, include_deepgram: bool = True) -> dict:
    load_env()
    manifest = fixtures.ensure()
    groq_rows, groq_error = _groq_wer(manifest)
    deepgram_rows: list[dict] = []
    deepgram_error = "not attempted"
    if include_deepgram:
        import asyncio

        deepgram_rows, deepgram_error = asyncio.run(_deepgram_wer_async(manifest))

    table = [["fixture", "category", "provider", "WER", "latency ms", "hypothesis (truncated)"]]
    for row in groq_rows + deepgram_rows:
        table.append([
            row["fixture"], row["category"], row["provider"],
            row["wer"], row["latency_ms"], row["hypothesis"][:80].replace("|", "/"),
        ])
    return {
        "groq": {"rows": groq_rows, "by_category": _category_summary(groq_rows), "error": groq_error},
        "deepgram": {"rows": deepgram_rows, "by_category": _category_summary(deepgram_rows), "error": deepgram_error},
        "table": table,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    payload = run()
    if args.json:
        print(json.dumps(payload, indent=2, default=str))
    else:
        print(json.dumps({
            "groq_by_category": payload["groq"]["by_category"],
            "deepgram_by_category": payload["deepgram"]["by_category"],
            "deepgram_note": payload["deepgram"]["error"],
        }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
