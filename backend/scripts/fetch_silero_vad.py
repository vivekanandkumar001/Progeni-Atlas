"""Download the Silero VAD v5 ONNX model used by the realtime agent.

The model is never committed (``backend/models/`` is gitignored). The pinned
SHA-256 is the integrity guarantee: if upstream changes the file, this script
fails loudly instead of silently running a different model.

Usage (from the repo root)::

    backend/venv/Scripts/python.exe backend/scripts/fetch_silero_vad.py
    backend/venv/Scripts/python.exe backend/scripts/fetch_silero_vad.py --force
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
import tempfile
import urllib.request
from pathlib import Path

# silero-vad v5 ONNX (inputs: input, state[2,None,128], sr).
MODEL_URL = "https://github.com/snakers4/silero-vad/raw/master/src/silero_vad/data/silero_vad.onnx"
MODEL_SHA256 = "f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31"
MODEL_BYTES = 2_204_103

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DEST = REPO_ROOT / "backend" / "models" / "silero_vad.onnx"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(dest: Path, *, url: str = MODEL_URL, force: bool = False) -> Path:
    if dest.exists() and not force:
        if _sha256(dest) == MODEL_SHA256:
            print(f"Silero VAD already present: {dest}")
            return dest
        raise SystemExit(
            f"{dest} exists but does not match the pinned SHA-256. "
            "Re-run with --force to replace it."
        )

    dest.parent.mkdir(parents=True, exist_ok=True)
    print(f"Downloading {url}")
    fd, tmp_name = tempfile.mkstemp(suffix=".onnx", dir=str(dest.parent))
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        urllib.request.urlretrieve(url, tmp)
        size = tmp.stat().st_size
        digest = _sha256(tmp)
        if digest != MODEL_SHA256:
            raise SystemExit(
                f"SHA-256 mismatch: got {digest} ({size} bytes), expected {MODEL_SHA256} "
                f"({MODEL_BYTES} bytes). Refusing to install."
            )
        tmp.replace(dest)
    finally:
        if tmp.exists():
            tmp.unlink()
    print(f"Installed {dest} ({dest.stat().st_size} bytes, sha256 verified)")
    return dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST)
    parser.add_argument("--url", default=MODEL_URL)
    parser.add_argument("--force", action="store_true", help="replace an existing file")
    args = parser.parse_args(argv)
    fetch(args.dest, url=args.url, force=args.force)
    return 0


if __name__ == "__main__":
    sys.exit(main())
