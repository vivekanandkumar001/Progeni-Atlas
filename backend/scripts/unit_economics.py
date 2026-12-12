"""All-in cost per 10-minute interview at a given volume.

The ₹3.5-5 target is a function of fixed monthly infra divided by sessions,
plus the measured variable cost per session. This script makes the trade-off
explicit instead of claiming a price that only holds at one volume.

Usage (from the repo root)::

    backend/venv/Scripts/python.exe backend/scripts/unit_economics.py \
        --fixed-inr 4500 --variable-inr 2.0 --price-inr 5.0 --target-max 5 --sessions 2000
"""
from __future__ import annotations

import argparse
import math
import sys

VOLUMES = (500, 1000, 2000, 5000, 10000)


def all_in_per_session(fixed_inr: float, sessions: int, variable_inr: float) -> float | None:
    """Fixed infra amortised over sessions + variable provider cost."""
    if sessions <= 0:
        return None
    return round(fixed_inr / sessions + variable_inr, 2)


def break_even_sessions(fixed_inr: float, price_inr: float, variable_inr: float) -> int | None:
    contribution = price_inr - variable_inr
    if contribution <= 0:
        return None
    return math.ceil(fixed_inr / contribution)


def table(fixed_inr: float, variable_inr: float, volumes=VOLUMES) -> list[dict]:
    return [
        {"sessions": volume, "all_in_inr": all_in_per_session(fixed_inr, volume, variable_inr)}
        for volume in volumes
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixed-inr", type=float, default=4500.0, help="monthly infra in INR")
    parser.add_argument("--variable-inr", type=float, default=2.0, help="provider cost per 10-min session")
    parser.add_argument("--price-inr", type=float, default=5.0, help="charged per 10-min session")
    parser.add_argument("--target-max", type=float, default=5.0, help="all-in ceiling to check")
    parser.add_argument("--sessions", type=int, default=2000, help="volume to check against the ceiling")
    args = parser.parse_args(argv)

    print(f"{'sessions/mo':>12}{'all-in/session':>18}{'margin/session':>18}")
    for row in table(args.fixed_inr, args.variable_inr):
        margin = round(args.price_inr - row["all_in_inr"], 2)
        print(f"{row['sessions']:>12}{'INR ' + str(row['all_in_inr']):>18}{'INR ' + str(margin):>18}")

    at_volume = all_in_per_session(args.fixed_inr, args.sessions, args.variable_inr)
    breakeven = break_even_sessions(args.fixed_inr, args.price_inr, args.variable_inr)
    print()
    print(f"at {args.sessions} sessions: INR {at_volume} all-in (target <= INR {args.target_max})")
    print(f"break-even at INR {args.price_inr}/session: " + (f"{breakeven} sessions/mo" if breakeven else "never (price <= variable cost)"))

    if at_volume is None or at_volume > args.target_max:
        print("FAIL: target not met at this volume")
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
