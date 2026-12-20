"""Download and build the real-audio fixture set.

Sources (see fixtures.json):
* speech - Speech Accent Archive, George Mason University, CC BY-NC-SA 4.0
* noise  - MS-SNSD, Microsoft, MIT License

No synthetic (TTS-only) speech is used. Derived clips are deterministic
mixtures of real human recordings and real noise:
    noisy_*      speech + noise at a fixed SNR
    lowvol_*     real speech attenuated
    interrupt_*  two real human recordings overlapped (constructed, not a live
                 conversation - documented as such in the manifest)

Everything is cached under backend/eval/.cache (gitignored).
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

import numpy as np

from eval.common import (
    BACKEND,
    CACHE_DIR,
    FIXTURE_WAV_DIR,
    RAW_DIR,
    SAMPLE_RATE,
    backend_syspath,
    load_env,
    read_wav,
    to_pcm16k,
    write_wav,
)

MANIFEST_PATH = Path(__file__).resolve().parent / "fixtures.json"
CACHE_MANIFEST = CACHE_DIR / "manifest.json"
USER_AGENT = "progeni-eval-harness/1.0 (+interview evaluation)"


def load_spec() -> dict:
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def _download(url: str, dest: Path, *, force: bool = False) -> Path:
    if dest.exists() and not force:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=120) as response, dest.open("wb") as handle:
        while True:
            chunk = response.read(1 << 16)
            if not chunk:
                break
            handle.write(chunk)
    return dest


def _ffmpeg_to_wav(source: Path, dest: Path) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(source),
         "-ac", "1", "-ar", str(SAMPLE_RATE), "-sample_fmt", "s16", str(dest)],
        check=True,
    )
    return dest


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _parse_speaker_page(html: str) -> dict:
    text = re.sub(r"<script.*?</script>", " ", html, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text)

    def between(label: str, stop: str) -> str:
        match = re.search(rf"{label}\s+(.*?)\s+{stop}", text, flags=re.S)
        return match.group(1).strip() if match else ""

    return {
        "birthplace": between("birth place", "native language")[:120],
        "native_language": between("native language", "other language")[:60],
        "age_sex": between("age, sex", "age of English onset")[:40],
    }


def _rms(samples: np.ndarray) -> float:
    if samples.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))


def _pcm_to_array(pcm: bytes) -> np.ndarray:
    return np.frombuffer(pcm, dtype="<i2").astype(np.float32)


def _array_to_pcm(samples: np.ndarray) -> bytes:
    clipped = np.clip(samples, -32768, 32767).astype("<i2")
    return clipped.tobytes()


def _mix_at_snr(speech: np.ndarray, noise: np.ndarray, snr_db: float) -> np.ndarray:
    if noise.size < speech.size:
        repeats = int(math.ceil(speech.size / max(1, noise.size)))
        noise = np.tile(noise, repeats)
    noise = noise[: speech.size]
    speech_rms = _rms(speech)
    noise_rms = _rms(noise) or 1e-9
    target_noise_rms = speech_rms / (10 ** (snr_db / 20.0))
    return speech + noise * (target_noise_rms / noise_rms)


def fetch(force: bool = False) -> dict:
    """Download sources, build every fixture WAV and return the cache manifest."""
    load_env()
    spec = load_spec()
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    FIXTURE_WAV_DIR.mkdir(parents=True, exist_ok=True)

    entries: dict[str, dict] = {}
    pcm_by_id: dict[str, bytes] = {}

    # ---- base speech -------------------------------------------------------
    for item in spec["speech"]:
        speaker = item["speaker"]
        raw_mp3 = _download(spec["speech_base_url"].format(speaker=speaker), RAW_DIR / f"{speaker}.mp3", force=force)
        page_path = RAW_DIR / f"{speaker}.html"
        if not page_path.exists() or force:
            request = urllib.request.Request(
                spec["speech_page_url"].format(speaker=speaker), headers={"User-Agent": USER_AGENT}
            )
            page_path.write_bytes(urllib.request.urlopen(request, timeout=60).read())
        meta = _parse_speaker_page(page_path.read_text(encoding="utf-8", errors="replace"))

        wav_path = _ffmpeg_to_wav(raw_mp3, FIXTURE_WAV_DIR / f"{item['id']}.wav")
        pcm, rate = read_wav(wav_path)
        pcm = to_pcm16k(pcm, rate)
        write_wav(wav_path, pcm)
        pcm_by_id[item["id"]] = pcm
        entries[item["id"]] = {
            "id": item["id"],
            "category": item["category"],
            "accent_note": item.get("accent_note", ""),
            "source": f"Speech Accent Archive speaker {speaker}",
            "source_url": spec["speech_base_url"].format(speaker=speaker),
            "source_page": spec["speech_page_url"].format(speaker=speaker),
            "license": spec["license_notes"]["speech"],
            **meta,
            "ground_truth": spec["ground_truth_paragraph"],
            "sha256": _sha256(wav_path),
            "duration_s": round(len(pcm) / 2 / SAMPLE_RATE, 2),
        }

    # ---- noise -------------------------------------------------------------
    for item in spec["noise"]:
        raw = _download(spec["noise_base_url"].format(path=item["path"]), RAW_DIR / Path(item["path"]).name, force=force)
        wav_path = _ffmpeg_to_wav(raw, FIXTURE_WAV_DIR / f"{item['id']}.wav")
        pcm, rate = read_wav(wav_path)
        pcm = to_pcm16k(pcm, rate)
        write_wav(wav_path, pcm)
        pcm_by_id[item["id"]] = pcm
        entries[item["id"]] = {
            "id": item["id"],
            "category": "noise_only",
            "noise_kind": item["kind"],
            "source": f"MS-SNSD {item['path']}",
            "source_url": spec["noise_base_url"].format(path=item["path"]),
            "license": spec["license_notes"]["noise"],
            "ground_truth": None,
            "sha256": _sha256(wav_path),
            "duration_s": round(len(pcm) / 2 / SAMPLE_RATE, 2),
        }

    # ---- derived -----------------------------------------------------------
    for item in spec["derived"]:
        kind = item["type"]
        if kind == "mix":
            speech = _pcm_to_array(pcm_by_id[item["speech"]])
            noise = _pcm_to_array(pcm_by_id[item["noise"]])
            mixed = _mix_at_snr(speech, noise, float(item["snr_db"]))
            pcm = _array_to_pcm(mixed)
            base = entries[item["speech"]]
            extra = {
                "derived_from": [item["speech"], item["noise"]],
                "snr_db": item["snr_db"],
                "ground_truth": base.get("ground_truth"),
                "accent_note": base.get("accent_note", ""),
                "birthplace": base.get("birthplace", ""),
                "native_language": base.get("native_language", ""),
            }
            category = "noisy_speech"
        elif kind == "attenuate":
            speech = _pcm_to_array(pcm_by_id[item["speech"]])
            pcm = _array_to_pcm(speech * (10 ** (float(item["gain_db"]) / 20.0)))
            base = entries[item["speech"]]
            extra = {
                "derived_from": [item["speech"]],
                "gain_db": item["gain_db"],
                "ground_truth": base.get("ground_truth"),
                "accent_note": base.get("accent_note", ""),
                "birthplace": base.get("birthplace", ""),
                "native_language": base.get("native_language", ""),
            }
            category = "low_volume"
        elif kind == "overlap":
            primary = _pcm_to_array(pcm_by_id[item["primary"]])
            secondary = _pcm_to_array(pcm_by_id[item["secondary"]])
            offset = int(float(item["offset_s"]) * SAMPLE_RATE)
            length = max(primary.size, offset + secondary.size)
            mixed = np.zeros(length, dtype=np.float32)
            mixed[: primary.size] += primary
            mixed[offset: offset + secondary.size] += secondary
            pcm = _array_to_pcm(mixed)
            extra = {
                "derived_from": [item["primary"], item["secondary"]],
                "candidate_track": item["secondary"],
                "candidate_offset_s": item["offset_s"],
                "ground_truth": None,
                "note": "Constructed overlap of two real human recordings - not a live conversational recording.",
            }
            category = "interruption"
        else:
            raise ValueError(f"unknown derived type: {kind}")

        wav_path = FIXTURE_WAV_DIR / f"{item['id']}.wav"
        write_wav(wav_path, pcm)
        entries[item["id"]] = {
            "id": item["id"],
            "category": category,
            "source": "derived from Speech Accent Archive / MS-SNSD",
            "license": spec["license_notes"]["speech"],
            "sha256": _sha256(wav_path),
            "duration_s": round(len(pcm) / 2 / SAMPLE_RATE, 2),
            **extra,
        }

    manifest = {
        "spec_version": 1,
        "sample_rate": SAMPLE_RATE,
        "license_notes": spec["license_notes"],
        "entries": entries,
    }
    CACHE_MANIFEST.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest


def ensure(force: bool = False) -> dict:
    """Return the cached manifest, fetching once if needed."""
    if CACHE_MANIFEST.exists() and not force:
        return json.loads(CACHE_MANIFEST.read_text(encoding="utf-8"))
    return fetch(force=force)


def fixture_path(fixture_id: str) -> Path:
    return FIXTURE_WAV_DIR / f"{fixture_id}.wav"


def by_category(manifest: dict, *categories: str) -> list[dict]:
    wanted = set(categories)
    return [entry for entry in manifest["entries"].values() if entry["category"] in wanted]


def speech_bearing(manifest: dict) -> list[dict]:
    return [
        entry for entry in manifest["entries"].values()
        if entry["category"] in ("clean_english", "indian_english", "noisy_speech", "low_volume")
    ]


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    force = "--force" in argv
    manifest = fetch(force=force)
    counts: dict[str, int] = {}
    for entry in manifest["entries"].values():
        counts[entry["category"]] = counts.get(entry["category"], 0) + 1
    print(json.dumps({"fixtures": len(manifest["entries"]), "by_category": counts, "cache": str(CACHE_DIR)}, indent=2))
    return 0


if __name__ == "__main__":
    backend_syspath()
    sys.exit(main())
