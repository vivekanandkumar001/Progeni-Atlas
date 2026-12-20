"""Build the separate 32-turn quality subset from the repo golden corpus.

Selection is deterministic and stratified:
  * every weak turn (5 transcripts x 2 = 10)
  * 6 strong transcripts x 2 = 12
  * 5 average transcripts x 2 = 10
  -> 32 turns

IMPORTANT HONESTY NOTE
The labels come from ``backend/tests/golden/interview_transcripts.json``. The
repo contains no record of who authored them or how (NOT FOUND). This script
does not create new human labels; it only re-packages existing ones into a
separate file so they can be evaluated independently. ``human_authorship`` is
marked UNVERIFIED and a labeling template is emitted for a real human review.
"""
from __future__ import annotations

import json
from pathlib import Path

EVAL_DIR = Path(__file__).resolve().parents[1]
BACKEND = EVAL_DIR.parent
CORPUS = BACKEND / "tests" / "golden" / "interview_transcripts.json"
OUT = Path(__file__).resolve().parent / "human_labeled_subset.json"
TEMPLATE = Path(__file__).resolve().parent / "LABELING_TEMPLATE.csv"

STRONG_IDS = [
    "strong-backend-01", "strong-frontend-01", "strong-data-01",
    "strong-devops-01", "strong-ml-01", "strong-intern-01",
]
AVERAGE_IDS = [
    "average-backend-01", "average-frontend-01", "average-data-01",
    "average-devops-01", "average-ml-01",
]


def build() -> dict:
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    by_id = {item["id"]: item for item in corpus}
    selected_ids = (
        [item["id"] for item in corpus if item["id"].startswith("weak-")]
        + STRONG_IDS
        + AVERAGE_IDS
    )
    turns = []
    for transcript_id in selected_ids:
        transcript = by_id.get(transcript_id)
        if not transcript:
            raise SystemExit(f"golden transcript not found: {transcript_id}")
        for index, turn in enumerate(transcript["turns"]):
            turns.append({
                "turn_id": f"{transcript_id}#{index + 1}",
                "transcript_id": transcript_id,
                "stratum": transcript_id.split("-")[0],
                "turn_index": index + 1,
                "role": transcript.get("role"),
                "seniority": transcript.get("seniority"),
                "question": turn["question"],
                "answer": turn["answer"],
                "expected_decision": turn.get("expected_decision"),
                "expected_scores": turn.get("expected_scores") or {},
                "must_not_claim": turn.get("must_not_claim") or [],
                "label_source": "inherited: backend/tests/golden/interview_transcripts.json",
                "human_review": None,
            })
    return {
        "meta": {
            "source_corpus": str(CORPUS.relative_to(BACKEND)).replace("\\", "/"),
            "selection": "all weak turns + 6 strong transcripts + 5 average transcripts = 32 turns",
            "label_provenance": (
                "NOT FOUND - the repository does not document who wrote the golden labels "
                "or how they were produced."
            ),
            "human_authorship": (
                "UNVERIFIED - labels are inherited from the repo corpus and assumed to be "
                "human-authored based on their style; this is an assumption, not proof."
            ),
            "how_to_fix": (
                "Have a human interviewer re-label with LABELING_TEMPLATE.csv and merge the "
                "result into human_review on each turn."
            ),
            "turn_count": len(turns),
        },
        "turns": turns,
    }


def write_template(subset: dict) -> None:
    lines = ["turn_id,decision,relevance_0_10,depth_0_10,correctness_0_10,reviewer,reviewed_at,notes"]
    for turn in subset["turns"]:
        lines.append(f"{turn['turn_id']},,,,,,,")
    TEMPLATE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    subset = build()
    OUT.write_text(json.dumps(subset, indent=2, ensure_ascii=False), encoding="utf-8")
    write_template(subset)
    print(json.dumps({"out": str(OUT), "turns": subset["meta"]["turn_count"]}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
