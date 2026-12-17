# Interviewer evaluation report

- mode: **real**
- started: 2026-12-19T15:17:51Z
- clock: one monotonic `time.perf_counter` per process

## VAD - real Silero ONNX (product wrapper vs official reference)

> Reference labels come from the same model used correctly (512+64 context), not human annotation.

| fixture | category | frames | product speech % | reference speech % | product P mean | reference P mean |
|---|---|---|---|---|---|---|
| in_en_hindi_m_nagpur | indian_english | 1314 | 69.7% | 69.2% | 0.705 | 0.705 |
| in_en_hindi_f_bhilwara | indian_english | 1636 | 76.6% | 77.1% | 0.764 | 0.7725 |
| in_en_tamil_m_chennai | indian_english | 950 | 78.2% | 78.6% | 0.7979 | 0.7945 |
| in_en_telugu_m_guntur | indian_english | 1507 | 69.4% | 69.6% | 0.6949 | 0.6959 |
| in_en_kannada_f_bangalore | indian_english | 1211 | 83.6% | 84.2% | 0.8424 | 0.8437 |
| in_en_malayalam_m_kerala | indian_english | 1558 | 70.8% | 71.6% | 0.7081 | 0.7121 |
| in_en_marathi_f_mumbai | indian_english | 1322 | 83.3% | 83.8% | 0.837 | 0.839 |
| in_en_gujarati_m_ahmedabad | indian_english | 1862 | 71.9% | 72.1% | 0.7166 | 0.7192 |
| en_us_m_pittsburgh | clean_english | 1093 | 77.8% | 77.5% | 0.7954 | 0.7918 |
| en_uk_f_birmingham | clean_english | 1053 | 78.9% | 79.3% | 0.7958 | 0.8025 |
| en_us_f_miami | clean_english | 936 | 83.0% | 82.8% | 0.8335 | 0.8353 |
| en_ie_m_dublin | clean_english | 903 | 80.8% | 80.4% | 0.8186 | 0.8222 |
| en_uk_f_isleofwight | clean_english | 1145 | 77.1% | 77.3% | 0.7723 | 0.7799 |
| en_us_f_abingdon | clean_english | 1012 | 77.7% | 78.1% | 0.7931 | 0.7995 |
| noise_fan | noise_only | 1046 | 0.0% | 0.0% | 0.0006 | - |
| noise_cafe | noise_only | 15000 | 1.8% | 1.5% | 0.0595 | - |
| noise_traffic | noise_only | 15000 | 0.0% | 0.0% | 0.0006 | - |
| noisy_fan_hindi | noisy_speech | 1314 | 68.1% | 67.7% | 0.6924 | 0.6886 |
| noisy_cafe_uk | noisy_speech | 1053 | 77.0% | 78.2% | 0.7883 | 0.8003 |
| noisy_traffic_telugu | noisy_speech | 1507 | 68.7% | 68.9% | 0.6885 | 0.6924 |
| lowvol_us_miami | low_volume | 936 | 82.3% | 81.9% | 0.8246 | 0.818 |
| lowvol_tamil_chennai | low_volume | 950 | 78.8% | 78.8% | 0.797 | 0.7998 |
| interrupt_us_pittsburgh_tamil | interruption | 1093 | 89.9% | 90.7% | 0.9097 | 0.9199 |
| interrupt_marathi_uk | interruption | 1322 | 94.9% | 95.2% | 0.9443 | 0.9494 |

```json
{
  "model": "C:\\Users\\vivekanand\\Desktop\\progeni\\progeni_new\\backend\\models\\silero_vad.onnx",
  "model_present": true,
  "reference": "official Silero usage (512 + 64 context) - model-based labels, not human annotation",
  "pooled_speech": {
    "tp": 19478,
    "fp": 389,
    "fn": 451,
    "tn": 5359,
    "precision": 0.9804,
    "recall": 0.9774,
    "f1": 0.9789,
    "accuracy": 0.9673
  },
  "pooled_speech_energy_baseline": {
    "tp": 19682,
    "fp": 5173,
    "fn": 247,
    "tn": 575,
    "precision": 0.7919,
    "recall": 0.9876,
    "f1": 0.879,
    "accuracy": 0.7889
  },
  "per_category_recall": {
    "indian_english": {
      "product_recall_mean": 0.9728,
      "energy_recall_mean": 0.9934
    },
    "clean_english": {
      "product_recall_mean": 0.9823,
      "energy_recall_mean": 0.993
    },
    "noisy_speech": {
      "product_recall_mean": 0.9733,
      "energy_recall_mean": 1.0
    },
    "low_volume": {
      "product_recall_mean": 0.9782,
      "energy_recall_mean": 0.9031
    },
    "interruption": {
      "product_recall_mean": 0.9899,
      "energy_recall_mean": 0.9972
    }
  },
  "noise_only_false_positive_fraction": {
    "product_mean": 0.006,
    "energy_mean": 0.997
  },
  "speech_fixtures": 21,
  "noise_fixtures": 3
}
```

## STT WER by category (Groq; Deepgram if DEEPGRAM_API_KEY)

> Deepgram: DEEPGRAM_API_KEY is not set in this environment

