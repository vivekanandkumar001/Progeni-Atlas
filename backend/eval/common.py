"""Shared helpers for the interviewer evaluation harness.

Design rules:
* one monotonic clock per process (`time.perf_counter`) for every latency mark;
* every result is written as raw JSON plus a rendered Markdown report;
* a real run is always bounded by an explicit INR budget;
* nothing here writes to MongoDB or mutates interview state.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
EVAL_DIR = Path(__file__).resolve().parent
CACHE_DIR = EVAL_DIR / ".cache"
RESULTS_DIR = EVAL_DIR / "results"
FIXTURE_WAV_DIR = CACHE_DIR / "wav"
RAW_DIR = CACHE_DIR / "raw"

PARAGRAPH = (
    "Please call Stella. Ask her to bring these things with her from the store: "
    "Six spoons of fresh snow peas, five thick slabs of blue cheese, and maybe a "
    "snack for her brother Bob. We also need a small plastic snake and a big toy "
    "frog for the kids. She can scoop these things into three red bags, and we "
    "will go meet her Wednesday at the train station."
)

FRAME_BYTES = 640  # 20 ms PCM16 mono 16 kHz
FRAME_MS = 20
SAMPLE_RATE = 16_000


def load_env() -> None:
    """Load backend/.env without printing any secret."""
    try:
        from dotenv import load_dotenv
    except Exception:
        return
    load_dotenv(BACKEND / ".env")


def now() -> float:
    """The only clock used by the harness: monotonic seconds."""
    return time.perf_counter()


def ms(start: float, end: float | None = None) -> float:
    return round(((end if end is not None else now()) - start) * 1000.0, 2)


def read_wav(path: str | Path) -> tuple[bytes, int]:
    """Return (raw PCM16 bytes, sample rate). Mono/stereo handled by ffmpeg upstream."""
    with wave.open(str(path), "rb") as handle:
        if handle.getsampwidth() != 2:
            raise ValueError(f"{path}: only 16-bit WAV is supported")
        if handle.getnchannels() != 1:
            raise ValueError(f"{path}: expected mono WAV (ffmpeg conversion should have handled this)")
        return handle.readframes(handle.getnframes()), int(handle.getframerate())


def write_wav(path: str | Path, pcm: bytes, rate: int = SAMPLE_RATE) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(int(rate))
        handle.writeframes(pcm)
    return path


def to_pcm16k(pcm: bytes, rate: int) -> bytes:
    from agent_runtime.tts import resample_pcm16

    return resample_pcm16(pcm, rate, SAMPLE_RATE)


def frames(pcm: bytes, frame_bytes: int = FRAME_BYTES):
    for offset in range(0, len(pcm) - frame_bytes + 1, frame_bytes):
        yield pcm[offset:offset + frame_bytes]


def percentile(values: list[float], p: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    if p <= 0:
        return ordered[0]
    if p >= 100:
        return ordered[-1]
    rank = int(round((p / 100.0) * (len(ordered) - 1)))
    return ordered[rank]


def summarize(values: list[float]) -> dict:
    clean = [float(v) for v in values if isinstance(v, (int, float))]
    if not clean:
        return {"n": 0, "p50": None, "p95": None, "min": None, "max": None, "mean": None}
    return {
        "n": len(clean),
        "p50": round(percentile(clean, 50) or 0.0, 2),
        "p95": round(percentile(clean, 95) or 0.0, 2),
        "min": round(min(clean), 2),
        "max": round(max(clean), 2),
        "mean": round(sum(clean) / len(clean), 2),
    }


_WORD_RE = re.compile(r"[a-z0-9']+")


def normalize_words(text: str) -> list[str]:
    return _WORD_RE.findall(str(text or "").lower())


def edit_distance(ref: list[str], hyp: list[str]) -> int:
    if not ref:
        return len(hyp)
    previous = list(range(len(hyp) + 1))
    for i, ref_word in enumerate(ref, start=1):
        current = [i]
        for j, hyp_word in enumerate(hyp, start=1):
            cost = 0 if ref_word == hyp_word else 1
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + cost))
        previous = current
    return previous[-1]


def word_error_rate(reference: str, hypothesis: str) -> float | None:
    ref = normalize_words(reference)
    hyp = normalize_words(hypothesis)
    if not ref:
        return None
    return round(edit_distance(ref, hyp) / len(ref), 4)


@dataclass
class Budget:
    """Hard INR cap for one real run. Estimates are deliberately conservative."""

    limit_inr: float = 25.0
    spent_inr: float = 0.0
    events: list[dict] = field(default_factory=list)

    def charge(self, inr: float, label: str) -> None:
        self.spent_inr = round(self.spent_inr + max(0.0, float(inr)), 4)
        self.events.append({"label": label, "inr": round(float(inr), 4), "spent_inr": self.spent_inr})
        if self.spent_inr > self.limit_inr:
            raise SystemExit(
                f"evaluation budget exceeded: INR {self.spent_inr} > {self.limit_inr} (raise --budget-inr explicitly)"
            )

    def snapshot(self) -> dict:
        return {"limit_inr": self.limit_inr, "spent_inr": self.spent_inr, "events": self.events}


class Report:
    """Collects one section per check and renders Markdown + JSON."""

    def __init__(self, *, mode: str, started_at: str):
        self.mode = mode
        self.started_at = started_at
        self.sections: list[dict] = []

    def add(self, name: str, payload: dict, *, status: str = "measured", note: str = "") -> None:
        self.sections.append({"name": name, "status": status, "note": note, "payload": payload})

    def skipped(self, name: str, reason: str) -> None:
        self.add(name, {}, status="not_measured", note=reason)

    def to_dict(self) -> dict:
        return {"mode": self.mode, "started_at": self.started_at, "sections": self.sections}

    def write(self, stem: str = "report") -> tuple[Path, Path]:
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
        json_path = RESULTS_DIR / f"{stem}_{self.mode}_{stamp}.json"
        md_path = RESULTS_DIR / f"{stem}_{self.mode}_{stamp}.md"
        json_path.write_text(json.dumps(self.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
        md_path.write_text(self.render_markdown(), encoding="utf-8")
        return json_path, md_path

    def render_markdown(self) -> str:
        lines = [
            "# Interviewer evaluation report",
            "",
            f"- mode: **{self.mode}**",
            f"- started: {self.started_at}",
            f"- clock: one monotonic `time.perf_counter` per process",
            "",
        ]
        for section in self.sections:
            lines.append(f"## {section['name']}")
            lines.append("")
            if section["note"]:
                lines.append(f"> {section['note']}")
                lines.append("")
            if section["status"] != "measured":
                lines.append(f"**NOT MEASURED** ({section['status']})")
                lines.append("")
                continue
            payload = section["payload"]
            table = payload.get("table") if isinstance(payload, dict) else None
            if table:
                header = table[0]
                lines.append("| " + " | ".join(str(h) for h in header) + " |")
                lines.append("|" + "|".join("---" for _ in header) + "|")
                for row in table[1:]:
                    lines.append("| " + " | ".join(str(c) for c in row) + " |")
                lines.append("")
            raw = {k: v for k, v in (payload or {}).items() if k != "table"}
            if raw:
                lines.append("```json")
                lines.append(json.dumps(raw, indent=2, ensure_ascii=False, default=str))
                lines.append("```")
                lines.append("")
        return "\n".join(lines) + "\n"


def require_keys(*names: str) -> tuple[bool, str]:
    missing = [name for name in names if not (os.environ.get(name) or "").strip()]
    if missing:
        return False, "missing env: " + ", ".join(missing)
    return True, ""


def backend_syspath() -> None:
    if str(BACKEND) not in sys.path:
        sys.path.insert(0, str(BACKEND))
