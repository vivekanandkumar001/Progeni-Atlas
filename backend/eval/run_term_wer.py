"""Term-level WER for technical interview vocabulary.

Consumes real human recordings (see quality/RECORDING_SCRIPT.md). TTS files are
only a wiring check and are labelled as such in the output.

For every recording:
  * overall WER against the sentence
  * term recall: which of the sentence's technical terms appear in the
    transcript (multi-word terms matched as a phrase)
  * term WER = 1 - term recall, plus the list of missed terms
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from eval.common import CACHE_DIR, backend_syspath, load_env, word_error_rate

HERE = Path(__file__).resolve().parent
TERMS = HERE / "quality" / "technical_terms.json"
DEFAULT_RECORDINGS = CACHE_DIR / "term_recordings"


def _normalize(text: str) -> str:
    text = str(text or "").lower().replace("-", " ")
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def term_present(term: str, hypothesis: str) -> bool:
    needle = _normalize(term)
    return bool(needle) and f" {needle} " in f" {_normalize(hypothesis)} "


def run(*, recordings_dir: Path, include_deepgram: bool = True) -> dict:
    load_env()
    spec = json.loads(TERMS.read_text(encoding="utf-8"))
    manifest_path = recordings_dir / spec.get("recordings_manifest", "recordings.json")
    sentences = {item["id"]: item for item in spec["sentences"]}
    if not manifest_path.exists():
        return {
            "status": "NOT MEASURED",
            "reason": f"no recordings manifest at {manifest_path}",
            "next_step": "record the sentences in quality/RECORDING_SCRIPT.md and add recordings.json",
        }
    recordings = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not recordings:
        return {"status": "NOT MEASURED", "reason": "recordings manifest is empty"}

    backend_syspath()
    from core.stt_service import transcribe_file

    rows = []
    for item in recordings:
        path = recordings_dir / item["file"]
        sentence = sentences.get(item.get("sentence_id") or "")
        if sentence is None or not path.exists():
            rows.append({**item, "error": "missing sentence id or audio file"})
            continue
        text, provider = transcribe_file(str(path), language="en")
        missed = [term for term in sentence["terms"] if not term_present(term, text)]
        rows.append({
            "file": item["file"],
            "sentence_id": sentence["id"],
            "speaker": item.get("speaker", ""),
            "accent": item.get("accent", ""),
            "provider": provider or "FAILED",
            "overall_wer": word_error_rate(sentence["text"], text),
            "terms_total": len(sentence["terms"]),
            "terms_hit": len(sentence["terms"]) - len(missed),
            "term_recall": round((len(sentence["terms"]) - len(missed)) / len(sentence["terms"]), 4),
            "term_wer": round(len(missed) / len(sentence["terms"]), 4),
            "missed_terms": missed,
            "hypothesis": (text or "")[:400],
        })

    usable = [row for row in rows if row.get("provider") not in (None, "FAILED") and row.get("term_recall") is not None]
    summary = {
        "recordings": len(rows),
        "usable": len(usable),
        "overall_wer_mean": round(sum(row["overall_wer"] for row in usable) / len(usable), 4) if usable else None,
        "term_recall_mean": round(sum(row["term_recall"] for row in usable) / len(usable), 4) if usable else None,
        "term_wer_mean": round(sum(row["term_wer"] for row in usable) / len(usable), 4) if usable else None,
    }
    by_speaker: dict[str, list[float]] = {}
    for row in usable:
        by_speaker.setdefault(row["speaker"] or "unknown", []).append(row["term_recall"])
    summary["term_recall_by_speaker"] = {
        speaker: round(sum(values) / len(values), 4) for speaker, values in by_speaker.items()
    }
    table = [["file", "sentence", "speaker", "provider", "WER", "term recall", "missed terms"]]
    for row in rows:
        table.append([
            row.get("file"), row.get("sentence_id"), row.get("speaker"), row.get("provider"),
            row.get("overall_wer"), row.get("term_recall"), ", ".join(row.get("missed_terms") or [])[:120],
        ])
    return {"status": "measured", "summary": summary, "rows": rows, "table": table}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--recordings-dir", type=Path, default=DEFAULT_RECORDINGS)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    payload = run(recordings_dir=args.recordings_dir)
    print(json.dumps(payload, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