| fixture | category | provider | WER | latency ms | hypothesis (truncated) |
|---|---|---|---|---|---|
| in_en_hindi_m_nagpur | indian_english | groq | 0.058 | 5728 | Please call Stella, ask her to bring these things with her from the store. 6 spo |
| in_en_hindi_f_bhilwara | indian_english | groq | 0.0 | 508 | Please call Stella. Ask her to bring these things with her from the store. Six s |
| in_en_tamil_m_chennai | indian_english | groq | 0.029 | 567 | Please call Stella. Ask her to bring these things with her from the store. Six s |
| in_en_telugu_m_guntur | indian_english | groq | 0.1159 | 442 | Please call Stel. Ask her to bring these things with her from the store. Six spo |
| in_en_kannada_f_bangalore | indian_english | groq | 0.029 | 843 | Please call Stella. Ask her to bring these things with her from the store. Six s |
| in_en_malayalam_m_kerala | indian_english | groq | 0.0 | 391 | Please call Stella. Ask her to bring these things with her from the store. Six s |
| in_en_marathi_f_mumbai | indian_english | groq | 0.0145 | 403 | Please call Stella. Ask her to bring these things with her from the store. Six s |
| in_en_gujarati_m_ahmedabad | indian_english | groq | 0.0435 | 467 | Please call Stella. Ask her to bring these things with her from the store. Six s |
| en_us_m_pittsburgh | clean_english | groq | 0.0 | 373 | Please call Stella. Ask her to bring these things with her from the store. Six s |
| en_uk_f_birmingham | clean_english | groq | 0.0 | 416 | Please call Stella. Ask her to bring these things with her from the store. Six s |
| en_us_f_miami | clean_english | groq | 0.0 | 352 | Please call Stella. Ask her to bring these things with her from the store. Six s |
| en_ie_m_dublin | clean_english | groq | 0.0 | 416 | Please call Stella. Ask her to bring these things with her from the store. Six s |
| en_uk_f_isleofwight | clean_english | groq | 0.0 | 415 | Please call Stella. Ask her to bring these things with her from the store. Six s |
| en_us_f_abingdon | clean_english | groq | 0.0 | 483 | please call Stella. Ask her to bring these things with her from the store. Six s |
| noisy_fan_hindi | noisy_speech | groq | 0.0435 | 399 | Please call Stella, ask her to bring these things with her from the store. 6 spo |
| noisy_cafe_uk | noisy_speech | groq | 0.0 | 362 | Please call Stella. Ask her to bring these things with her from the store. Six s |
| noisy_traffic_telugu | noisy_speech | groq | 0.1014 | 396 | Please call Stel. Ask her to bring these things with her from the store. Six spo |
| lowvol_us_miami | low_volume | groq | 0.0 | 593 | Please call Stella. Ask her to bring these things with her from the store. Six s |
| lowvol_tamil_chennai | low_volume | groq | 0.029 | 388 | Please call Stella. Ask her to bring these things with her from the store. Six s |

