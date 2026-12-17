'use client';

/**
 * Realtime-agent practice room (Phase 4).
 *
 * Enabled per session by the `voice_agent` flag on the interview contract
 * (practice only). It replaces the legacy Start/Submit loop with a continuous
 * WebSocket voice loop; the legacy room at ``../room`` stays intact and is the
 * fallback when the flag is off or the socket cannot start.
 */

import { useCallback, useEffect, useRef, useState, type CSSProperties } from 'react';
import { useParams, useRouter } from 'next/navigation';

import { getInterviewState, type InterviewContract } from '@/lib/api';
import { useAgentSocket } from '@/lib/interview/hooks/useAgentSocket';
import { useInterviewProctoring } from '@/lib/interview/hooks/useInterviewProctoring';
import { shouldRetryStaleTurn } from '@/lib/interview/staleTurnRetry';
import { isLastTurn } from '@/lib/interview/turnPlan';

const card: CSSProperties = {
  border: '1px solid #d0d5dd',
  borderRadius: 12,
  padding: 16,
  marginBottom: 12,
};
const primary: CSSProperties = {
  padding: '10px 18px',
  borderRadius: 8,
  border: '1px solid #344054',
  background: '#101828',
  color: '#fff',
  cursor: 'pointer',
  marginRight: 8,
};

