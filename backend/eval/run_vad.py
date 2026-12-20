"""VAD check with the REAL Silero ONNX model (no fake session).

What is measured
----------------
The product wrapper (``agent_runtime.vad.SileroVad``) is compared against a
reference implementation of the SAME model used the official way
(512-sample chunks + 64 samples of rolling context, state carried). The
reference is a model-based labeler, not human annotation - stated explicitly
in the report.

Frame-level precision / recall / F1 / accuracy are computed on 20 ms frames
for all speech-bearing fixtures, and false-positive rate on real noise-only
fixtures. The energy VAD is included as a baseline for context.
"""
from __future__ import annotations

import argparse
import json

import numpy as np

from eval.common import (
    BACKEND,
    SAMPLE_RATE,
    backend_syspath,
    frames,
    load_env,
    now,
    read_wav,
)
from eval import fixtures

MODEL_PATH = BACKEND / "models" / "silero_vad.onnx"


class ReferenceSilero:
    """Official usage of the same ONNX model: 512 new samples + 64 context."""

    CONTEXT = 64
    WINDOW = 512

    def __init__(self, model_path=MODEL_PATH) -> None:
        import onnxruntime as ort

        self._session = ort.InferenceSession(str(model_path), providers=["CPUExecutionProvider"])
        self._state = np.zeros((2, 1, 128), dtype="float32")
        self._context = np.zeros(self.CONTEXT, dtype="float32")

    def probabilities(self, pcm: bytes) -> list[float]:
        audio = np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768.0
        output: list[float] = []
        step = self.WINDOW
        for offset in range(0, len(audio) - step + 1, step):
            chunk = audio[offset:offset + step]
            model_input = np.concatenate([self._context, chunk]).reshape(1, -1)
            self._context = chunk[-self.CONTEXT:]
            out, self._state = self._session.run(
                None,
                {
                    "input": model_input,
                    "state": self._state,
                    "sr": np.array(SAMPLE_RATE, dtype="int64"),
                },
            )
            output.append(float(out[0][0]))
        return output

    @staticmethod
    def frame_labels(probabilities: list[float], total_frames: int, threshold: float = 0.5) -> list[bool]:
        """Map each 32 ms window probability to the 20 ms frames it covers."""
        labels = [False] * total_frames
        for index, probability in enumerate(probabilities):
            start = int(index * ReferenceSilero.WINDOW / (SAMPLE_RATE * 0.02))
            end = int((index + 1) * ReferenceSilero.WINDOW / (SAMPLE_RATE * 0.02))
            for frame in range(start, min(end, total_frames)):
                labels[frame] = probability >= threshold
        return labels


def _confusion(predicted: list[bool], truth: list[bool]) -> dict:
    tp = sum(1 for p, t in zip(predicted, truth) if p and t)
    fp = sum(1 for p, t in zip(predicted, truth) if p and not t)
    fn = sum(1 for p, t in zip(predicted, truth) if not p and t)
    tn = sum(1 for p, t in zip(predicted, truth) if not p and not t)
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = (2 * precision * recall / (precision + recall)) if precision and recall else None
    return {
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "precision": round(precision, 4) if precision is not None else None,
        "recall": round(recall, 4) if recall is not None else None,
        "f1": round(f1, 4) if f1 is not None else None,
        "accuracy": round((tp + tn) / max(1, tp + fp + fn + tn), 4),
    }