```json
{
  "groq": {
    "rows": [
      {
        "fixture": "in_en_hindi_m_nagpur",
        "category": "indian_english",
        "provider": "groq",
        "wer": 0.058,
        "attempts": 1,
        "latency_ms": 5728,
        "reference_words": 69,
        "hypothesis": "Please call Stella, ask her to bring these things with her from the store. 6 spoons of fresh snow peas, 5 thick slaps of blue cheese and maybe a snack for her brother Bob. We also need a small plastic snake and a big toy frog for the kids. She can scoop these things into 3 red bags and we will go me"
      },
      {
        "fixture": "in_en_hindi_f_bhilwara",
        "category": "indian_english",
        "provider": "groq",
        "wer": 0.0,
        "attempts": 1,
        "latency_ms": 508,
        "reference_words": 69,
        "hypothesis": "Please call Stella. Ask her to bring these things with her from the store. Six spoons of fresh snow peas, five thick slabs of blue cheese and maybe a snack for her brother Bob. We also need a small plastic snake and a big toy frog for the kids. She can scoop these things into three red bags and we w"
      },
      {
        "fixture": "in_en_tamil_m_chennai",
        "category": "indian_english",
        "provider": "groq",
        "wer": 0.029,
        "attempts": 1,
        "latency_ms": 567,
        "reference_words": 69,
        "hypothesis": "Please call Stella. Ask her to bring these things with her from the store. Six spoons of fresh tanopies, five thick slabs of blue cheese and maybe a snack for her brother Bob. We also need a small plastic snake and a big toy frog for the kids. She can scoop these things into three red bags and we wi"
      },
      {
        "fixture": "in_en_telugu_m_guntur",
        "category": "indian_english",
        "provider": "groq",
        "wer": 0.1159,
        "attempts": 1,
        "latency_ms": 442,
        "reference_words": 69,
        "hypothesis": "Please call Stel. Ask her to bring these things with her from the store. Six spoons of fresh snow peas, five thick slaps of blue cheese, and maybe a snack for her brother, Bob. We also need a small plastic snack and a big toy frog for the kids. She can snoop these things into three red bags, and we'"
      },
      {
        "fixture": "in_en_kannada_f_bangalore",
        "category": "indian_english",
        "provider": "groq",
        "wer": 0.029,
        "attempts": 1,
        "latency_ms": 843,
        "reference_words": 69,
        "hypothesis": "Please call Stella. Ask her to bring these things with her from the store. Six spoons of fresh snow peas, five thick slabs of blue cheese and maybe a snack for her brother Bob. We also need a small plastic snack and a big toy for the kids. She can scoop these things into three red bags and we will g"
      },
      {
        "fixture": "in_en_malayalam_m_kerala",
        "category": "indian_english",
        "provider": "groq",
        "wer": 0.0,
        "attempts": 1,
        "latency_ms": 391,
        "reference_words": 69,
        "hypothesis": "Please call Stella. Ask her to bring these things with her from the store. Six spoons of fresh snow peas, five thick slabs of blue cheese and maybe a snack for her brother Bob. We also need a small plastic snake and a big toy frog for the kids. She can scoop these things into three red bags and we w"
      },
      {
        "fixture": "in_en_marathi_f_mumbai",
        "category": "indian_english",
        "provider": "groq",
        "wer": 0.0145,
        "attempts": 1,
        "latency_ms": 403,
        "reference_words": 69,
        "hypothesis": "Please call Stella. Ask her to bring these things with her from the store. Six spoons of fresh snow peas, five thick slabs of blue cheese and maybe a snack for her brother Bob. We also need a small plastic snack, snake and a big toy frog for the kids. She can scoop these things into three red bags a"
      },
      {
        "fixture": "in_en_gujarati_m_ahmedabad",
        "category": "indian_english",
        "provider": "groq",
        "wer": 0.0435,
        "attempts": 1,
        "latency_ms": 467,
        "reference_words": 69,
        "hypothesis": "Please call Stella. Ask her to bring these things with her from the store. Six spoons of fresh snow peas, five sleds of blue cheese and maybe a snake for her brother Bob. We also need a small plastic snake and a big toy frog for the kids. She can scoop these things into three red bags and we will go"
      },
      {
        "fixture": "en_us_m_pittsburgh",
        "category": "clean_english",
        "provider": "groq",
        "wer": 0.0,
        "attempts": 1,
        "latency_ms": 373,
        "reference_words": 69,
        "hypothesis": "Please call Stella. Ask her to bring these things with her from the store. Six spoons of fresh snow peas, five thick slabs of blue cheese, and maybe a snack for her brother Bob. We also need a small plastic snake and a big toy frog for the kids. She can scoop these things into three red bags, and we"
      },
      {
        "fixture": "en_uk_f_birmingham",
        "category": "clean_english",
        "provider": "groq",
        "wer": 0.0,
        "attempts": 1,
        "latency_ms": 416,
        "reference_words": 69,
        "hypothesis": "Please call Stella. Ask her to bring these things with her from the store. Six spoons of fresh snow peas, five thick slabs of blue cheese, and maybe a snack for her brother Bob. We also need a small plastic snake and a big toy frog for the kids. She can scoop these things into three red bags and we "
      },
      {
        "fixture": "en_us_f_miami",
        "category": "clean_english",
        "provider": "groq",
        "wer": 0.0,
        "attempts": 1,
        "latency_ms": 352,
        "reference_words": 69,
        "hypothesis": "Please call Stella. Ask her to bring these things with her from the store. Six spoons of fresh snow peas, five thick slabs of blue cheese, and maybe a snack for her brother Bob. We also need a small plastic snake and a big toy frog for the kids. She can scoop these things into three red bags, and we"
      },
      {
        "fixture": "en_ie_m_dublin",
        "category": "clean_english",
        "provider": "groq",
        "wer": 0.0,
        "attempts": 2,
        "latency_ms": 416,
        "reference_words": 69,
        "hypothesis": "Please call Stella. Ask her to bring these things with her from the store. Six spoons of fresh snow peas, five thick slabs of blue cheese and maybe a snack for her brother Bob. We also need a small plastic snake and a big toy frog for the kids. She can scoop these things into three red bags and we w"
      },
      {
        "fixture": "en_uk_f_isleofwight",
        "category": "clean_english",
        "provider": "groq",
        "wer": 0.0,
        "attempts": 1,
        "latency_ms": 415,
        "reference_words": 69,
        "hypothesis": "Please call Stella. Ask her to bring these things with her from the store. Six spoons of fresh snow peas, five thick slabs of blue cheese, and maybe a snack for her brother Bob. We also need a small plastic snake and a big toy frog for the kids. She can scoop these things into three red bags, and we"
      },
      {
        "fixture": "en_us_f_abingdon",
        "category": "clean_english",
        "provider": "groq",
        "wer": 0.0,
        "attempts": 1,
        "latency_ms": 483,
        "reference_words": 69,
        "hypothesis": "please call Stella. Ask her to bring these things with her from the store. Six spoons of fresh snow peas, five thick slabs of blue cheese, and maybe a snack for her brother Bob. We also need a small plastic snake and a big toy frog for the kids. She can scoop these things into three red bags and we "
      },
      {
        "fixture": "noisy_fan_hindi",
        "category": "noisy_speech",
        "provider": "groq",
        "wer": 0.0435,
        "attempts": 2,
        "latency_ms": 399,
        "reference_words": 69,
        "hypothesis": "Please call Stella, ask her to bring these things with her from the store. 6 spoons of fresh snow peas, 5 thick slabs of blue cheese and maybe a snack for her brother Bob. We also need a small plastic snake and a big toy frog for the kids. She can scoop these things into 3 red bags and we will go me"
      },
      {
        "fixture": "noisy_cafe_uk",
        "category": "noisy_speech",
        "provider": "groq",
        "wer": 0.0,
        "attempts": 1,
        "latency_ms": 362,
        "reference_words": 69,
        "hypothesis": "Please call Stella. Ask her to bring these things with her from the store. Six spoons of fresh snow peas, five thick slabs of blue cheese, and maybe a snack for her brother Bob. We also need a small plastic snake and a big toy frog for the kids. She can scoop these things into three red bags and we "
      },
      {
        "fixture": "noisy_traffic_telugu",
        "category": "noisy_speech",
        "provider": "groq",
        "wer": 0.1014,
        "attempts": 1,
        "latency_ms": 396,
        "reference_words": 69,
        "hypothesis": "Please call Stel. Ask her to bring these things with her from the store. Six spoons of fresh snow peas, five thick slaps of blue cheese, and maybe a snack for her brother, Bob. We also need a small plastic snack and a big toy frog for the kids. She can snoop these things into three red bags, and we'"
      },
      {
        "fixture": "lowvol_us_miami",
        "category": "low_volume",
        "provider": "groq",
        "wer": 0.0,
        "attempts": 2,
        "latency_ms": 593,
        "reference_words": 69,
        "hypothesis": "Please call Stella. Ask her to bring these things with her from the store. Six spoons of fresh snow peas, five thick slabs of blue cheese, and maybe a snack for her brother Bob. We also need a small plastic snake and a big toy frog for the kids. She can scoop these things into three red bags, and we"
      },
      {
        "fixture": "lowvol_tamil_chennai",
        "category": "low_volume",
        "provider": "groq",
        "wer": 0.029,
        "attempts": 1,
        "latency_ms": 388,
        "reference_words": 69,
        "hypothesis": "Please call Stella. Ask her to bring these things with her from the store. Six spoons of fresh tanopies, five thick slabs of blue cheese and maybe a snack for her brother Bob. We also need a small plastic snake and a big toy frog for the kids. She can scoop these things into three red bags and we wi"
      }
    ],
    "by_category": {
      "clean_english": {
        "n": 6,
        "wer_mean": 0.0
      },
      "indian_english": {
        "n": 8,
        "wer_mean": 0.0362
      },
      "low_volume": {
        "n": 2,
        "wer_mean": 0.0145
      },
      "noisy_speech": {
        "n": 3,
        "wer_mean": 0.0483
      }
    },
    "error": ""
  },
  "deepgram": {
    "rows": [],
    "by_category": {},
    "error": "DEEPGRAM_API_KEY is not set in this environment"
  }
}
```

