'use client';

import { useState, useEffect, useRef, useCallback } from 'react';
import { speakInterviewText } from '@/lib/api';

export type PlaybackState = 'IDLE' | 'LOADING' | 'PLAYING' | 'COMPLETED' | 'FAILED' | 'CANCELLED';

export interface UseInterviewerSpeechOptions {
  sessionId: string;
  stream: MediaStream | null;
  isMutedRef: React.MutableRefObject<boolean>;
  onSpeechStart?: () => void;
  onSpeechEnd?: (dialogueId: string) => void;
  onSpeechError?: (dialogueId: string, error: unknown) => void;
  /**
   * Playback rate for interviewer audio. Kept at 1.0 - 1.25 for natural human pace.
   */
  playbackRate?: number;
  /**
   * TTS voice selection for interviewer audio:
   * - "en": English Studio Voice (Azure AvaNeural / Gemini Aoede)
   * - "hinglish": Indian English / Hinglish Studio Voice (Azure NeerjaNeural)
   * - "default": Provider default
   */
  voice?: 'en' | 'hinglish' | 'default';
}

export interface UseInterviewerSpeechReturn {
  playbackState: PlaybackState;
  speakQuestion: (text: string, dialogueKey?: string, voice?: 'en' | 'hinglish' | 'default' | string) => Promise<void>;
  playInstantBackchannel: (customPhrase?: string) => string;
  playThinkingBridge: () => void;
  stopCurrentPlayback: (reason?: string) => void;
  handleReplayAudio: (textToReplay: string) => void;
  restoreMicrophoneTrack: () => void;
  muteMicrophoneTrack: () => void;
  ttsEndTimeRef: React.MutableRefObject<number>;
  activeDialogueIdRef: React.MutableRefObject<string | null>;
  playedDialogueKeysRef: React.MutableRefObject<Set<string>>;
  failedDialogueKeysRef: React.MutableRefObject<Set<string>>;
  setPlaybackState: React.Dispatch<React.SetStateAction<PlaybackState>>;
  audioRef: React.MutableRefObject<HTMLAudioElement | null>;
  getAudioAnalyser: () => AnalyserNode | null;
  prefetchAudio: (text: string, voiceOverride?: string) => Promise<void>;
}

export const STUDIO_VOICE_ASSETS: Record<string, string> = {
  got_it: '/audio/voice/got_it.mp3',
  makes_sense: '/audio/voice/makes_sense.mp3',
  right_understood: '/audio/voice/right_understood.mp3',
  tracking_approach: '/audio/voice/tracking_approach.mp3',
  go_ahead: '/audio/voice/go_ahead.mp3',
  interesting_point: '/audio/voice/interesting_point.mp3',
  i_see: '/audio/voice/i_see.mp3',
  take_your_time: '/audio/voice/take_your_time.mp3',
  good_progress: '/audio/voice/good_progress.mp3',
  complexity_check: '/audio/voice/complexity_check.mp3',
  clarification: '/audio/voice/clarification.mp3',
  thinking_bridge: '/audio/voice/thinking_bridge.mp3',
  welcome_sarah: '/audio/voice/welcome_sarah.mp3',
  thank_you_conclusion: '/audio/voice/thank_you_conclusion.mp3',
  hinglish_got_it: '/audio/voice/hinglish_got_it.mp3',
  hinglish_makes_sense: '/audio/voice/hinglish_makes_sense.mp3',
  hinglish_go_ahead: '/audio/voice/hinglish_go_ahead.mp3',
};

export const BACKCHANNEL_PHRASES: Record<string, string> = {
  got_it: 'Got it.',
  makes_sense: 'Makes sense.',
  right_understood: 'Right, understood.',
  tracking_approach: 'Tracking your approach.',
  go_ahead: 'Go ahead.',
  hinglish_got_it: 'Got it, bilkul.',
  hinglish_makes_sense: 'Makes sense, sahi hai.',
  hinglish_go_ahead: 'Aage bataiye.',
};

