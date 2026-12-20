"""Run the whole evaluation harness and write one Markdown + JSON report.

Modes
-----
stub  validates the harness wiring with deterministic fakes (no provider cost).
      NOT a quality measurement and never mixed with real numbers in the report.
real  exercises the real components: Silero ONNX, Groq STT, Deepgram (if key),
      Gemini, Edge TTS, the real voice loop and the real barge-in path.

Every real run is bounded by --budget-inr. Sections that cannot run (missing
key, missing fixture, timeout) are reported as NOT MEASURED with the reason.
"""
from __future__ import annotations

import argparse
import asyncio
import time

from eval.common import Budget, Report, load_env

ALL = ("vad", "stt", "latency", "bargein", "quality")


def _run_vad() -> dict:
    from eval import run_vad

    return run_vad.run()


def _run_stt() -> dict:
    from eval import run_stt_wer

    return run_stt_wer.run()


def _run_latency(turns: int, mode: str, budget: Budget) -> dict:
    from eval import run_latency

    return asyncio.run(run_latency.run(turns=turns, mode=mode, budget=budget))


def _run_bargein() -> dict:
    from eval import run_bargein

    return asyncio.run(run_bargein.run())


def _run_quality(mode: str, budget: Budget) -> dict:
    from eval import run_quality

    return run_quality.run(mode=mode, budget=budget)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mode", choices=("real", "stub"), default="real")
    parser.add_argument("--only", default=",".join(ALL), help="comma separated: vad,stt,latency,bargein,quality")
    parser.add_argument("--turns", type=int, default=30)
    parser.add_argument("--budget-inr", type=float, default=25.0)
    parser.add_argument("--report-name", default="EVAL_REPORT")
    args = parser.parse_args()

    load_env()
    wanted = {item.strip() for item in args.only.split(",") if item.strip()}
    budget = Budget(limit_inr=args.budget_inr)
    report = Report(mode=args.mode, started_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))

    if "vad" in wanted:
        try:
            payload = _run_vad()
            report.add(
                "VAD - real Silero ONNX (product wrapper vs official reference)",
                payload,
                note="Reference labels come from the same model used correctly (512+64 context), not human annotation.",
            )
        except Exception as exc:
            report.skipped("VAD - real Silero ONNX", f"{type(exc).__name__}: {exc}")

    if "stt" in wanted:
        if args.mode == "stub":
            report.skipped("STT WER", "stub mode does not call STT providers")
        else:
            try:
                payload = _run_stt()
                report.add(
                    "STT WER by category (Groq; Deepgram if DEEPGRAM_API_KEY)",
                    payload,
                    note=f"Deepgram: {payload.get('deepgram', {}).get('error') or 'measured'}",
                )
                for row in payload.get("groq", {}).get("rows", []):
                    budget.charge(0.03, f"stt {row['fixture']}")
            except Exception as exc:
                report.skipped("STT WER", f"{type(exc).__name__}: {exc}")

    if "latency" in wanted:
        try:
            payload = _run_latency(args.turns if args.mode == "real" else min(args.turns, 5), args.mode, budget)
            report.add(
                f"Stage latency - {payload['turns_completed']}/{payload['turns_requested']} turns",
                payload,
                note="One monotonic clock; energy VAD because the product Silero wrapper is measured separately.",
            )
        except Exception as exc:
            report.skipped("Stage latency", f"{type(exc).__name__}: {exc}")

    if "bargein" in wanted:
        if args.mode == "stub":
            report.skipped("Barge-in", "stub mode does not produce real audio")
        else:
            try:
                payload = _run_bargein()
                report.add("Barge-in with real audio + real TTS", payload)
                budget.charge(0.2, "barge-in LLM lines")
            except Exception as exc:
                report.skipped("Barge-in", f"{type(exc).__name__}: {exc}")

    if "quality" in wanted:
        try:
            payload = _run_quality(args.mode, budget)
            report.add(
                "Interview quality on the separate 32-turn subset",
                payload,
                note=(
                    "Labels are inherited from the repo golden corpus; human authorship is "
                    "UNVERIFIED (see quality/human_labeled_subset.json)."
                ),
            )
        except Exception as exc:
            report.skipped("Interview quality", f"{type(exc).__name__}: {exc}")

    report.add("Budget", budget.snapshot(), note="Conservative estimate from the usage meter; not an invoice.")
    json_path, md_path = report.write(stem=args.report_name)
    print(f"report: {md_path}")
    print(f"raw:    {json_path}")
    print(f"budget: INR {budget.spent_inr} / {budget.limit_inr}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