## Stage latency - 6/6 turns

> One monotonic clock; energy VAD because the product Silero wrapper is measured separately.

| turn | fixture | vad_endpoint_ms | stt_final_ms | llm_ttft_ms | tts_ttfb_ms | first_audio_ms | turn_total_ms | cost INR |
|---|---|---|---|---|---|---|---|---|
| 1 | in_en_hindi_m_nagpur | 3300 | 488.32 | 2402.17 | 6852.09 | 6852.13 | 7744 | 0.1103 |
| 2 | in_en_hindi_f_bhilwara | 3300 | 486.04 | 2212.69 | 3746.17 | 3746.2 | 3841 | 0.1185 |
| 3 | in_en_tamil_m_chennai | 3300 | 144.12 | - | 2030.21 | 2030.23 | 2084 | 0.0195 |
| 4 | in_en_telugu_m_guntur | 2720 | 165.51 | - | 165.78 | 165.78 | 218 | 0.0305 |
| 5 | in_en_kannada_f_bangalore | 2740 | 382.21 | 2023.64 | 3678.64 | 3678.67 | 5366 | 0.0924 |
| 6 | in_en_malayalam_m_kerala | 3300 | 294.35 | - | 294.5 | 294.51 | 352 | 0.0322 |

```json
{
  "mode": "real",
  "realtime": false,
  "vad_engine": "energy",
  "turns_requested": 6,
  "turns_completed": 6,
  "failures": [],
  "summary": {
    "vad_endpoint_ms": {
      "n": 6,
      "p50": 3300.0,
      "p95": 3300.0,
      "min": 2720.0,
      "max": 3300.0,
      "mean": 3110.0
    },
    "stt_final_ms": {
      "n": 6,
      "p50": 294.35,
      "p95": 488.32,
      "min": 144.12,
      "max": 488.32,
      "mean": 326.76
    },
    "llm_ttft_ms": {
      "n": 3,
      "p50": 2212.69,
      "p95": 2402.17,
      "min": 2023.64,
      "max": 2402.17,
      "mean": 2212.83
    },
    "tts_ttfb_ms": {
      "n": 6,
      "p50": 2030.21,
      "p95": 6852.09,
      "min": 165.78,
      "max": 6852.09,
      "mean": 2794.57
    },
    "first_audio_ms": {
      "n": 6,
      "p50": 2030.23,
      "p95": 6852.13,
      "min": 165.78,
      "max": 6852.13,
      "mean": 2794.59
    },
    "turn_total_ms": {
      "n": 6,
      "p50": 2084.0,
      "p95": 7744.0,
      "min": 218.0,
      "max": 7744.0,
      "mean": 3267.5
    }
  },
  "provider_summary": {
    "stt": {
      "calls": 6,
      "ok": 6,
      "errors": [],
      "providers": [
        "batch"
      ],
      "duration_ms": {
        "n": 6,
        "p50": 287.53,
        "p95": 478.2,
        "min": 138.26,
        "max": 478.2,
        "mean": 320.26
      }
    },
    "llm": {
      "calls": 3,
      "ok": 3,
      "errors": [],
      "providers": [
        "gemini"
      ],
      "duration_ms": {
        "n": 3,
        "p50": 4932.64,
        "p95": 6943.08,
        "min": 3267.07,
        "max": 6943.08,
        "mean": 5047.6
      }
    },
    "tts": {
      "calls": 13,
      "ok": 7,
      "errors": [
        {
          "provider": "",
          "error": ""
        },
        {
          "provider": "",
          "error": ""
        },
        {
          "provider": "",
          "error": ""
        },
        {
          "provider": "",
          "error": ""
        },
        {
          "provider": "",
          "error": ""
        },
        {
          "provider": "",
          "error": ""
        }
      ],
      "providers": [
        "edge"
      ],
      "duration_ms": {
        "n": 13,
        "p50": 4.7,
        "p95": 1886.94,
        "min": 0.41,
        "max": 4926.44,
        "mean": 891.98
      }
    }
  },
  "provider_calls": [
    {
      "kind": "tts",
      "started_at_s": 26889.7308,
      "duration_ms": 203.62,
      "ok": false,
      "provider": "",
      "error": "",
      "chunks": 0,
      "chars": 74,
      "cancelled": true
    },
    {
      "kind": "stt",
      "started_at_s": 26890.0249,
      "duration_ms": 477.7,
      "ok": true,
      "provider": "batch",
      "error": "",
      "chars": 347
    },
    {
      "kind": "tts",
      "started_at_s": 26892.5411,
      "duration_ms": 4926.44,
      "ok": true,
      "provider": "edge",
      "error": "",
      "chunks": 280,
      "chars": 92,
      "cancelled": false
    },
    {
      "kind": "llm",
      "started_at_s": 26890.5281,
      "duration_ms": 6943.08,
      "ok": true,
      "provider": "gemini",
      "error": "",
      "chunks": 9,
      "model": "gemini-3.5-flash-lite"
    },
    {
      "kind": "tts",
      "started_at_s": 26897.5015,
      "duration_ms": 3.59,
      "ok": false,
      "provider": "",
      "error": "",
      "chunks": 0,
      "chars": 97,
      "cancelled": true
    },
    {
      "kind": "stt",
      "started_at_s": 26897.5984,
      "duration_ms": 478.2,
      "ok": true,
      "provider": "batch",
      "error": "",
      "chars": 347
    },
    {
      "kind": "tts",
      "started_at_s": 26899.938,
      "duration_ms": 1403.69,
      "ok": true,
      "provider": "edge",
      "error": "",
      "chunks": 214,
      "chars": 75,
      "cancelled": false
    },
    {
      "kind": "llm",
      "started_at_s": 26898.0769,
      "duration_ms": 3267.07,
      "ok": true,
      "provider": "gemini",
      "error": "",
      "chunks": 9,
      "model": "gemini-3.5-flash-lite"
    },
    {
      "kind": "tts",
      "started_at_s": 26901.3703,
      "duration_ms": 4.7,
      "ok": false,
      "provider": "",
      "error": "",
      "chunks": 0,
      "chars": 87,
      "cancelled": true
    },
    {
      "kind": "stt",
      "started_at_s": 26901.4283,
      "duration_ms": 138.26,
      "ok": true,
      "provider": "batch",
      "error": "",
      "chars": 0
    },
    {
      "kind": "tts",
      "started_at_s": 26901.5667,
      "duration_ms": 1886.94,
      "ok": true,
      "provider": "edge",
      "error": "",
      "chunks": 179,
      "chars": 53,
      "cancelled": false
    },
    {
      "kind": "tts",
      "started_at_s": 26903.4551,
      "duration_ms": 2.14,
      "ok": false,
      "provider": "",
      "error": "",
      "chunks": 0,
      "chars": 74,
      "cancelled": true
    },
    {
      "kind": "stt",
      "started_at_s": 26903.508,
      "duration_ms": 162.21,
      "ok": true,
      "provider": "batch",
      "error": "",
      "chars": 0
    },
    {
      "kind": "tts",
      "started_at_s": 26903.6704,
      "duration_ms": 1.16,
      "ok": true,
      "provider": "",
      "error": "",
      "chunks": 179,
      "chars": 53,
      "cancelled": false
    },
    {
      "kind": "tts",
      "started_at_s": 26903.6722,
      "duration_ms": 2.28,
      "ok": false,
      "provider": "",
      "error": "",
      "chunks": 0,
      "chars": 97,
      "cancelled": true
    },
    {
      "kind": "stt",
      "started_at_s": 26903.7259,
      "duration_ms": 377.69,
      "ok": true,
      "provider": "batch",
      "error": "",
      "chars": 342
    },
    {
      "kind": "tts",
      "started_at_s": 26905.8774,
      "duration_ms": 1526.93,
      "ok": true,
      "provider": "edge",
      "error": "",
      "chunks": 239,
      "chars": 77,
      "cancelled": false
    },
    {
      "kind": "tts",
      "started_at_s": 26907.4044,
      "duration_ms": 1630.45,
      "ok": true,
      "provider": "edge",
      "error": "",
      "chunks": 146,
      "chars": 41,
      "cancelled": false
    },
    {
      "kind": "llm",
      "started_at_s": 26904.1039,
      "duration_ms": 4932.64,
      "ok": true,
      "provider": "gemini",
      "error": "",
      "chunks": 5,
      "model": "gemini-3.5-flash-lite"
    },
    {
      "kind": "tts",
      "started_at_s": 26909.0373,
      "duration_ms": 3.45,
      "ok": false,
      "provider": "",
      "error": "",
      "chunks": 0,
      "chars": 87,
      "cancelled": true
    },
    {
      "kind": "stt",
      "started_at_s": 26909.1078,
      "duration_ms": 287.53,
      "ok": true,
      "provider": "batch",
      "error": "",
      "chars": 0
    },
    {
      "kind": "tts",
      "started_at_s": 26909.3954,
      "duration_ms": 0.41,
      "ok": true,
      "provider": "",
      "error": "",
      "chunks": 179,
      "chars": 53,
      "cancelled": false
    }
  ],
  "budget": {
    "limit_inr": 25.0,
    "spent_inr": 0.9734,
    "events": [
      {
        "label": "stt in_en_hindi_m_nagpur",
        "inr": 0.03,
        "spent_inr": 0.03
      },
      {
        "label": "stt in_en_hindi_f_bhilwara",
        "inr": 0.03,
        "spent_inr": 0.06
      },
      {
        "label": "stt in_en_tamil_m_chennai",
        "inr": 0.03,
        "spent_inr": 0.09
      },
      {
        "label": "stt in_en_telugu_m_guntur",
        "inr": 0.03,
        "spent_inr": 0.12
      },
      {
        "label": "stt in_en_kannada_f_bangalore",
        "inr": 0.03,
        "spent_inr": 0.15
      },
      {
        "label": "stt in_en_malayalam_m_kerala",
        "inr": 0.03,
        "spent_inr": 0.18
      },
      {
        "label": "stt in_en_marathi_f_mumbai",
        "inr": 0.03,
        "spent_inr": 0.21
      },
      {
        "label": "stt in_en_gujarati_m_ahmedabad",
        "inr": 0.03,
        "spent_inr": 0.24
      },
      {
        "label": "stt en_us_m_pittsburgh",
        "inr": 0.03,
        "spent_inr": 0.27
      },
      {
        "label": "stt en_uk_f_birmingham",
        "inr": 0.03,
        "spent_inr": 0.3
      },
      {
        "label": "stt en_us_f_miami",
        "inr": 0.03,
        "spent_inr": 0.33
      },
      {
        "label": "stt en_ie_m_dublin",
        "inr": 0.03,
        "spent_inr": 0.36
      },
      {
        "label": "stt en_uk_f_isleofwight",
        "inr": 0.03,
        "spent_inr": 0.39
      },
      {
        "label": "stt en_us_f_abingdon",
        "inr": 0.03,
        "spent_inr": 0.42
      },
      {
        "label": "stt noisy_fan_hindi",
        "inr": 0.03,
        "spent_inr": 0.45
      },
      {
        "label": "stt noisy_cafe_uk",
        "inr": 0.03,
        "spent_inr": 0.48
      },
      {
        "label": "stt noisy_traffic_telugu",
        "inr": 0.03,
        "spent_inr": 0.51
      },
      {
        "label": "stt lowvol_us_miami",
        "inr": 0.03,
        "spent_inr": 0.54
      },
      {
        "label": "stt lowvol_tamil_chennai",
        "inr": 0.03,
        "spent_inr": 0.57
      },
      {
        "label": "turn 1",
        "inr": 0.1103,
        "spent_inr": 0.6803
      },
      {
        "label": "turn 2",
        "inr": 0.1185,
        "spent_inr": 0.7988
      },
      {
        "label": "turn 3",
        "inr": 0.0195,
        "spent_inr": 0.8183
      },
      {
        "label": "turn 4",
        "inr": 0.0305,
        "spent_inr": 0.8488
      },
      {
        "label": "turn 5",
        "inr": 0.0924,
        "spent_inr": 0.9412
      },
      {
        "label": "turn 6",
        "inr": 0.0322,
        "spent_inr": 0.9734
      },
      {
        "label": "barge-in LLM lines",
        "inr": 0.2,
        "spent_inr": 1.1734
      }
    ]
  }
}
```