def run() -> dict:
    load_env()
    backend_syspath()
    manifest = fixtures.ensure()

    from agent_runtime.vad import EnergyVad, SileroVad

    product = SileroVad(model_path=MODEL_PATH) if MODEL_PATH.exists() else None
    if product is None:
        raise SystemExit(f"Silero model not found at {MODEL_PATH}")

    # Record the product's own probability output without changing its logic.
    product_probs: list[float] = []
    original_infer = product._infer

    def recording_infer(samples):
        value = original_infer(samples)
        product_probs.append(float(value))
        return value

    product._infer = recording_infer  # type: ignore[method-assign]

    reference = ReferenceSilero()
    energy = EnergyVad()

    rows: list[dict] = []
    pooled_pred: list[bool] = []
    pooled_truth: list[bool] = []
    pooled_energy: list[bool] = []
    noise_fp: list[float] = []
    noise_energy_fp: list[float] = []

    for entry in manifest["entries"].values():
        pcm, rate = read_wav(fixtures.fixture_path(entry["id"]))
        if rate != SAMPLE_RATE:
            raise SystemExit(f"{entry['id']}: unexpected rate {rate}")
        frame_list = list(frames(pcm))
        total = len(frame_list)

        product.engine = "silero"
        product.reset()
        product_probs.clear()
        predicted = []
        for index, frame in enumerate(frame_list):
            product.process(frame, index * 20)
            predicted.append(bool(product.in_speech))

        reference_probs = reference.probabilities(pcm)
        truth = reference.frame_labels(reference_probs, total)

        energy.reset()
        energy_pred = []
        for index, frame in enumerate(frame_list):
            energy.process(frame, index * 20)
            energy_pred.append(bool(energy.in_speech))

        if entry["category"] == "noise_only":
            noise_fp.append(round(sum(predicted) / max(1, total), 4))
            noise_energy_fp.append(round(sum(energy_pred) / max(1, total), 4))
            rows.append({
                "fixture": entry["id"],
                "category": entry["category"],
                "frames": total,
                "product_speech_fraction": round(sum(predicted) / max(1, total), 4),
                "reference_speech_fraction": round(sum(truth) / max(1, total), 4),
                "product_prob_mean": round(float(np.mean(product_probs)) if product_probs else 0.0, 4),
            })
            continue

        pooled_pred.extend(predicted)
        pooled_truth.extend(truth)
        pooled_energy.extend(energy_pred)
        rows.append({
            "fixture": entry["id"],
            "category": entry["category"],
            "frames": total,
            "product_speech_fraction": round(sum(predicted) / max(1, total), 4),
            "reference_speech_fraction": round(sum(truth) / max(1, total), 4),
            "product_prob_mean": round(float(np.mean(product_probs)) if product_probs else 0.0, 4),
            "reference_prob_mean": round(float(np.mean(reference_probs)) if reference_probs else 0.0, 4),
            "product_recall": _confusion(predicted, truth)["recall"],
            "energy_recall": _confusion(energy_pred, truth)["recall"],
        })

    per_category: dict[str, dict] = {}
    for row in rows:
        if row["category"] == "noise_only":
            continue
        bucket = per_category.setdefault(row["category"], {"product_recall": [], "energy_recall": []})
        if row["product_recall"] is not None:
            bucket["product_recall"].append(row["product_recall"])
        if row["energy_recall"] is not None:
            bucket["energy_recall"].append(row["energy_recall"])
    category_summary = {
        name: {
            "product_recall_mean": round(float(np.mean(values["product_recall"])), 4) if values["product_recall"] else None,
            "energy_recall_mean": round(float(np.mean(values["energy_recall"])), 4) if values["energy_recall"] else None,
        }
        for name, values in per_category.items()
    }

    table = [["fixture", "category", "frames", "product speech %", "reference speech %", "product P mean", "reference P mean"]]
    for row in rows:
        table.append([
            row["fixture"], row["category"], row["frames"],
            f"{row['product_speech_fraction']:.1%}", f"{row['reference_speech_fraction']:.1%}",
            row.get("product_prob_mean"), row.get("reference_prob_mean", "-"),
        ])

    return {
        "model": str(MODEL_PATH),
        "model_present": True,
        "reference": "official Silero usage (512 + 64 context) - model-based labels, not human annotation",
        "pooled_speech": _confusion(pooled_pred, pooled_truth),
        "pooled_speech_energy_baseline": _confusion(pooled_energy, pooled_truth),
        "per_category_recall": category_summary,
        "noise_only_false_positive_fraction": {
            "product_mean": round(float(np.mean(noise_fp)), 4) if noise_fp else None,
            "energy_mean": round(float(np.mean(noise_energy_fp)), 4) if noise_energy_fp else None,
        },
        "speech_fixtures": len(rows) - len(noise_fp),
        "noise_fixtures": len(noise_fp),
        "table": table,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    started = now()
    payload = run()
    payload["elapsed_s"] = round(now() - started, 2)
    if args.json:
        print(json.dumps(payload, indent=2, default=str))
    else:
        print(json.dumps({k: v for k, v in payload.items() if k != "table"}, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
