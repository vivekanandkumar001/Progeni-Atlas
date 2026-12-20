# Interviewer evaluation harness

Real-component evaluation for the Architecture 2 interviewer. It is deliberately separate from unit tests: unit tests use fakes, this harness uses the real Silero ONNX model, real human audio, real STT, real Gemini and real Edge TTS, with a hard INR budget.

## Layout

```
backend/eval/
  fixtures.json                 source manifest (speakers, noise, derived recipes, licenses)
  fixtures.py                   downloads + converts + builds 24 real-audio fixtures
  common.py                     one monotonic clock, WER, percentile stats, budget, report
  run_vad.py                    real Silero ONNX vs official reference usage
  run_stt_wer.py                Groq vs Deepgram WER by accent/noise category
  run_latency.py                stage-wise latency, n turns, one clock
  run_bargein.py                real-audio interruption -> TTS cancel latency
  run_quality.py                interview quality on the separate 32-turn subset
  run_term_wer.py               term-level WER for technical vocabulary (needs human recordings)
  run_all.py                    orchestrates and writes the Markdown + JSON report
  quality/
    build_subset.py             deterministic subset builder
    human_labeled_subset.json   32 turns (labels inherited from the repo corpus)
    LABELING_TEMPLATE.csv       for a real human re-label
    build_labeling_sheets.py    blind sheets: neutral T01..T32 ids, per-labeler shuffle
    mapping_PRIVATE.csv         neutral id -> original id (never give this to labelers)
    labeling/labeler_A.csv      blind sheet for interviewer A (3 columns only)
    labeling/labeler_B.csv      blind sheet for interviewer B (different order)
    labeling/labeler_A_labels.csv  where A writes labels (keyed by T-id)
    labeling/labeler_B_labels.csv  where B writes labels (keyed by T-id)
    compute_agreement.py        joins via the mapping; Cohen's kappa + model-vs-labeler
    technical_terms.json        10 interview-style sentences with technical term lists
    RECORDING_SCRIPT.md         recording protocol for the term-level WER
```

## Real vs stub

| | `--mode stub` | `--mode real` |
|---|---|---|
| Providers | deterministic fakes | real Silero / Groq / Gemini / Edge TTS |
| Cost | INR 0 | bounded by `--budget-inr` (default 25) |
| Purpose | validate harness wiring in CI | actual measurements |
| Numbers in the report | marked STUB, never compared to real | reported with raw values |

The nightly workflow (`.github/workflows/nightly-eval.yml`) always runs the stub job and runs the real job only when `GEMINI_API_KEY` is configured, with `EVAL_BUDGET_INR` and a 90-minute timeout.

## Audio fixtures (24 clips, all real human speech / real noise)

Speech: **Speech Accent Archive**, George Mason University - `CC BY-NC-SA 4.0`. This is a research/evaluation license: do not redistribute the audio and confirm commercial-use terms before shipping fixtures in a product. Audio is downloaded at run time into `.cache/` (gitignored), never committed.

Noise: **MS-SNSD**, Microsoft - `MIT`.

| Category | Count | What |
|---|---|---|
| clean English | 6 | native English speakers (US, UK, IE) reading the standard paragraph |
| Indian English accents | 8 | India-born speakers with 8 different L1s (Hindi, Tamil, Telugu, Kannada, Malayalam, Marathi, Gujarati) across regions and sexes |
| noisy speech | 3 | the same real speech mixed with real fan / cafe / traffic noise at 8-10 dB SNR |
| low volume | 2 | real speech attenuated by -18 dB |
| interruption | 2 | two real human recordings overlapped (constructed, not a live conversation) |
| noise only | 3 | fan, cafe, traffic |

Synthetic TTS-only speech is never used as a fixture. The `interrupt_*` clips are constructed overlaps of real recordings - this is documented in the manifest and is the honest limit of what can be produced without a real two-party recording.

Run `python -m eval.fixtures` to fetch everything; `python -m eval.fixtures --force` re-downloads.

## What each check measures (and its limits)

1. **VAD (`run_vad.py`)** - the product `SileroVad` wrapper vs a reference implementation of the same model used the official way (512 samples + 64 context). Precision/recall/F1 on 20 ms frames over 21 speech clips; false-positive rate over noise-only clips. The reference is model-based, **not human annotation**.
2. **STT WER (`run_stt_wer.py`)** - Groq (configured provider) on 19 single-speaker clips, grouped by accent/noise category. Ground truth is the elicitation paragraph every speaker reads verbatim. Deepgram runs only when `DEEPGRAM_API_KEY` exists; otherwise the report says it was not measured. Groq's 20 RPM free tier is respected with backoff.
3. **Latency (`run_latency.py`)** - n turns through the real voice loop. Marks: speech end (ground truth = last frame of the clip), VAD endpoint, STT final, LLM TTFT, TTS TTFB, first audio, turn total. Every mark uses `time.perf_counter`. Energy VAD is used here on purpose: the product Silero wrapper is measured separately (it never detects speech), so using it would measure silence.
4. **Barge-in (`run_bargein.py`)** - the agent speaks through real Edge TTS (paced to playback speed); the candidate track of an interruption fixture is fed at real time. Asserts `cancel_audio` is emitted, counts audio frames and TTS chunks after cancellation, STT frames received after the interruption, and reports cancel latency in ms.
5. **Quality (`run_quality.py`)** - the real `assess_turn` on the separate 32-turn subset: decision agreement, score MAE, probe consistency, per-stratum agreement, confusion matrix.

## Label provenance (honest)

- The repo golden corpus (`backend/tests/golden/interview_transcripts.json`) has **no documented authoring process** - who wrote the labels and how is **NOT FOUND**.
- `human_labeled_subset.json` re-packages 32 of those turns into a separate, stratified file. It is **not** a newly human-labeled set. `human_authorship` is marked **UNVERIFIED**: the labels look hand-written, but that is an assumption.
- `LABELING_TEMPLATE.csv` exists so a human interviewer can produce a genuinely human-labeled set; `run_quality.py` reads `human_review` from the subset when it is filled in.

## Budget

Every real run is capped by `--budget-inr` (default INR 25). Cost is estimated from the product's usage meter per turn plus conservative per-call estimates; exceeding the cap aborts the run. The report always prints spend vs cap. This is an estimate, not an invoice.

## Commands

```bash
cd backend
python -m eval.fixtures
python -m eval.run_vad
python -m eval.run_stt_wer
python -m eval.run_latency --turns 30
python -m eval.run_bargein
python -m eval.run_quality --mode real
python -m eval.run_all --mode real --budget-inr 25
python -m eval.run_all --mode stub --only latency,quality --turns 5 --budget-inr 0
```