## Barge-in with real audio + real TTS

| run | candidate | offset s | cancel audio | cancel latency ms | chunks after cancel | STT frames after | pass |
|---|---|---|---|---|---|---|---|
| 1 | in_en_hindi_m_nagpur | 2.0 | True | 82.11 | 0 | 29 | True |
| 2 | in_en_hindi_f_bhilwara | 2.5 | True | 593.37 | 0 | 31 | True |
| 3 | in_en_tamil_m_chennai | 3.0 | True | 33.48 | 0 | 31 | True |
| 4 | in_en_telugu_m_guntur | 3.5 | True | -1097.46 | 0 | 0 | False |
| 5 | in_en_kannada_f_bangalore | 2.0 | True | 69.75 | 0 | 31 | True |
| 6 | in_en_malayalam_m_kerala | 2.5 | True | 532.64 | 0 | 31 | True |
| 7 | in_en_marathi_f_mumbai | 3.0 | True | 31.12 | 0 | 32 | True |
| 8 | in_en_gujarati_m_ahmedabad | 3.5 | True | 415.19 | 0 | 33 | True |
| 9 | en_us_m_pittsburgh | 2.0 | True | 61.35 | 0 | 31 | True |
| 10 | en_uk_f_birmingham | 2.5 | True | 30.79 | 0 | 30 | True |
| 11 | en_us_f_miami | 3.0 | True | 133.7 | 0 | 27 | True |
| 12 | en_ie_m_dublin | 3.5 | True | 949.29 | 0 | 31 | True |
| 13 | en_uk_f_isleofwight | 2.0 | True | 96.08 | 0 | 23 | True |
| 14 | en_us_f_abingdon | 2.5 | True | 48.63 | 0 | 31 | True |
| 15 | noisy_fan_hindi | 3.0 | True | 29.51 | 0 | 17 | True |
| 16 | noisy_cafe_uk | 3.5 | True | 27.72 | 0 | 31 | True |
| 17 | noisy_traffic_telugu | 2.0 | True | 704.25 | 0 | 31 | True |
| 18 | lowvol_us_miami | 2.5 | True | 31.04 | 0 | 32 | True |
| 19 | lowvol_tamil_chennai | 3.0 | True | 67.88 | 0 | 28 | True |
| 20 | in_en_hindi_m_nagpur | 3.5 | True | 32.67 | 0 | 26 | True |

