"""Measure LLM-judge self-consistency on identical turns.

Runs ``policy.assess_turn`` N times per fixture and reports the per-dimension
spread. A large spread means the per-turn scores are noisy, so they should be
averaged over multiple judges (or re-anchored) before feeding hiring decisions.

Requires a configured LLM provider (same environment as the backend).
Usage (from backend/):
    .\\venv\\Scripts\\python.exe eval\\judge_consistency.py --runs 3
"""
from __future__ import annotations

import argparse
import os
import statistics
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.interview import policy as interviewer_policy  # noqa: E402


FIXTURES = [
    {
        "name": "strong-answer",
        "question": "Design a rate limiter for a multi-tenant API gateway.",
        "expected_concepts": ["token bucket", "per-tenant", "redis", "race condition"],
        "answer": (
            "I would put a token bucket per tenant in Redis with a Lua script so the refill and "
            "decrement are atomic, key it by tenant and route, and keep a local in-process cache to "
            "shave latency. The classic race is read-modify-write across two requests; the Lua script "
            "fixes that. If Redis is down I fall back to a per-instance limiter so the API degrades "
            "gracefully instead of failing closed."
        ),
    },
    {
        "name": "vague-answer",
        "question": "Design a rate limiter for a multi-tenant API gateway.",
        "expected_concepts": ["token bucket", "per-tenant", "redis", "race condition"],
        "answer": "I'd use Redis and some counters, maybe a bucket. It should scale well and handle many requests.",
    },
    {
        "name": "wrong-but-fluent",
        "question": "Why does a B-tree index make range queries fast?",
        "expected_concepts": ["ordered", "logarithmic height", "sequential leaf scan"],
        "answer": (
            "A B-tree is a binary tree where each node has two children, so lookups are O(log n). "
            "The index stores hashes of the column values, which makes equality checks constant time, "
            "and range queries are fast because hashing preserves order."
        ),
    },
]

UNSTABLE_SPREAD = 2.0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=3, help="samples per fixture (min 2)")
    args = parser.parse_args()
    runs = max(2, args.runs)

    unstable_dimensions = 0
    for fixture in FIXTURES:
        samples = []
        for _ in range(runs):
            assessment = interviewer_policy.assess_turn(
                question=fixture["question"],
                answer=fixture["answer"],
                expected_concepts=fixture.get("expected_concepts"),
                stage="technical_core",
            )
            samples.append({
                "relevance": float(assessment.relevance),
                "depth": float(assessment.depth),
                "correctness": float(assessment.correctness),
            })

        print(f"\n=== {fixture['name']} ({runs} runs) ===")
        for dimension in ("relevance", "depth", "correctness"):
            values = [sample[dimension] for sample in samples]
            spread = round(max(values) - min(values), 2)
            print(
                f"  {dimension:12s} mean={statistics.mean(values):5.2f}  "
                f"min={min(values):.1f}  max={max(values):.1f}  spread={spread}"
            )
            if spread >= UNSTABLE_SPREAD:
                unstable_dimensions += 1
                print(f"    ^ unstable (spread >= {UNSTABLE_SPREAD}) - treat this dimension as low-confidence")

    print(f"\nFlagged dimensions: {unstable_dimensions}")
    return 0 if unstable_dimensions == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