export default function AgentPracticeRoomPage() {
  const params = useParams();
  const router = useRouter();
  const sessionId = (params?.id as string) || '';

  const [contract, setContract] = useState<InterviewContract | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [micActive, setMicActive] = useState(false);
  const [stream, setStream] = useState<MediaStream | null>(null);
  const startedTurnRef = useRef<string | null>(null);
  const staleRetriesRef = useRef<number>(0);
  const lastMetricsRef = useRef<unknown>(null);

  const {
    status,
    stats,
    agentError,
    transcript,
    agentState,
    turnMetrics,
    connect,
    disconnect,
    startTurn,
    sendMemory,
    sendProctoring,
  } = useAgentSocket(sessionId || null);

  const { proctoringAlertBanner } = useInterviewProctoring({
    sessionId,
    stream,
    isInterviewActive: micActive,
    onEvent: sendProctoring,
  });

  const loadState = useCallback(async () => {
    if (!sessionId) return;
    try {
      const state = await getInterviewState(sessionId);
      if (state.state === 'COMPLETED' || state.status === 'completed' || state.finished) {
        router.replace(`/candidate/interview/${sessionId}/report`);
        return;
      }
      setContract(state as unknown as InterviewContract);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load the interview state.');
    }
  }, [router, sessionId]);

  useEffect(() => {
    void loadState();
  }, [loadState]);

  // The flag is server-authoritative: if the room was opened directly without
  // the rollout, go back to the legacy room instead of running the agent.
  useEffect(() => {
    if (!contract || !sessionId) return;
    // The legacy room is fallback-only; when it is retired the agent room
    // stays open even if the rollout flag is off (and surfaces its own error).
    if (contract.voice_agent !== true && contract.legacy_room_enabled !== false) {
      router.replace(`/candidate/interview/${sessionId}/room`);
    }
  }, [contract, router, sessionId]);

  // Start exactly one agent turn per question once the socket is connected.
  useEffect(() => {
    if (status !== 'connected' || !contract?.question_id || !contract.question) return;
    // The contract is the durable memory: after a reconnect (or a fresh page
    // load) the agent must know what was already asked and answered.
    const history = Array.isArray(
      (contract as { history?: Array<{ question?: string; answer?: string }> }).history,
    )
      ? ((contract as { history?: Array<{ question?: string; answer?: string }> }).history ?? [])
      : [];
    const recentTurns = history
      .slice(-3)
      .map((turn) => ({ question: turn.question ?? '', answer: turn.answer ?? '' }))
      .filter((turn) => turn.question && turn.answer);
    const askedQuestions = history
      .map((turn) => turn.question ?? '')
      .filter(Boolean)
      .slice(-6);
    const memory = {
      language: (contract as { language?: string }).language ?? 'en',
      recent_turns: recentTurns,
      asked_questions: askedQuestions,
    };
    // Always hydrate: on a reconnect the turn may already be running, so
    // startTurn is skipped but the agent still needs its memory back.
    sendMemory(memory);
    const key = `${contract.turn_index ?? 0}:${contract.question_id}`;
    if (startedTurnRef.current === key) return;
    const started = startTurn(contract.question_id, contract.question, {
      job_title: (contract as { job_title?: string }).job_title,
      candidate_name: (contract as { candidate_name?: string }).candidate_name,
      // The agent uses this to end the interview on the final turn instead of
      // repeating the last question until the session time cap.
      is_last_turn: isLastTurn(contract.turn_index, contract.total_turns),
      ...memory,
    });
    if (started) startedTurnRef.current = key;
  }, [status, contract, startTurn, sendMemory]);

  // QUESTION_STALE means the server advanced between renders: refetch the
  // contract, then the start-turn effect re-sends start_turn with the new id.
  // Capped so a permanently stale server cannot loop the client forever.
  useEffect(() => {
    if (!shouldRetryStaleTurn(agentError?.code, staleRetriesRef.current)) return;
    staleRetriesRef.current += 1;
    startedTurnRef.current = null;
    void loadState();
  }, [agentError, loadState]);

  // A new contract (turn/question) resets the retry budget.
  useEffect(() => {
    staleRetriesRef.current = 0;
  }, [contract?.question_id, contract?.turn_index]);

  // A completed turn means the server advanced: refresh the contract.
  useEffect(() => {
    if (!turnMetrics || turnMetrics === lastMetricsRef.current) return;
    lastMetricsRef.current = turnMetrics;
    void loadState();
  }, [turnMetrics, loadState]);

  const handleStart = useCallback(async () => {
    setError(null);
    try {
      const media = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
      });
      setStream(media);
      setMicActive(true);
      await connect(media);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not open the microphone.');
    }
  }, [connect]);

  const handleStop = useCallback(async () => {
    await disconnect();
    stream?.getTracks().forEach((track) => track.stop());
    setStream(null);
    setMicActive(false);
  }, [disconnect, stream]);

  return (
    <main style={{ maxWidth: 820, margin: '40px auto', padding: 24, fontFamily: 'system-ui, sans-serif' }}>
      <h1 style={{ fontSize: 22, marginBottom: 4 }}>Practice Interview</h1>
      <p style={{ color: '#475467', marginBottom: 20 }}>
        Speak naturally. The interviewer listens, responds, and moves on when you finish.
      </p>

      <div style={card}>
        <div style={{ fontSize: 12, fontWeight: 700, color: '#667085', marginBottom: 6 }}>
          QUESTION {(contract?.turn_index ?? 1)} of {contract?.total_turns ?? '?'}
        </div>
        <div style={{ fontSize: 18, lineHeight: 1.5 }}>
          {contract?.question || 'Loading the next question...'}
        </div>
      </div>

      <div style={card}>
        <div><strong>Connection:</strong> {status}</div>
        <div><strong>Agent state:</strong> {agentState}</div>
        <div><strong>You said (final):</strong> {transcript.final || '—'}</div>
        <div><strong>Hearing (partial):</strong> {transcript.partial || '—'}</div>
        <div style={{ fontSize: 13, color: '#475467', marginTop: 8 }}>
          sent {stats.framesSent} · received {stats.framesReceived} · played {stats.framesPlayed} · ack {stats.lastAck}
          {' '}· duplicates {stats.duplicates} · gaps {stats.gaps} · underruns {stats.underruns}
        </div>
        {turnMetrics ? (
          <pre style={{ fontSize: 12, background: '#f9fafb', padding: 8, borderRadius: 6, marginTop: 8 }}>
            {JSON.stringify(turnMetrics, null, 2)}
          </pre>
        ) : null}
      </div>

      {(error || status === 'error') && (
        <div style={{ ...card, borderColor: '#fda29b', color: '#b42318' }}>{error || 'Audio session error.'}</div>
      )}

      {proctoringAlertBanner && (
        <div style={{ ...card, borderColor: '#fedf89', color: '#93370d' }}>{proctoringAlertBanner}</div>
      )}

      <div style={{ marginTop: 8 }}>
        {micActive ? (
          <button style={primary} onClick={() => void handleStop()}>Stop microphone</button>
        ) : (
          <button style={primary} onClick={() => void handleStart()}>Start microphone</button>
        )}
        {contract?.legacy_room_enabled !== false && (
          <button
            style={{ ...primary, background: '#fff', color: '#101828' }}
            onClick={() => router.push(`/candidate/interview/${sessionId}/room`)}
          >
            Use legacy room
          </button>
        )}
      </div>
    </main>
  );
}