```json
{
  "vad_engine": "silero",
  "runs_requested": 20,
  "pass_count": 19,
  "cancel_latency_ms": {
    "n": 20,
    "p50": 67.88,
    "p95": 704.25,
    "min": -1097.46,
    "max": 949.29
  },
  "runs": [
    {
      "run": 1,
      "candidate": "in_en_hindi_m_nagpur",
      "offset_s": 2.0,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 82.11,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 29,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "CANDIDATE_SPEAKING",
      "pass": true
    },
    {
      "run": 2,
      "candidate": "in_en_hindi_f_bhilwara",
      "offset_s": 2.5,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 593.37,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 31,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "CANDIDATE_SPEAKING",
      "pass": true
    },
    {
      "run": 3,
      "candidate": "in_en_tamil_m_chennai",
      "offset_s": 3.0,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 33.48,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 31,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "CANDIDATE_SPEAKING",
      "pass": true
    },
    {
      "run": 4,
      "candidate": "in_en_telugu_m_guntur",
      "offset_s": 3.5,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": -1097.46,
      "audio_frames_after_cancel": 26,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 0,
      "state_at_cancel": "LISTENING",
      "state_after": "LISTENING",
      "pass": false
    },
    {
      "run": 5,
      "candidate": "in_en_kannada_f_bangalore",
      "offset_s": 2.0,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 69.75,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 31,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "CANDIDATE_SPEAKING",
      "pass": true
    },
    {
      "run": 6,
      "candidate": "in_en_malayalam_m_kerala",
      "offset_s": 2.5,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 532.64,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 31,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "CANDIDATE_SPEAKING",
      "pass": true
    },
    {
      "run": 7,
      "candidate": "in_en_marathi_f_mumbai",
      "offset_s": 3.0,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 31.12,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 32,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "CANDIDATE_SPEAKING",
      "pass": true
    },
    {
      "run": 8,
      "candidate": "in_en_gujarati_m_ahmedabad",
      "offset_s": 3.5,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 415.19,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 33,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "CANDIDATE_SPEAKING",
      "pass": true
    },
    {
      "run": 9,
      "candidate": "en_us_m_pittsburgh",
      "offset_s": 2.0,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 61.35,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 31,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "CANDIDATE_SPEAKING",
      "pass": true
    },
    {
      "run": 10,
      "candidate": "en_uk_f_birmingham",
      "offset_s": 2.5,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 30.79,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 30,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "CANDIDATE_SPEAKING",
      "pass": true
    },
    {
      "run": 11,
      "candidate": "en_us_f_miami",
      "offset_s": 3.0,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 133.7,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 27,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "CANDIDATE_SPEAKING",
      "pass": true
    },
    {
      "run": 12,
      "candidate": "en_ie_m_dublin",
      "offset_s": 3.5,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 949.29,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 31,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "CANDIDATE_SPEAKING",
      "pass": true
    },
    {
      "run": 13,
      "candidate": "en_uk_f_isleofwight",
      "offset_s": 2.0,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 96.08,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 23,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "CANDIDATE_SPEAKING",
      "pass": true
    },
    {
      "run": 14,
      "candidate": "en_us_f_abingdon",
      "offset_s": 2.5,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 48.63,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 31,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "CANDIDATE_SPEAKING",
      "pass": true
    },
    {
      "run": 15,
      "candidate": "noisy_fan_hindi",
      "offset_s": 3.0,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 29.51,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 17,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "CANDIDATE_SPEAKING",
      "pass": true
    },
    {
      "run": 16,
      "candidate": "noisy_cafe_uk",
      "offset_s": 3.5,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 27.72,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 31,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "CANDIDATE_SPEAKING",
      "pass": true
    },
    {
      "run": 17,
      "candidate": "noisy_traffic_telugu",
      "offset_s": 2.0,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 704.25,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 31,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "CANDIDATE_SPEAKING",
      "pass": true
    },
    {
      "run": 18,
      "candidate": "lowvol_us_miami",
      "offset_s": 2.5,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 31.04,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 32,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "CANDIDATE_SPEAKING",
      "pass": true
    },
    {
      "run": 19,
      "candidate": "lowvol_tamil_chennai",
      "offset_s": 3.0,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 67.88,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 28,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "CANDIDATE_SPEAKING",
      "pass": true
    },
    {
      "run": 20,
      "candidate": "in_en_hindi_m_nagpur",
      "offset_s": 3.5,
      "vad_engine": "silero",
      "cancel_audio": true,
      "cancel_latency_ms": 32.67,
      "audio_frames_after_cancel": 0,
      "tts_chunks_after_cancel": 0,
      "stt_frames_after": 26,
      "state_at_cancel": "CANDIDATE_SPEAKING",
      "state_after": "ENDPOINT_PENDING",
      "pass": true
    }
  ]
}
```

