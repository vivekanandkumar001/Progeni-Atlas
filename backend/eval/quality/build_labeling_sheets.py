"""Build blind labeling sheets for the 32-turn subset.

Privacy / blindness rules:
* turn ids are neutral T01..T32; the original ids live ONLY in
  ``quality/mapping_PRIVATE.csv`` (never give it to a labeler);
* the T-id assignment itself is shuffled, so T01..T10 do not correspond to a
  stratum;
* labeler A and labeler B get the rows in two different random orders;
* each sheet contains ONLY ``turn_id, question, candidate_answer`` - no
  expected label, no model output, no stratum, no metadata, no hint.

Labels are recorded in separate response files (``labeler_X_labels.csv``) so
the sheet itself stays clean.
"""
from __future__ import annotations

import csv
import json
import random
from pathlib import Path

HERE = Path(__file__).resolve().parent
QUALITY_DIR = HERE
SUBSET = HERE / "human_labeled_subset.json"
LABELING_DIR = HERE / "labeling"
MAPPING = QUALITY_DIR / "mapping_PRIVATE.csv"

SHEET_COLUMNS = ["turn_id", "question", "candidate_answer"]
LABEL_COLUMNS = [
    "turn_id",
    "decision",
    "relevance_0_10",
    "depth_0_10",
    "correctness_0_10",
    "confidence_1_5",
    "notes",
    "labeler",
    "labeled_at",
]

# Fixed seeds keep the sheets reproducible while giving each labeler a
# different order and hiding the stratum behind the neutral ids.
MAPPING_SEED = 7
ORDER_SEEDS = {"A": 101, "B": 202}


def build() -> dict:
    subset = json.loads(SUBSET.read_text(encoding="utf-8"))
    turns = subset["turns"]

    shuffled_for_mapping = list(turns)
    random.Random(MAPPING_SEED).shuffle(shuffled_for_mapping)
    mapping = [
        {"neutral_id": f"T{index + 1:02d}", "original_turn_id": turn["turn_id"]}
        for index, turn in enumerate(shuffled_for_mapping)
    ]
    by_neutral = {row["neutral_id"]: row["original_turn_id"] for row in mapping}
    by_original = {turn["turn_id"]: turn for turn in turns}

    LABELING_DIR.mkdir(parents=True, exist_ok=True)
    MAPPING.parent.mkdir(parents=True, exist_ok=True)
    with MAPPING.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["neutral_id", "original_turn_id"])
        writer.writeheader()
        writer.writerows(mapping)

    for labeler in ("A", "B"):
        rows = [
            {
                "turn_id": neutral_id,
                "question": by_original[original_id]["question"],
                "candidate_answer": by_original[original_id]["answer"],
            }
            for neutral_id, original_id in by_neutral.items()
        ]
        random.Random(ORDER_SEEDS[labeler]).shuffle(rows)
        with (LABELING_DIR / f"labeler_{labeler}.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=SHEET_COLUMNS)
            writer.writeheader()
            writer.writerows(rows)

        with (LABELING_DIR / f"labeler_{labeler}_labels.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=LABEL_COLUMNS)
            writer.writeheader()
            for row in rows:
                writer.writerow({"turn_id": row["turn_id"], "labeler": f"labeler_{labeler}"})

    (LABELING_DIR / "README.md").write_text(
        "# Independent labeling\n\n"
        "**Do not open `../mapping_PRIVATE.csv`.** It maps the neutral ids back to\n"
        "the original corpus and would bias you.\n\n"
        "1. Open only your own sheet (`labeler_A.csv` or `labeler_B.csv`).\n"
        "2. Write your labels into your own `labeler_X_labels.csv`, keyed by `turn_id`.\n"
        "3. `decision`: PASS | PROBE_FURTHER | SWITCH_TOPIC | CLARIFY.\n"
        "4. `relevance_0_10`, `depth_0_10`, `correctness_0_10`: integers 0-10.\n"
        "5. `confidence_1_5`: how sure you are (5 = very sure).\n"
        "6. Work independently - do not discuss with the other labeler.\n"
        "7. After both are done: `python eval/quality/compute_agreement.py`\n",
        encoding="utf-8",
    )
    return {"mapping": str(MAPPING), "sheets": 2, "turns": len(mapping)}


def main() -> int:
    print(json.dumps(build(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