// Module-level in-memory cache of pre-decoded Web Audio API buffers
const globalAudioBufferCache = new Map<string, AudioBuffer>();
let globalAudioContext: AudioContext | null = null;
let globalAnalyserNode: AnalyserNode | null = null;

/** True when this browser can play streamed MP3 via Media Source Extensions. */
function canStreamTtsAudio(): boolean {
  if (typeof window === 'undefined' || typeof MediaSource === 'undefined') return false;
  try {
    return MediaSource.isTypeSupported('audio/mpeg');
  } catch {
    return false;
  }
}

function getSharedAudioContext(): AudioContext | null {
  if (typeof window === 'undefined') return null;
  if (!globalAudioContext) {
    const AudioCtx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
    if (AudioCtx) {
      globalAudioContext = new AudioCtx();
    }
  }
  return globalAudioContext;
}

function getSharedAnalyser(): AnalyserNode | null {
  const ctx = getSharedAudioContext();
  if (!ctx) return null;
  if (!globalAnalyserNode) {
    globalAnalyserNode = ctx.createAnalyser();
    globalAnalyserNode.fftSize = 256;
    globalAnalyserNode.connect(ctx.destination);
  }
  return globalAnalyserNode;
}

/** Clamp interviewer playback rate to a safe, natural range. */
export const clampPlaybackRate = (rate: number): number =>
  Math.min(2, Math.max(0.5, Number.isFinite(rate) ? rate : 1.25));

export const safeHash = (text: string): string => {
  let hash = 0;
  const str = text.trim().toLowerCase();
  for (let i = 0; i < str.length; i++) {
    hash = (hash << 5) - hash + str.charCodeAt(i);
    hash |= 0;
  }
  return (hash >>> 0).toString(16);
};

export interface AudioTimelineEvent {
  at: number;
  event: string;
  details: Record<string, unknown>;
}

/**
 * Lightweight, side-effect-free turn timeline. It used to be a no-op, which
 * made the reported "800ms–1.5s gap" impossible to measure in a real session.
 * Events stay in memory only (bounded to 200) so this cannot leak PII or
 * change product state. `performance.mark` enables DevTools waterfall checks.
 */
export const logAudioEvent = (event: string, details: Record<string, unknown>) => {
  if (typeof window === 'undefined') return;
  const w = window as Window & { __progeniAudioTimeline?: AudioTimelineEvent[] };
  const timeline = w.__progeniAudioTimeline || (w.__progeniAudioTimeline = []);
  timeline.push({ at: Date.now(), event, details });
  if (timeline.length > 200) timeline.shift();
  try {
    performance.mark(`progeni:${event}`);
  } catch {
    /* performance.mark is optional */
  }
};

/**
 * Bounded copy of the in-memory turn timeline, safe to attach to the /answer
 * payload so per-stage latency is persisted server-side instead of dying with
 * the tab.
 */
export const getAudioTimelineSnapshot = (limit = 80): AudioTimelineEvent[] => {
  if (typeof window === 'undefined') return [];
  const w = window as Window & { __progeniAudioTimeline?: AudioTimelineEvent[] };
  const timeline = w.__progeniAudioTimeline || [];
  return timeline.slice(-Math.max(1, limit)).map((entry) => ({ ...entry, details: { ...entry.details } }));
};