## Budget

> Conservative estimate from the usage meter; not an invoice.

```json
{
  "limit_inr": 25.0,
  "spent_inr": 1.1734,
  "events": [
    {
      "label": "stt in_en_hindi_m_nagpur",
      "inr": 0.03,
      "spent_inr": 0.03
    },
    {
      "label": "stt in_en_hindi_f_bhilwara",
      "inr": 0.03,
      "spent_inr": 0.06
    },
    {
      "label": "stt in_en_tamil_m_chennai",
      "inr": 0.03,
      "spent_inr": 0.09
    },
    {
      "label": "stt in_en_telugu_m_guntur",
      "inr": 0.03,
      "spent_inr": 0.12
    },
    {
      "label": "stt in_en_kannada_f_bangalore",
      "inr": 0.03,
      "spent_inr": 0.15
    },
    {
      "label": "stt in_en_malayalam_m_kerala",
      "inr": 0.03,
      "spent_inr": 0.18
    },
    {
      "label": "stt in_en_marathi_f_mumbai",
      "inr": 0.03,
      "spent_inr": 0.21
    },
    {
      "label": "stt in_en_gujarati_m_ahmedabad",
      "inr": 0.03,
      "spent_inr": 0.24
    },
    {
      "label": "stt en_us_m_pittsburgh",
      "inr": 0.03,
      "spent_inr": 0.27
    },
    {
      "label": "stt en_uk_f_birmingham",
      "inr": 0.03,
      "spent_inr": 0.3
    },
    {
      "label": "stt en_us_f_miami",
      "inr": 0.03,
      "spent_inr": 0.33
    },
    {
      "label": "stt en_ie_m_dublin",
      "inr": 0.03,
      "spent_inr": 0.36
    },
    {
      "label": "stt en_uk_f_isleofwight",
      "inr": 0.03,
      "spent_inr": 0.39
    },
    {
      "label": "stt en_us_f_abingdon",
      "inr": 0.03,
      "spent_inr": 0.42
    },
    {
      "label": "stt noisy_fan_hindi",
      "inr": 0.03,
      "spent_inr": 0.45
    },
    {
      "label": "stt noisy_cafe_uk",
      "inr": 0.03,
      "spent_inr": 0.48
    },
    {
      "label": "stt noisy_traffic_telugu",
      "inr": 0.03,
      "spent_inr": 0.51
    },
    {
      "label": "stt lowvol_us_miami",
      "inr": 0.03,
      "spent_inr": 0.54
    },
    {
      "label": "stt lowvol_tamil_chennai",
      "inr": 0.03,
      "spent_inr": 0.57
    },
    {
      "label": "turn 1",
      "inr": 0.1103,
      "spent_inr": 0.6803
    },
    {
      "label": "turn 2",
      "inr": 0.1185,
      "spent_inr": 0.7988
    },
    {
      "label": "turn 3",
      "inr": 0.0195,
      "spent_inr": 0.8183
    },
    {
      "label": "turn 4",
      "inr": 0.0305,
      "spent_inr": 0.8488
    },
    {
      "label": "turn 5",
      "inr": 0.0924,
      "spent_inr": 0.9412
    },
    {
      "label": "turn 6",
      "inr": 0.0322,
      "spent_inr": 0.9734
    },
    {
      "label": "barge-in LLM lines",
      "inr": 0.2,
      "spent_inr": 1.1734
    }
  ]
}
```

