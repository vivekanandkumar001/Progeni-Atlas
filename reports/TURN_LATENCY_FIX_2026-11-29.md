# Spoken Turn Latency — Safe Fix Report (29 Nov 2026)

**Problem:** `Har turn me audio → text → audio conversion ki wajah se ~800ms se 1.5s ka minimum processing gap rehta hai.`
**Scope:** local working tree only. **No commit, push, deploy, interview start, payment or authenticated flow was performed.**
**Status:** `LOCAL-FIXED / DEPLOY-UNVERIFIED`. Production is unchanged.

---

## 1. Root cause (traced, not guessed)

The normal voice turn was strictly serial:

1. candidate stops speaking → `stopAndTranscribeAnswer()` waits on `/transcribe` (bounded to 3,000 ms);
2. `/answer` waits for the full LLM assessment (no streaming under `backend/app/services/llm_service.py`);
3. frontend speaks the LLM acknowledgement with **full TTS** (`await speakQuestion(ackText, ackId)`);
4. only then speaks the next question with another **full TTS** (`await speakQuestion(nextQText, qId)`).

A sub-30 ms studio backchannel already plays at submit (`playInstantBackchannel()`), so step 3 was a **second**, avoidable TTS round-trip. Streaming TTS (`/speak/stream`) also bypassed the in-process audio cache, so repeated/studio lines re-opened an edge-tts websocket even when audio was already in RAM.

---

## 2. What was changed

| # | Change | File | Why it is safe |
|---|---|---|---|
| 1 | Skip the acknowledgement TTS when a next question exists and the instant backchannel already played. Keep the acknowledgement as a caption only. | `frontend/web/src/app/candidate/interview/[id]/room/page.tsx` | Removes exactly one TTS round-trip from the critical path. `onSpeechStart`/`onSpeechEnd` still run for the next question, so turn advancement and state reconciliation are unchanged. |
| 2 | Voice-scoped frontend RAM cache key: `tts:${textHash}` → `tts:${textHash}:${effectiveVoice}` for both prefetch and playback. | `frontend/web/src/lib/hooks/useInterviewerSpeech.ts` | Prevents English audio being replayed for a Hinglish voice. No new provider calls. |
| 3 | `/speak/stream` now checks `_TTS_AUDIO_CACHE` first and returns cached bytes immediately with a `memory-cache` metering event. | `backend/routes/interview_routes.py` | Cache data and voice normalization are shared with the buffered route via a new `_tts_cache_key()` helper, so the two routes cannot drift. Fallback to edge-tts unchanged on a miss. |
| 4 | `/answer` replay lookup accepts both `request_id` (what the room has always sent) and `idempotencyKey` (legacy/internal). New `_resolve_answer_idempotency_key()` helper. | `backend/routes/interview_routes.py` | Retries now hit the replay cache instead of paying for a second LLM assessment or appending a duplicate turn. |
| 5 | The 3-second STT race now aborts the upload on timeout; `transcribeInterviewAudio()` accepts an `AbortSignal`. | `frontend/web/src/app/candidate/interview/[id]/room/page.tsx`, `frontend/web/src/lib/api.ts` | Transcript authority is unchanged (server transcript still preferred); a late STT response no longer occupies provider capacity or queues behind the next turn. |
| 6 | `logAudioEvent()` is no longer a no-op: bounded (200) in-memory timeline on `window.__progeniAudioTimeline` plus `performance.mark`. | `frontend/web/src/lib/hooks/useInterviewerSpeech.ts` | Makes the reported gap measurable in DevTools/real sessions. No network, no storage, no PII. |
| 7 | Unrelated one-character lint fix (apostrophe) in a staged new file so CI stays green. | `frontend/web/src/components/candidate-profile/BiometricPrivacyCard.tsx` | `India's` → `India’s`; no behavior change. |

### Expected impact (honest estimate)

- **Removed:** one complete TTS synthesis + transfer + playback-start round-trip per answered turn (the largest avoidable chunk of the reported 800 ms–1.5 s).
- **Removed:** repeated websocket setup for cached/replayed studio lines.
- **Removed:** wasted provider work and duplicate LLM billing on retry paths.
- **Still serial (not fixed here):** server STT and the full LLM assessment. Real end-to-end time-to-first-sound still depends on those providers.

**No real-device or production timing measurement was performed.** The numbers above are structural, not measured p50/p95.

---

## 3. Verification performed locally

```text
python -m pytest backend/tests -q
  -> 163 passed in 5.80s   (was 160 before; +3 latency tests)

cd frontend/web
npm test
  -> 72 tests, 72 pass, 0 fail   (was 69)
npx tsc --noEmit --incremental false
  -> clean
npm run lint
  -> 0 errors, 387 warnings
npm run build
  -> compiled successfully, 62/62 static pages
git diff --check
  -> no whitespace errors
```

New tests:
- `backend/tests/test_turn_latency.py` — dual idempotency keys, shared/voice-scoped TTS cache key, cached audio served from RAM with honest metering.
- `frontend/web/src/lib/__tests__/api.test.mjs` — STT upload forwards `AbortSignal`.
- `frontend/web/src/lib/__tests__/ui-regressions.test.mjs` — source guards: no ack-TTS before the question, voice-scoped cache key, real turn timeline.

---

## 4. Why this should not break production

- Transcript authority is untouched: typed/edited answers still win; otherwise the server transcript is still preferred over browser ASR.
- Provider fallback tiers in TTS are untouched on a cache miss; only the cache hit path is new.
- No change to interview state machine, billing amounts, LLM prompts, scoring, or role gates.
- Every new behavior is covered by local tests and a production build.
- **Staging gate is mandatory:** deploy to staging first, run two real voice turns, inspect `window.__progeniAudioTimeline` for `ANSWER_SUBMITTED → QUESTION_RECEIVED → speech start`, and only then promote.

---

## 5. Deliberately NOT done (higher risk)

| Item | Why |
|---|---|
| Start STT at `SILENCE_PENDING` instead of submit | Could truncate a candidate's late speech if they resume during the silence window; needs careful state-machine work and real-device testing. |
| LLM token streaming into TTS | No streaming path exists in `llm_service.py`; adding one changes provider contracts and scoring flow. |
| Fallback from a failed streaming pump to buffered `/speak` | Requires reworking a already-started response/audio element; higher regression risk. |
| Persistent/shared TTS cache (Redis) | Infrastructure change; process-local cache is safe and already present. |
| Production deploy / real interview run | Explicitly out of scope; no credentials and no state-changing flows performed. |

---

## 6. Working-tree note

After the earlier logical commits, an external action staged 24 files (including `reports/`). This session did **not** create or modify that index state. All changes in this report are left in the working tree; **no `git add`, `git commit`, `git push`, reset or deploy was performed for this latency work**. Review the index before creating any commit so unrelated staged files are not swept in.