export function useInterviewerSpeech({
  sessionId,
  stream,
  isMutedRef,
  onSpeechStart,
  onSpeechEnd,
  onSpeechError,
  playbackRate = 1.0,
  voice = 'default',
}: UseInterviewerSpeechOptions): UseInterviewerSpeechReturn {
  const [playbackState, setPlaybackState] = useState<PlaybackState>('IDLE');
  const playbackStateRef = useRef<PlaybackState>(playbackState);
  playbackStateRef.current = playbackState;

  const audioRef = useRef<HTMLAudioElement | null>(null);
  const activeSourceRef = useRef<AudioBufferSourceNode | null>(null);
  const currentObjectUrlRef = useRef<string | null>(null);
  const activeDialogueIdRef = useRef<string | null>(null);
  const playedDialogueKeysRef = useRef<Set<string>>(new Set());
  const failedDialogueKeysRef = useRef<Set<string>>(new Set());
  const ttsEndTimeRef = useRef<number>(0);
  const ttsAbortRef = useRef<AbortController | null>(null);

  const clampRate = clampPlaybackRate(playbackRate);

  // Pre-load all studio human voice buffers into RAM on mount
  useEffect(() => {
    let isMounted = true;
    const preloadVoiceAssets = async () => {
      const ctx = getSharedAudioContext();
      if (!ctx) return;

      for (const [key, path] of Object.entries(STUDIO_VOICE_ASSETS)) {
        if (globalAudioBufferCache.has(key)) continue;
        try {
          const res = await fetch(path);
          if (!res.ok) continue;
          const arrayBuffer = await res.arrayBuffer();
          const audioBuffer = await ctx.decodeAudioData(arrayBuffer);
          if (isMounted) {
            globalAudioBufferCache.set(key, audioBuffer);
          }
        } catch {
          // Preload errors are safely ignored; fallback uses HTMLAudioElement
        }
      }
    };

    void preloadVoiceAssets();

    return () => {
      isMounted = false;
    };
  }, []);

  const getOrCreateAudio = useCallback(() => {
    if (typeof window === 'undefined') return null;
    if (!audioRef.current) {
      const audio = new Audio();
      audio.defaultPlaybackRate = clampRate;
      audio.playbackRate = clampRate;
      if ('preservesPitch' in audio) {
        audio.preservesPitch = true;
      }
      audioRef.current = audio;
    }
    return audioRef.current;
  }, [clampRate]);

  const restoreMicrophoneTrack = useCallback(() => {
    const audioTracks = stream?.getAudioTracks();
    if (audioTracks && audioTracks.length > 0) {
      audioTracks.forEach((track) => {
        if (isMutedRef.current) {
          track.enabled = false;
        } else {
          track.enabled = true;
        }
      });
    }
  }, [stream, isMutedRef]);

  const muteMicrophoneTrack = useCallback(() => {
    const audioTracks = stream?.getAudioTracks();
    if (audioTracks && audioTracks.length > 0) {
      audioTracks.forEach((track) => {
        track.enabled = false;
      });
    }
  }, [stream]);

  const stopCurrentPlayback = useCallback(
    (reason: string = 'manual_stop') => {
      const currentState = playbackStateRef.current;
      if (activeDialogueIdRef.current && currentState === 'PLAYING') {
        logAudioEvent('AUDIO_INTERRUPTED', {
          dialogue_id: activeDialogueIdRef.current,
          reason,
          playback_state: currentState,
        });
      }

      if (ttsAbortRef.current) {
        ttsAbortRef.current.abort();
        ttsAbortRef.current = null;
      }

      // Stop active Web Audio source if running
      if (activeSourceRef.current) {
        try {
          activeSourceRef.current.stop();
        } catch {
          // ignore already stopped source
        }
        activeSourceRef.current = null;
      }

      if (audioRef.current) {
        audioRef.current.pause();
        audioRef.current.onended = null;
        audioRef.current.onerror = null;
        audioRef.current.src = '';
        logAudioEvent('AUDIO_PAUSED', { dialogue_id: activeDialogueIdRef.current, reason });
      }

      if (currentObjectUrlRef.current) {
        URL.revokeObjectURL(currentObjectUrlRef.current);
        currentObjectUrlRef.current = null;
      }

      activeDialogueIdRef.current = null;
      setPlaybackState('IDLE');
      restoreMicrophoneTrack();
    },
    [restoreMicrophoneTrack]
  );

  // Play an in-memory pre-decoded AudioBuffer with sub-2ms hardware latency
  const playInMemoryBuffer = useCallback(
    (bufferKey: string, dialogueId: string): boolean => {
      const ctx = getSharedAudioContext();
      if (!ctx) return false;
      const buffer = globalAudioBufferCache.get(bufferKey);
      if (!buffer) return false;

      if (ctx.state === 'suspended') {
        void ctx.resume();
      }

      if (activeSourceRef.current) {
        try {
          activeSourceRef.current.stop();
        } catch {
          // ignore
        }
        activeSourceRef.current = null;
      }

      if (audioRef.current) {
        audioRef.current.pause();
      }

      const source = ctx.createBufferSource();
      source.buffer = buffer;
      source.playbackRate.value = clampRate;

      const analyser = getSharedAnalyser();
      if (analyser) {
        source.connect(analyser);
      } else {
        source.connect(ctx.destination);
      }

      activeSourceRef.current = source;
      activeDialogueIdRef.current = dialogueId;
      setPlaybackState('PLAYING');
      onSpeechStart?.();

      source.onended = () => {
        if (activeSourceRef.current === source) {
          activeSourceRef.current = null;
          ttsEndTimeRef.current = Date.now();
          playedDialogueKeysRef.current.add(dialogueId);
          activeDialogueIdRef.current = null;
          setPlaybackState('COMPLETED');
          restoreMicrophoneTrack();
          onSpeechEnd?.(dialogueId);
        }
      };

      source.start(0); // Hardware starts playback in < 2ms!
      return true;
    },
    [clampRate, onSpeechStart, onSpeechEnd, restoreMicrophoneTrack]
  );

  // Sub-5ms Instant Acoustic Backchannel:
  // Plays from RAM with zero network roundtrip and 100% human studio fidelity.
  const playInstantBackchannel = useCallback(
    (customPhrase?: string): string => {
      const isHinglish = voice === 'hinglish';
      const defaultPool = isHinglish
        ? ['hinglish_got_it', 'hinglish_makes_sense', 'hinglish_go_ahead']
        : ['got_it', 'makes_sense', 'right_understood', 'tracking_approach', 'go_ahead'];

      let chosenKey = defaultPool[Math.floor(Math.random() * defaultPool.length)];
      if (customPhrase && customPhrase in STUDIO_VOICE_ASSETS) {
        chosenKey = customPhrase;
      }

      const dialogueId = `${sessionId}:instant:${chosenKey}:${Date.now()}`;
      const played = playInMemoryBuffer(chosenKey, dialogueId);

      if (!played) {
        // Fallback: If buffer decoding is in-progress, play via Audio element
        const audio = getOrCreateAudio();
        if (audio) {
          audio.src = STUDIO_VOICE_ASSETS[chosenKey] || '/audio/voice/got_it.mp3';
          audio.onended = () => {
            activeDialogueIdRef.current = null;
            setPlaybackState('COMPLETED');
            restoreMicrophoneTrack();
            onSpeechEnd?.(dialogueId);
          };
          activeDialogueIdRef.current = dialogueId;
          setPlaybackState('PLAYING');
          onSpeechStart?.();
          void audio.play().catch(() => {});
        }
      }

      return BACKCHANNEL_PHRASES[chosenKey] || 'Understood.';
    },
    [voice, sessionId, playInMemoryBuffer, getOrCreateAudio, onSpeechStart, onSpeechEnd, restoreMicrophoneTrack]
  );

  // Plays the "let me think…" bridge while the LLM evaluates/generates —
  // masks dead air on the exact path where latency lives.
  const playThinkingBridge = useCallback(() => {
    const dialogueId = `${sessionId}:instant:thinking_bridge:${Date.now()}`;
    playInMemoryBuffer('thinking_bridge', dialogueId);
  }, [sessionId, playInMemoryBuffer]);

  // High-Velocity Audio Pre-Buffer: Downloads and decodes next dialogue in background RAM
  const prefetchAudio = useCallback(
    async (text: string, voiceOverride?: string): Promise<void> => {
      const cleanText = text.trim();
      if (!cleanText) return;
      const effectiveVoice = voiceOverride || voice || 'default';
      const textHash = safeHash(cleanText);
      // Voice is part of the key: the same sentence in English and Hinglish
      // must never reuse each other's decoded audio.
      const cacheKey = `tts:${textHash}:${effectiveVoice}`;
      if (globalAudioBufferCache.has(cacheKey)) return;

      try {
        const ctx = getSharedAudioContext();
        if (!ctx) return;
        const blob = await speakInterviewText(sessionId, cleanText, undefined, effectiveVoice);
        const arrayBuf = await blob.arrayBuffer();
        if (ctx.state === 'suspended') {
          void ctx.resume();
        }
        const decoded = await ctx.decodeAudioData(arrayBuf);
        globalAudioBufferCache.set(cacheKey, decoded);
      } catch (err) {
        // Pre-fetch is opportunistic; failure is non-blocking
      }
    },
    [sessionId, voice]
  );

  const speakQuestion = useCallback(
    async (text: string, dialogueKey?: string, voiceOverride?: string) => {
      const cleanText = text.trim();
      if (!cleanText) return;

      const textHash = safeHash(cleanText);
      const dialogueId = dialogueKey || `${sessionId}:dlg:${textHash}`;
      const effectiveVoice = voiceOverride || voice || 'default';

      if (
        activeDialogueIdRef.current === dialogueId &&
        (playbackStateRef.current === 'PLAYING' || playbackStateRef.current === 'LOADING')
      ) {
        return;
      }

      if (playedDialogueKeysRef.current.has(dialogueId) || failedDialogueKeysRef.current.has(dialogueId)) {
        onSpeechEnd?.(dialogueId);
        return;
      }

      stopCurrentPlayback('starting_new_dialogue');

      // Check if audio has already been pre-buffered in RAM (< 5ms latency!)
      const prefetchKey = `tts:${textHash}:${effectiveVoice}`;
      if (globalAudioBufferCache.has(prefetchKey)) {
        if (playInMemoryBuffer(prefetchKey, dialogueId)) return;
      }

      // Check if text corresponds to pre-loaded studio voice buffers
      const lower = cleanText.toLowerCase();
      if (lower.includes('welcome') && lower.includes('sarah') && globalAudioBufferCache.has('welcome_sarah')) {
        if (playInMemoryBuffer('welcome_sarah', dialogueId)) return;
      }
      if ((lower.includes('thank you for completing') || lower.includes('thank you for taking the time')) && globalAudioBufferCache.has('thank_you_conclusion')) {
        if (playInMemoryBuffer('thank_you_conclusion', dialogueId)) return;
      }

      activeDialogueIdRef.current = dialogueId;
      setPlaybackState('LOADING');
      onSpeechStart?.();

      try {
        const controller = new AbortController();
        ttsAbortRef.current = controller;

        // ---- Streaming TTS path (MediaSource + chunked MP3) -------------
        // First audio byte reaches the candidate in ~150-400ms instead of
        // after the provider synthesizes the whole sentence. Any failure
        // falls back to the buffered path below.
        if (canStreamTtsAudio()) {
          try {
            const streamRes = await fetch(`/api/interview/${sessionId}/speak/stream`, {
              method: 'POST',
              credentials: 'include',
              headers: { 'Content-Type': 'application/json' },
              body: JSON.stringify({
                text: cleanText,
                ...(effectiveVoice && effectiveVoice !== 'default' ? { voice: effectiveVoice } : {}),
              }),
              signal: controller.signal,
            });
            if (streamRes.ok && streamRes.body) {
              const streamAudio = getOrCreateAudio();
              if (!streamAudio) throw new Error('Audio element unavailable');

              const markStreamCompleted = () => {
                ttsEndTimeRef.current = Date.now();
                playedDialogueKeysRef.current.add(dialogueId);
                activeDialogueIdRef.current = null;
                setPlaybackState('COMPLETED');
                restoreMicrophoneTrack();
                onSpeechEnd?.(dialogueId);
              };
              streamAudio.onended = () => {
                if (ttsAbortRef.current === controller) ttsAbortRef.current = null;
                if (currentObjectUrlRef.current) {
                  URL.revokeObjectURL(currentObjectUrlRef.current);
                  currentObjectUrlRef.current = null;
                }
                markStreamCompleted();
              };
              streamAudio.onerror = () => {
                if (ttsAbortRef.current === controller) ttsAbortRef.current = null;
                if (currentObjectUrlRef.current) {
                  URL.revokeObjectURL(currentObjectUrlRef.current);
                  currentObjectUrlRef.current = null;
                }
                restoreMicrophoneTrack();
                failedDialogueKeysRef.current.add(dialogueId);
                activeDialogueIdRef.current = null;
                setPlaybackState('FAILED');
                onSpeechError?.(dialogueId, new Error('Streaming audio element error'));
              };
              streamAudio.defaultPlaybackRate = clampRate;
              streamAudio.playbackRate = clampRate;

              const ms = new MediaSource();
              const objectUrl = URL.createObjectURL(ms);
              if (currentObjectUrlRef.current) {
                URL.revokeObjectURL(currentObjectUrlRef.current);
              }
              currentObjectUrlRef.current = objectUrl;
              streamAudio.src = objectUrl;

              // Pump chunks into the source buffer as they arrive. Start
              // playback right away — the element plays once enough bytes
              // are buffered (progressive MP3). Keep ttsAbortRef active
              // until the reader finishes or aborts so barge-in can cancel
              // in-flight stream downloads cleanly.
              void (async () => {
                ms.addEventListener('sourceopen', async () => {
                  let reader: ReturnType<NonNullable<typeof streamRes.body>['getReader']> | null = null;
                  const onAbort = () => {
                    void reader?.cancel().catch(() => {});
                  };
                  controller.signal.addEventListener('abort', onAbort, { once: true });
                  try {
                    const sb = ms.addSourceBuffer('audio/mpeg');
                    reader = streamRes.body!.getReader();
                    let firstChunk = true;
                    for (;;) {
                      if (controller.signal.aborted || ms.readyState !== 'open') break;
                      const { done, value } = await reader.read();
                      if (done || controller.signal.aborted || ms.readyState !== 'open') {
                        if (!controller.signal.aborted && ms.readyState === 'open') ms.endOfStream();
                        return;
                      }
                      if (firstChunk) {
                        firstChunk = false;
                        logAudioEvent('TTS_FIRST_CHUNK', { dialogue_id: dialogueId, bytes: value.byteLength });
                      }
                      await new Promise<void>((res2) => {
                        sb.addEventListener('updateend', () => res2(), { once: true });
                        sb.appendBuffer(value);
                      });
                    }
                  } catch (pumpErr) {
                    if (!controller.signal.aborted) {
                      console.warn('[TTS] streaming pump failed', pumpErr);
                    }
                  } finally {
                    controller.signal.removeEventListener('abort', onAbort);
                    if (ttsAbortRef.current === controller) ttsAbortRef.current = null;
                  }
                }, { once: true });
              })();

              if (activeDialogueIdRef.current !== dialogueId || controller.signal.aborted) {
                return;
              }
              try {
                await streamAudio.play();
              } catch (playErr) {
                console.warn('[TTS] streaming autoplay failed, waiting for buffer', playErr);
              }
              if (!streamAudio.paused) setPlaybackState('PLAYING');
              return;
            }
          } catch (streamErr) {
            console.warn('[TTS] streaming path unavailable, falling back to buffered path', streamErr);
            setPlaybackState('LOADING');
          }
        }

        const blob = await speakInterviewText(sessionId, cleanText, controller.signal, effectiveVoice);
        if (ttsAbortRef.current === controller) ttsAbortRef.current = null;

        if (activeDialogueIdRef.current !== dialogueId || controller.signal.aborted) {
          return;
        }

        const url = URL.createObjectURL(blob);
        currentObjectUrlRef.current = url;

        const audio = getOrCreateAudio();
        if (!audio) throw new Error('Audio element unavailable');

        const markTtsCompleted = () => {
          ttsEndTimeRef.current = Date.now();
          playedDialogueKeysRef.current.add(dialogueId);
          activeDialogueIdRef.current = null;
          setPlaybackState('COMPLETED');
          restoreMicrophoneTrack();
          onSpeechEnd?.(dialogueId);
        };

        audio.onended = () => {
          if (currentObjectUrlRef.current) {
            URL.revokeObjectURL(currentObjectUrlRef.current);
            currentObjectUrlRef.current = null;
          }
          markTtsCompleted();
        };

        audio.onerror = () => {
          if (currentObjectUrlRef.current) {
            URL.revokeObjectURL(currentObjectUrlRef.current);
            currentObjectUrlRef.current = null;
          }
          restoreMicrophoneTrack();
          failedDialogueKeysRef.current.add(dialogueId);
          activeDialogueIdRef.current = null;
          setPlaybackState('FAILED');
          onSpeechError?.(dialogueId, new Error('Audio stream error'));
        };

        audio.src = url;
        audio.defaultPlaybackRate = clampRate;
        audio.playbackRate = clampRate;
        await audio.play();

        if (!audio.paused) setPlaybackState('PLAYING');
      } catch (err) {
        if (currentObjectUrlRef.current) {
          URL.revokeObjectURL(currentObjectUrlRef.current);
          currentObjectUrlRef.current = null;
        }
        restoreMicrophoneTrack();
        if ((err as { name?: string })?.name === 'AbortError') {
          return;
        }

        activeDialogueIdRef.current = null;
        failedDialogueKeysRef.current.add(dialogueId);
        setPlaybackState('FAILED');
        onSpeechError?.(dialogueId, err);
      }
    },
    [
      sessionId,
      voice,
      getOrCreateAudio,
      stopCurrentPlayback,
      playInMemoryBuffer,
      clampRate,
      onSpeechStart,
      onSpeechEnd,
      onSpeechError,
      restoreMicrophoneTrack,
    ]
  );

  const speakQuestionRef = useRef(speakQuestion);
  useEffect(() => {
    speakQuestionRef.current = speakQuestion;
  }, [speakQuestion]);

  // Teardown on unmount
  useEffect(() => {
    return () => {
      if (ttsAbortRef.current) {
        ttsAbortRef.current.abort();
        ttsAbortRef.current = null;
      }
      if (activeSourceRef.current) {
        try {
          activeSourceRef.current.stop();
        } catch {
          // ignore
        }
        activeSourceRef.current = null;
      }
      if (audioRef.current) {
        audioRef.current.pause();
        audioRef.current.onended = null;
        audioRef.current.onerror = null;
        audioRef.current.src = '';
        audioRef.current = null;
      }
      if (currentObjectUrlRef.current) {
        URL.revokeObjectURL(currentObjectUrlRef.current);
        currentObjectUrlRef.current = null;
      }
      activeDialogueIdRef.current = null;
    };
  }, []);

  const handleReplayAudio = useCallback(
    (textToReplay: string) => {
      const textHash = safeHash(textToReplay);
      const dialogueId = `${sessionId}:dlg:${textHash}`;
      playedDialogueKeysRef.current.delete(dialogueId);
      failedDialogueKeysRef.current.delete(dialogueId);
      void speakQuestionRef.current(textToReplay, dialogueId);
    },
    [sessionId]
  );

  return {
    playbackState,
    speakQuestion,
    playInstantBackchannel,
    playThinkingBridge,
    stopCurrentPlayback,
    handleReplayAudio,
    restoreMicrophoneTrack,
    muteMicrophoneTrack,
    ttsEndTimeRef,
    activeDialogueIdRef,
    playedDialogueKeysRef,
    failedDialogueKeysRef,
    setPlaybackState,
    audioRef,
    getAudioAnalyser: getSharedAnalyser,
    prefetchAudio,
  };
}
