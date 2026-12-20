"""Cohen's kappa and agreement for the two blind labelers + the model.

The sheets use neutral ids (T01..T32). This script joins them back to the
original turn ids through ``mapping_PRIVATE.csv`` before comparing anything.

Usage (from backend/):
    python eval/quality/compute_agreement.py
    python eval/quality/compute_agreement.py --labels-a ... --labels-b ... --model ...
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_MAPPING = HERE / "mapping_PRIVATE.csv"
DEFAULT_LABELS = {
    "A": HERE / "labeling" / "labeler_A_labels.csv",
    "B": HERE / "labeling" / "labeler_B_labels.csv",
}
DEFAULT_MODEL = HERE / "model_output_snapshot_2026-12-13.json"
DIMENSIONS = ("relevance_0_10", "depth_0_10", "correctness_0_10")


# --------------------------------------------------------------------------- #
# Metrics
# --------------------------------------------------------------------------- #
def cohens_kappa(first: list[str], second: list[str]) -> float | None:
    """Cohen's kappa for two raters over nominal labels."""
    pairs = [(a, b) for a, b in zip(first, second) if a and b]
    if not pairs:
        return None
    total = len(pairs)
    observed = sum(1 for a, b in pairs if a == b) / total
    labels = {a for a, _ in pairs} | {b for _, b in pairs}
    expected = sum(
        (sum(1 for a, _ in pairs if a == label) / total)
        * (sum(1 for _, b in pairs if b == label) / total)
        for label in labels
    )
    if expected >= 1.0:
        return 1.0 if observed >= 1.0 else None
    return round((observed - expected) / (1.0 - expected), 4)


def pearson(first: list[float], second: list[float]) -> float | None:
    pairs = list(zip(first, second))
    if len(pairs) < 3:
        return None
    xs = [a for a, _ in pairs]
    ys = [b for _, b in pairs]
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    cov = sum((x - mx) * (y - my) for x, y in pairs)
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx <= 0 or vy <= 0:
        return None
    return round(cov / math.sqrt(vx * vy), 4)


def _num(value) -> float | None:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


# --------------------------------------------------------------------------- #
# Loading
# --------------------------------------------------------------------------- #
def load_mapping(path: Path) -> dict[str, str]:
    """neutral_id -> original turn id."""
    with path.open(newline="", encoding="utf-8") as handle:
        return {
            row["neutral_id"]: row["original_turn_id"]
            for row in csv.DictReader(handle)
            if row.get("neutral_id")
        }


def load_csv(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def load_labels(sheet_path: Path, labels_path: Path, mapping: dict[str, str]) -> dict[str, dict]:
    """Return original_turn_id -> row with labels, from the response file (or the sheet)."""
    rows: list[dict] = []
    if labels_path.exists():
        rows = load_csv(labels_path)
    if not rows and sheet_path.exists():
        rows = load_csv(sheet_path)  # backward compatible: labels inside the sheet
    result = {}
    for row in rows:
        neutral = str(row.get("turn_id") or "").strip()
        original = mapping.get(neutral)
        if original:
            result[original] = row
    return result


def load_model(path: Path) -> dict[str, dict]:
    if not path or not path.exists():
        return {}
    blob = path.read_bytes()
    if blob.startswith(b"\xff\xfe"):
        raw = blob.decode("utf-16")  # PowerShell redirection writes UTF-16
    else:
        raw = blob.decode("utf-8", "replace")
    data = json.loads(raw[raw.find("{"):])
    return {row["turn_id"]: row for row in data.get("rows") or []}


# --------------------------------------------------------------------------- #
# Comparison
# --------------------------------------------------------------------------- #
def compare(label_rows: dict[str, dict], other_rows: dict[str, dict], *, other_is_model: bool = False) -> dict:
    ids = sorted(set(label_rows) & set(other_rows))
    pairs = []
    for turn_id in ids:
        left = label_rows[turn_id]
        right = other_rows[turn_id]
        left_decision = str(
            (left.get("actual_decision") if other_is_model else left.get("decision")) or ""
        ).upper()
        right_decision = str(right.get("decision") or "").upper()
        if left_decision and right_decision:
            pairs.append((left, right, left_decision, right_decision))

    decisions_left = [pair[2] for pair in pairs]
    decisions_right = [pair[3] for pair in pairs]
    result: dict = {
        "turns_compared": len(pairs),
        "decision_agreement": (
            round(sum(1 for a, b in zip(decisions_left, decisions_right) if a == b) / len(pairs), 4)
            if pairs else None
        ),
        "decision_kappa": cohens_kappa(decisions_left, decisions_right),
        "score_mae": {},
        "score_pearson": {},
    }
    for dimension in DIMENSIONS:
        values_left, values_right = [], []
        for left, right, _, _ in pairs:
            if other_is_model:
                left_value = _num((left.get("actual_scores") or {}).get(dimension.replace("_0_10", "")))
            else:
                left_value = _num(left.get(dimension))
            right_value = _num(right.get(dimension))
            if left_value is not None and right_value is not None:
                values_left.append(left_value)
                values_right.append(right_value)
        if values_left:
            result["score_mae"][dimension] = round(
                sum(abs(a - b) for a, b in zip(values_left, values_right)) / len(values_left), 4
            )
            result["score_pearson"][dimension] = pearson(values_left, values_right)
        else:
            result["score_mae"][dimension] = None
            result["score_pearson"][dimension] = None
    return result


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--mapping", type=Path, default=DEFAULT_MAPPING)
    parser.add_argument("--labels-a", type=Path, default=DEFAULT_LABELS["A"])
    parser.add_argument("--labels-b", type=Path, default=DEFAULT_LABELS["B"])
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    args = parser.parse_args()

    if not args.mapping.exists():
        print("private mapping missing; run: python eval/quality/build_labeling_sheets.py")
        return 0
    mapping = load_mapping(args.mapping)
    a = load_labels(args.labels_a.parent / "labeler_A.csv", args.labels_a, mapping)
    b = load_labels(args.labels_b.parent / "labeler_B.csv", args.labels_b, mapping)
    filled_a = sum(1 for row in a.values() if row.get("decision"))
    filled_b = sum(1 for row in b.values() if row.get("decision"))
    report: dict = {
        "turns_in_mapping": len(mapping),
        "labeler_a": {"turns_joined": len(a), "labeled": filled_a},
        "labeler_b": {"turns_joined": len(b), "labeled": filled_b},
    }
    if min(filled_a, filled_b) == 0:
        report["status"] = "WAITING_FOR_LABELS - fill labeler_A_labels.csv and labeler_B_labels.csv first"
        print(json.dumps(report, indent=2))
        return 0

    report["inter_labeler"] = compare(a, b)
    model = load_model(args.model)
    if model:
        report["model_vs_labeler_a"] = compare(model, a, other_is_model=True)
        report["model_vs_labeler_b"] = compare(model, b, other_is_model=True)
        agreed = [
            turn_id for turn_id in set(a) & set(b)
            if str(a[turn_id].get("decision") or "").upper()
            and str(a[turn_id].get("decision") or "").upper() == str(b[turn_id].get("decision") or "").upper()
        ]
        report["consensus_note"] = (
            f"{len(agreed)} of {min(filled_a, filled_b)} labeled turns have both labelers agreeing on the decision"
        )
    else:
        report["model_vs_labelers"] = "model output not found (--model)"
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
