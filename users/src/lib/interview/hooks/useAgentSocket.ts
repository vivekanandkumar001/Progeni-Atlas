'use client';

/**
 * Realtime agent audio socket for the interview room.
 *
 * Responsibilities:
 *   - fetch a short-lived, single-use audio token from Flask,
 *   - open `/ws/interview/{id}` directly against the agent origin,
 *   - capture mic frames via AudioWorklet, send PCM16 20 ms frames,
 *   - feed inbound agent audio through a jitter buffer and play it,
 *   - reconnect with a resume token + last ack (session resume),
 *   - expose counters for the dev harness and the room UI.
 *
 * The production room switches to this hook behind a feature flag in Phase 4;
 * the Phase 2 harness at /dev/agent-test exercises it end to end.
 */

import { useCallback, useEffect, useRef, useState } from 'react';

import { apiFetch } from '@/lib/api';
import {
  AGENT_KIND_AUDIO_IN,
  AGENT_KIND_AUDIO_OUT,
  decodeAudioFrame,
  encodeAudioFrame,
} from '@/lib/interview/audio/agentFrames';
import { JitterBuffer } from '@/lib/interview/audio/jitterBuffer';
import { startPcmCapture, type PcmCaptureHandle } from '@/lib/interview/audio/pcmCapture';
import { pickResumeAck } from '@/lib/interview/agentResume';
import { alignMicSeq } from '@/lib/interview/micSeq';
import {
  isExperienceSnapshot,
  type ExperienceSnapshot,
} from '@/lib/interview/experience';

export type AgentSocketStatus = 'idle' | 'connecting' | 'connected' | 'reconnecting' | 'error';

export interface AgentError {
  code: string;
  retryable: boolean;
  message: string;
}

export interface AgentSocketStats {
  framesSent: number;
  framesReceived: number;
  framesPlayed: number;
  duplicates: number;
  gaps: number;
  underruns: number;
  lastAck: number;
}

export interface AgentToken {
  token: string;
  ws_url: string;
}

export interface UseAgentSocketOptions {
  /** Override token acquisition (dev harness / tests). */
  getToken?: (sessionId: string) => Promise<AgentToken>;
}

const INITIAL_STATS: AgentSocketStats = {
  framesSent: 0,
  framesReceived: 0,
  framesPlayed: 0,
  duplicates: 0,
  gaps: 0,
  underruns: 0,
  lastAck: 0,
};

const RESUME_PREFIX = 'progeni_agent_resume_';
// Inbound seq-window ack and playback ack are different sequence spaces.
const INBOUND_ACK_PREFIX = 'progeni_agent_inbound_ack_';
const PLAYBACK_ACK_PREFIX = 'progeni_agent_playback_ack_';
const MIC_SEQ_PREFIX = 'progeni_agent_mic_seq_';

function readStorage(key: string): string | null {
  try {
    return window.sessionStorage.getItem(key);
  } catch {
    return null;
  }
}

function writeStorage(key: string, value: string): void {
  try {
    window.sessionStorage.setItem(key, value);
  } catch {
    /* storage can be disabled */
  }
}

async function defaultGetToken(sessionId: string): Promise<AgentToken> {
  const res = await apiFetch(`/api/interview/${sessionId}/audio-token`, { method: 'POST' });
  if (!res.ok) throw new Error(`audio token request failed: HTTP ${res.status}`);
  const data = await res.json();
  if (!data?.token || !data?.ws_url) throw new Error('audio token response is incomplete');
  return { token: data.token, ws_url: data.ws_url };
}

function buildSocketUrl(wsUrl: string, sessionId: string, token: string): string {
  const normalized = wsUrl.startsWith('ws') ? wsUrl : wsUrl.replace(/^http/, 'ws');
  const url = new URL(`${normalized.replace(/\/+$/, '')}/ws/interview/${sessionId}`);
  url.searchParams.set('token', token);
  return url.toString();
}

export function useAgentSocket(sessionId: string | null, options: UseAgentSocketOptions = {}) {
  const [status, setStatus] = useState<AgentSocketStatus>('idle');
  const [stats, setStats] = useState<AgentSocketStats>(INITIAL_STATS);
  const [error, setError] = useState<string | null>(null);
  const [agentError, setAgentError] = useState<AgentError | null>(null);
  const [transcript, setTranscript] = useState<{ partial: string; final: string }>({ partial: '', final: '' });
  const [agentState, setAgentState] = useState<string>('IDLE');
  const [turnMetrics, setTurnMetrics] = useState<Record<string, unknown> | null>(null);
  const [wrapupNotice, setWrapupNotice] = useState<string | null>(null);
  const [budgetNotice, setBudgetNotice] = useState<string | null>(null);
  const [sessionTerminated, setSessionTerminated] = useState<boolean>(false);
  // One gate for the whole interviewer: voice + media + proctoring + sandbox.
  const [experienceGate, setExperienceGate] = useState<ExperienceSnapshot | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const captureRef = useRef<PcmCaptureHandle | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const playbackCtxRef = useRef<AudioContext | null>(null);
  const scheduledSourcesRef = useRef<AudioBufferSourceNode[]>([]);
  const jitterRef = useRef(new JitterBuffer());
  const drainTimerRef = useRef<number | null>(null);
  const nextPlayTimeRef = useRef(0);
  const seqRef = useRef(0);
  const lastPlayedSeqRef = useRef(-1);
  const lastSentPlaybackAckRef = useRef(-1);
  const lastPlaybackAckAtRef = useRef(0);
  const countersRef = useRef<AgentSocketStats>({ ...INITIAL_STATS });
  const reconnectAttemptsRef = useRef(0);
  const reconnectTimerRef = useRef<number | null>(null);
  const intentionalRef = useRef(false);
  const connectRef = useRef<((stream: MediaStream) => Promise<void>) | null>(null);
  const getTokenRef = useRef(options.getToken ?? defaultGetToken);
  getTokenRef.current = options.getToken ?? defaultGetToken;

  const publishStats = useCallback(() => {
    setStats({ ...countersRef.current });
  }, []);

  const ensurePlaybackContext = useCallback((): AudioContext | null => {
    if (typeof window === 'undefined') return null;
    if (!playbackCtxRef.current) {
      const Ctor = window.AudioContext
        || (window as Window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!Ctor) return null;
      playbackCtxRef.current = new Ctor({ latencyHint: 'interactive' });
    }
    if (playbackCtxRef.current.state === 'suspended') void playbackCtxRef.current.resume();
    return playbackCtxRef.current;
  }, []);

  const scheduleFrame = useCallback((pcm: Int16Array) => {
    const ctx = ensurePlaybackContext();
    if (!ctx) return;
    const buffer = ctx.createBuffer(1, pcm.length, 16_000);
    const data = buffer.getChannelData(0);
    for (let i = 0; i < pcm.length; i += 1) data[i] = pcm[i] / 0x8000;
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(ctx.destination);
    scheduledSourcesRef.current.push(source);
    source.onended = () => {
      scheduledSourcesRef.current = scheduledSourcesRef.current.filter((item) => item !== source);
    };
    const at = Math.max(ctx.currentTime + 0.02, nextPlayTimeRef.current);
    source.start(at);
    nextPlayTimeRef.current = at + buffer.duration;
  }, [ensurePlaybackContext]);

  const flushPlayback = useCallback(() => {
    jitterRef.current.flush();
    for (const source of scheduledSourcesRef.current) {
      try { source.stop(); } catch { /* already stopped */ }
    }
    scheduledSourcesRef.current = [];
    nextPlayTimeRef.current = 0;
  }, []);

  const startDrainLoop = useCallback(() => {
    if (drainTimerRef.current !== null) return;
    let ticks = 0;
    drainTimerRef.current = window.setInterval(() => {
      const now = performance.now();
      for (;;) {
        const frame = jitterRef.current.pull(now);
        if (!frame) break;
        scheduleFrame(frame.pcm);
        lastPlayedSeqRef.current = frame.seq;
      }
      const jitter = jitterRef.current.stats();
      countersRef.current.framesPlayed = jitter.played;
      countersRef.current.duplicates = jitter.duplicates;
      countersRef.current.gaps = jitter.gaps;
      countersRef.current.underruns = jitter.underruns;

      const ws = wsRef.current;
      const ackDue = Date.now() - lastPlaybackAckAtRef.current > 200
        && lastPlayedSeqRef.current > lastSentPlaybackAckRef.current
        && ws && ws.readyState === WebSocket.OPEN;
      if (ackDue) {
        ws.send(JSON.stringify({
          type: 'playback_ack',
          utterance_id: 0,
          seq: lastPlayedSeqRef.current,
        }));
        lastSentPlaybackAckRef.current = lastPlayedSeqRef.current;
        lastPlaybackAckAtRef.current = Date.now();
        writeStorage(`${PLAYBACK_ACK_PREFIX}${sessionId}`, String(lastPlayedSeqRef.current));
      }
      ticks += 1;
      if (ticks % 10 === 0) publishStats();
    }, 50);
  }, [publishStats, scheduleFrame, sessionId]);

  const stopLoops = useCallback(() => {
    if (drainTimerRef.current !== null) {
      window.clearInterval(drainTimerRef.current);
      drainTimerRef.current = null;
    }
    if (reconnectTimerRef.current !== null) {
      window.clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
  }, []);

  const connect = useCallback(async (stream: MediaStream) => {
    if (!sessionId) {
      setError('No interview session selected.');
      return;
    }
    intentionalRef.current = false;
    streamRef.current = stream;
    setStatus('connecting');
    setError(null);
    ensurePlaybackContext();
    // A refreshed client continues from the persisted mic seq; hello_ack will
    // then align it to the server's authoritative next_expected.
    const storedMicSeq = Number(readStorage(`${MIC_SEQ_PREFIX}${sessionId}`) ?? 0);
    seqRef.current = alignMicSeq({ storedSeq: storedMicSeq, currentSeq: seqRef.current });
    try {
      const { token, ws_url } = await getTokenRef.current(sessionId);
      const resume = readStorage(`${RESUME_PREFIX}${sessionId}`);
      const lastAck = pickResumeAck({
        playbackAck: Number(readStorage(`${PLAYBACK_ACK_PREFIX}${sessionId}`) ?? NaN),
        inboundAck: Number(readStorage(`${INBOUND_ACK_PREFIX}${sessionId}`) ?? NaN),
      });
      const socketUrl = new URL(buildSocketUrl(ws_url, sessionId, token));
      if (resume) socketUrl.searchParams.set('resume', resume);
      socketUrl.searchParams.set('last_ack', String(Number.isFinite(lastAck) ? lastAck : 0));

      const ws = new WebSocket(socketUrl.toString());
      ws.binaryType = 'arraybuffer';
      wsRef.current = ws;
      let opened = false;

      ws.onopen = async () => {
        opened = true;
        reconnectAttemptsRef.current = 0;
        try {
          captureRef.current = await startPcmCapture(stream, {
            onFrame: (pcm) => {
              const active = wsRef.current;
              if (!active || active.readyState !== WebSocket.OPEN) return;
              active.send(encodeAudioFrame(AGENT_KIND_AUDIO_IN, seqRef.current, pcm));
              seqRef.current += 1;
              if (seqRef.current % 25 === 0) {
                writeStorage(`${MIC_SEQ_PREFIX}${sessionId}`, String(seqRef.current));
              }
              countersRef.current.framesSent += 1;
            },
            onError: (err) => setError(err.message),
          });
          setStatus('connected');
          startDrainLoop();
        } catch (err) {
          setError(err instanceof Error ? err.message : 'Microphone capture failed');
          ws.close();
        }
      };

      ws.onmessage = (event: MessageEvent) => {
        if (typeof event.data === 'string') {
          let message: Record<string, unknown>;
          try {
            message = JSON.parse(event.data);
          } catch {
            return;
          }
          switch (message.type) {
            case 'hello_ack': {
              setStatus('connected');
              const nextExpected = Number(message.next_expected);
              if (Number.isFinite(nextExpected) && nextExpected >= 0) {
                seqRef.current = alignMicSeq({
                  serverNextExpected: nextExpected,
                  currentSeq: seqRef.current,
                });
                writeStorage(`${MIC_SEQ_PREFIX}${sessionId}`, String(seqRef.current));
              }
              break;
            }
            case 'resume_token':
              if (typeof message.resume_token === 'string') {
                writeStorage(`${RESUME_PREFIX}${sessionId}`, message.resume_token);
              }
              break;
            case 'ack':
              countersRef.current.lastAck = Number(message.seq ?? 0);
              writeStorage(`${INBOUND_ACK_PREFIX}${sessionId}`, String(message.seq ?? 0));
              break;
            case 'audio_replay':
              if (Number(message.lost ?? 0) > 0) {
                setError('Some interviewer audio could not be replayed after reconnecting.');
              }
              break;
            case 'partial_transcript':
              setTranscript((prev) => ({ ...prev, partial: String(message.text ?? '') }));
              break;
            case 'final_transcript':
              setTranscript({ partial: '', final: String(message.text ?? '') });
              break;
            case 'state':
              setAgentState(String(message.state ?? 'IDLE'));
              break;
            case 'turn_complete':
              setTurnMetrics(
                message.metrics && typeof message.metrics === 'object'
                  ? (message.metrics as Record<string, unknown>)
                  : null,
              );
              break;
            case 'experience_gate':
              if (isExperienceSnapshot(message.experience)) {
                setExperienceGate(message.experience);
              }
              break;
            case 'cancel_audio':
              flushPlayback();
              break;
            case 'session_wrapup':
              setWrapupNotice(
                String(message.message ?? '10-minute session wrap-up reached. Please finish your final thought.'),
              );
              break;
            case 'budget_capped':
              setBudgetNotice('Session cost guard engaged — continuing on zero-cost voice fallback.');
              break;
            case 'session_terminated':
              setSessionTerminated(true);
              intentionalRef.current = true;
              break;
            case 'ping':
              ws.send(JSON.stringify({ type: 'pong', ts_ms: message.ts_ms ?? Date.now() }));
              break;
            case 'error': {
              // Prefer the server's candidate-safe text; never render raw provider errors.
              const code = String(message.code ?? 'ERROR');
              const detail = message.user_message ?? message.message;
              setError(detail ? `${code}: ${String(detail)}` : code);
              setAgentError({
                code,
                retryable: Boolean(message.retryable),
                message: detail ? String(detail) : '',
              });
              break;
            }
            default:
              break;
          }
          return;
        }
        const frame = decodeAudioFrame(event.data as ArrayBuffer);
        if (!frame || frame.kind !== AGENT_KIND_AUDIO_OUT) return;
        countersRef.current.framesReceived += 1;
        jitterRef.current.push({ seq: frame.seq, pcm: frame.pcm }, performance.now());
      };

      ws.onerror = () => {
        setError('Audio socket error.');
      };

      ws.onclose = (event) => {
        wsRef.current = null;
        void captureRef.current?.stop();
        captureRef.current = null;
        // A rejected resume token fails the handshake before accept, so the
        // browser only sees code 1006 - not the server's 4002. Any attempt
        // that never opened therefore retries without the stored resume token;
        // otherwise every retry fails forever after an agent restart.
        if (!opened || event.code === 4002) {
          writeStorage(`${RESUME_PREFIX}${sessionId}`, '');
          writeStorage(`${PLAYBACK_ACK_PREFIX}${sessionId}`, '');
          writeStorage(`${INBOUND_ACK_PREFIX}${sessionId}`, '');
        }
        if (intentionalRef.current) {
          setStatus('idle');
          return;
        }
        setStatus('reconnecting');
        const attempt = reconnectAttemptsRef.current;
        reconnectAttemptsRef.current = attempt + 1;
        const delay = Math.min(5000, 500 * 2 ** attempt);
        reconnectTimerRef.current = window.setTimeout(() => {
          if (streamRef.current) void connectRef.current?.(streamRef.current);
        }, delay);
      };
    } catch (err) {
      setStatus('error');
      setError(err instanceof Error ? err.message : 'Could not start the audio session');
    }
  }, [ensurePlaybackContext, flushPlayback, sessionId, startDrainLoop]);

  useEffect(() => {
    connectRef.current = connect;
  }, [connect]);

  const disconnect = useCallback(async () => {    intentionalRef.current = true;
    stopLoops();
    await captureRef.current?.stop();
    captureRef.current = null;
    const ws = wsRef.current;
    wsRef.current = null;
    if (ws) {
      ws.onclose = null;
      ws.onmessage = null;
      ws.onerror = null;
      ws.close();
    }
    streamRef.current = null;
    flushPlayback();
    if (playbackCtxRef.current) {
      void playbackCtxRef.current.close().catch(() => {});
      playbackCtxRef.current = null;
    }
    lastPlayedSeqRef.current = -1;
    lastSentPlaybackAckRef.current = -1;
    setStatus('idle');
    publishStats();
  }, [flushPlayback, publishStats, stopLoops]);

  const startTurn = useCallback((questionId: string, question: string, context: Record<string, unknown> = {}) => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return false;
    ws.send(JSON.stringify({ type: 'start_turn', question_id: questionId, question, context }));
    return true;
  }, []);

  const sendMemory = useCallback((memory: Record<string, unknown>) => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return false;
    ws.send(JSON.stringify({ type: 'memory', memory }));
    return true;
  }, []);

  const sendProctoring = useCallback((eventType: string, detail = '') => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) return false;
    ws.send(JSON.stringify({
      type: 'proctoring_event',
      event_type: eventType,
      detail,
      ts_ms: Date.now(),
    }));
    return true;
  }, []);

  useEffect(() => () => {
    intentionalRef.current = true;
    stopLoops();
    void captureRef.current?.stop();
    const ws = wsRef.current;
    if (ws) {
      ws.onclose = null;
      ws.onmessage = null;
      ws.close();
    }
    flushPlayback();
    if (playbackCtxRef.current) {
      void playbackCtxRef.current.close().catch(() => {});
      playbackCtxRef.current = null;
    }
  }, [flushPlayback, stopLoops]);

  // Persist the mic seq on page hide so a refresh continues the sequence.
  useEffect(() => {
    if (!sessionId) return;
    const persist = () => writeStorage(`${MIC_SEQ_PREFIX}${sessionId}`, String(seqRef.current));
    window.addEventListener('pagehide', persist);
    return () => window.removeEventListener('pagehide', persist);
  }, [sessionId]);

  return {
    status,
    stats,
    error,
    agentError,
    transcript,
    agentState,
    turnMetrics,
    wrapupNotice,
    budgetNotice,
    sessionTerminated,
    experienceGate,
    connect,
    disconnect,
    startTurn,
    sendMemory,
    sendProctoring,
  };
}
