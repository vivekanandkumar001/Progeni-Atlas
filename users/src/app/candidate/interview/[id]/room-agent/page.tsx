'use client';

/**
 * Canonical Realtime Interview Room (/room-agent).
 *
 * Uses the FastAPI WebSocket voice loop (`agent_runtime`) paired with:
 *   - `MediaSourceProvider` (local camera/mic LiveKit stream in `interview-${sessionId}`)
 *   - `CodeEditorPane` (Judge0 sandbox execution)
 *   - `ArchitectureWhiteboardPane` (AI architecture critique)
 *   - `useInterviewSessionRecorder` (presigned R2/S3 recording finalization)
 *   - `finishInterviewSession` (triggers `settle_interview_billing_completion`)
 */

import dynamic from 'next/dynamic';
import { Fragment, useCallback, useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import { AlertTriangle, Clock, Code2, Layers, MessageSquare, Mic, MicOff, PhoneCall, PhoneOff, ShieldCheck, Video, VideoOff } from 'lucide-react';

import { AIAvatarViewport } from '@/components/interview/AIAvatarViewport';
import { CandidateVideoPreview } from '@/components/interview/CandidateVideoPreview';
import { ConcludingOverlay } from '@/components/interview/ConcludingOverlay';
import { SessionExitModal } from '@/components/interview/SessionExitModal';
import {
  finishInterviewSession,
  getInterviewState,
  type InterviewContract,
} from '@/lib/api';
import { useAgentSocket } from '@/lib/interview/hooks/useAgentSocket';
import { describeExperienceGate } from '@/lib/interview/experience';
import { useInterviewProctoring } from '@/lib/interview/hooks/useInterviewProctoring';
import { useInterviewSessionRecorder } from '@/lib/interview/hooks/useInterviewSessionRecorder';
import { MediaSourceProvider, useMediaSource } from '@/lib/interview/media/MediaSourceProvider';
import { shouldRetryStaleTurn } from '@/lib/interview/staleTurnRetry';
import { isLastTurn } from '@/lib/interview/turnPlan';

const CodeEditorPane = dynamic(
  () => import('@/components/interview/CodeEditorPane').then((m) => m.CodeEditorPane),
  { ssr: false },
);
const ArchitectureWhiteboardPane = dynamic(
  () => import('@/components/interview/ArchitectureWhiteboardPane').then((m) => m.ArchitectureWhiteboardPane),
  { ssr: false },
);

type WorkspaceTab = 'conversation' | 'code' | 'whiteboard';

const WORKSPACE_TABS: Array<{ id: WorkspaceTab; label: string; icon: typeof PhoneCall }> = [
  { id: 'conversation', label: 'Voice transcript', icon: PhoneCall },
  { id: 'code', label: 'Code sandbox', icon: Code2 },
  { id: 'whiteboard', label: 'Architecture', icon: Layers },
];

/** Runtime states are machine tokens; candidates get plain language. */
function humanizeAgentState(state: string): string {
  switch ((state || '').toUpperCase()) {
    case 'CANDIDATE_SPEAKING':
      return 'You are speaking';
    case 'SPEAKING':
    case 'QUESTION_SPEAKING':
      return 'Sarah is speaking';
    case 'THINKING':
    case 'STT_FINALIZING':
      return 'Sarah is thinking';
    case 'LISTENING':
    case 'QUESTION_READY':
      return 'Listening';
    case 'INTERRUPTED':
      return 'Interrupted';
    case 'ENDPOINT_PENDING':
      return 'Finishing your answer';
    case 'IDLE':
      return 'Idle';
    default:
      return state ? state.replaceAll('_', ' ').toLowerCase() : 'Idle';
  }
}

// Keys emitted by the agent runtime's per-turn summary.
const METRIC_ROWS: Array<[string, string]> = [
  ['voice_to_voice_ms', 'Voice → voice'],
  ['stt_final_ms', 'Speech → text'],
  ['llm_ttft_ms', 'LLM first token'],
  ['tts_ttfb_ms', 'Voice first byte'],
  ['turn_total_ms', 'Turn total'],
];

function AgentInterviewRoomInner({ sessionId }: { sessionId: string }) {
  const router = useRouter();
  const {
    stream,
    status: mediaStatus,
    enableMediaAndAudio,
    toggleMic,
    toggleCamera,
    stopAll,
  } = useMediaSource();

  const [contract, setContract] = useState<InterviewContract | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [micActive, setMicActive] = useState(false);
  const [isMuted, setIsMuted] = useState(false);
  const [isVideoOff, setIsVideoOff] = useState(false);
  const [activeTab, setActiveTab] = useState<WorkspaceTab>('conversation');
  const [isEnding, setIsEnding] = useState(false);
  const [showExitConfirm, setShowExitConfirm] = useState(false);
  const [toolNotes, setToolNotes] = useState<string[]>([]);
  const [critiqueNotice, setCritiqueNotice] = useState<string | null>(null);
  const startedTurnRef = useRef<string | null>(null);
  const staleRetriesRef = useRef<number>(0);
  const lastMetricsRef = useRef<unknown>(null);
  const finishingRef = useRef<boolean>(false);
  const autoStartedRef = useRef<boolean>(false);
  const agentStreamRef = useRef<MediaStream | null>(null);
  const [pushToTalk, setPushToTalk] = useState(false);
  const [isHoldingTalk, setIsHoldingTalk] = useState(false);
  const [isFullscreen, setIsFullscreen] = useState(false);
  const [micLevel, setMicLevel] = useState(0);

  const {
    status,
    stats,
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
  } = useAgentSocket(sessionId || null);

  const {
    proctoringAlertBanner,
    proctoringStatus,
    proctoringWarningCount,
    proctoringUnavailable,
  } = useInterviewProctoring({
    sessionId,
    stream,
    isInterviewActive: micActive,
    onEvent: sendProctoring,
  });

  const { startSessionRecording, stopAndFinalizeRecording } = useInterviewSessionRecorder({
    sessionId,
    stream,
    enabled: Boolean(sessionId),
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

  // Only redirect to legacy room when explicitly re-enabled AND voice_agent is off.
  useEffect(() => {
    if (!contract || !sessionId) return;
    if (contract.voice_agent === false && contract.legacy_room_enabled === true) {
      router.replace(`/candidate/interview/${sessionId}/room`);
    }
  }, [contract, router, sessionId]);

  // Start / hydrate agent turn on socket connect and whenever workspace artifacts update.
  useEffect(() => {
    if (status !== 'connected' || !contract?.question_id || !contract.question) return;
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
    sendMemory(memory);
    const key = `${contract.turn_index ?? 0}:${contract.question_id}`;
    if (startedTurnRef.current === key) return;
    const started = startTurn(contract.question_id, contract.question, {
      job_title: (contract as { job_title?: string }).job_title,
      candidate_name: (contract as { candidate_name?: string }).candidate_name,
      // The interview is time-bound: only wrap up when the clock is nearly
      // over, not when a fixed question count is reached.
      is_last_turn:
        contract.remaining_time_seconds != null
          ? contract.remaining_time_seconds <= 60
          : isLastTurn(contract.turn_index, contract.total_turns),
      ...memory,
    });
    if (started) startedTurnRef.current = key;
  }, [status, contract, startTurn, sendMemory]);

  useEffect(() => {
    if (!shouldRetryStaleTurn(agentError?.code, staleRetriesRef.current)) return;
    staleRetriesRef.current += 1;
    startedTurnRef.current = null;
    void loadState();
  }, [agentError, loadState]);

  useEffect(() => {
    staleRetriesRef.current = 0;
  }, [contract?.question_id, contract?.turn_index]);

  useEffect(() => {
    if (!turnMetrics || turnMetrics === lastMetricsRef.current) return;
    lastMetricsRef.current = turnMetrics;
    void loadState();
  }, [turnMetrics, loadState]);

  const handleEndInterview = useCallback(async () => {
    if (finishingRef.current || !sessionId) return;
    finishingRef.current = true;
    setIsEnding(true);
    try {
      await disconnect();
      setMicActive(false);
      await stopAndFinalizeRecording().catch(() => {});
      await finishInterviewSession(sessionId).catch(() => {});
      stopAll();
      router.replace(`/candidate/interview/${sessionId}/report`);
    } finally {
      setIsEnding(false);
    }
  }, [disconnect, router, sessionId, stopAll, stopAndFinalizeRecording]);

  useEffect(() => {
    if (sessionTerminated) {
      void handleEndInterview();
    }
  }, [sessionTerminated, handleEndInterview]);

  const handleStart = useCallback(async () => {
    setError(null);
    try {
      let media = stream;
      if (!media || !media.getAudioTracks().some((t) => t.readyState === 'live')) {
        await enableMediaAndAudio();
        media = await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
        });
      }
      startSessionRecording();
      setMicActive(true);
      agentStreamRef.current = media;
      await connect(media);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not open the microphone.');
    }
  }, [connect, enableMediaAndAudio, startSessionRecording, stream]);

  // The lobby already collected consent and media, so entering the room is the
  // single join gate: connect once automatically. The manual button below
  // remains as the fallback when this fails.
  useEffect(() => {
    if (autoStartedRef.current || !contract || micActive || isEnding) return;
    // Wait for the provider's device probe so two media requests never race.
    if (mediaStatus === 'probing') return;
    if (contract.state === 'COMPLETED' || contract.status === 'completed') return;
    autoStartedRef.current = true;
    void handleStart();
  }, [contract, handleStart, isEnding, mediaStatus, micActive]);

  useEffect(() => {
    const update = () => setIsFullscreen(Boolean(document.fullscreenElement));
    update();
    document.addEventListener('fullscreenchange', update);
    return () => document.removeEventListener('fullscreenchange', update);
  }, []);

  // Live mic level: makes an open microphone visible instead of silently
  // capturing room audio.
  useEffect(() => {
    const track = stream?.getAudioTracks()[0];
    if (!micActive || !track) {
      setMicLevel(0);
      return;
    }
    let ctx: AudioContext | null = null;
    let raf = 0;
    try {
      const AudioCtx =
        window.AudioContext ||
        (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      ctx = new AudioCtx();
      const source = ctx.createMediaStreamSource(new MediaStream([track]));
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 256;
      source.connect(analyser);
      const data = new Uint8Array(analyser.frequencyBinCount);
      const tick = () => {
        analyser.getByteFrequencyData(data);
        let sum = 0;
        for (let i = 0; i < data.length; i += 1) sum += data[i];
        setMicLevel(Math.min(100, Math.round((sum / data.length / 128) * 100)));
        raf = requestAnimationFrame(tick);
      };
      tick();
    } catch {
      // AudioContext may be blocked; the mute control still works.
    }
    return () => {
      cancelAnimationFrame(raf);
      if (ctx) void ctx.close().catch(() => {});
    };
  }, [micActive, stream]);

  // Push-to-talk toggles the audio track that the agent actually receives.
  const setAgentMicEnabled = useCallback((enabled: boolean) => {
    const tracks = agentStreamRef.current?.getAudioTracks() ?? stream?.getAudioTracks() ?? [];
    tracks.forEach((track) => {
      track.enabled = enabled;
    });
  }, [stream]);

  const enablePushToTalk = useCallback(() => {
    setPushToTalk(true);
    setIsHoldingTalk(false);
    setAgentMicEnabled(false);
  }, [setAgentMicEnabled]);

  const disablePushToTalk = useCallback(() => {
    setPushToTalk(false);
    setIsHoldingTalk(false);
    setIsMuted(false);
    setAgentMicEnabled(true);
  }, [setAgentMicEnabled]);

  const handleTalkStart = useCallback(() => {
    setIsHoldingTalk(true);
    setAgentMicEnabled(true);
  }, [setAgentMicEnabled]);

  const handleTalkEnd = useCallback(() => {
    setIsHoldingTalk(false);
    setAgentMicEnabled(false);
  }, [setAgentMicEnabled]);

  const handleToggleMic = useCallback(() => {
    const nextMuted = toggleMic();
    setIsMuted(nextMuted);
    sendProctoring(nextMuted ? 'mic_disabled' : 'mic_enabled', '');
  }, [sendProctoring, toggleMic]);

  const handleToggleCamera = useCallback(() => {
    const nextOff = toggleCamera();
    setIsVideoOff(nextOff);
    sendProctoring(nextOff ? 'camera_disabled' : 'camera_enabled', '');
  }, [sendProctoring, toggleCamera]);

  const experienceCopy = describeExperienceGate(experienceGate);

  // Map the runtime agent state onto the avatar's speaking/listening/thinking
  // visual. Unknown states fall back to the connection state, never to a fake
  // "speaking" animation.
  const agentStateUpper = (agentState || '').toUpperCase();
  // CANDIDATE_SPEAKING means the candidate is talking (Sarah listens); only
  // the bare SPEAKING state is Sarah's own voice.
  const aiState =
    agentStateUpper === 'SPEAKING' || agentStateUpper === 'QUESTION_SPEAKING'
      ? ('speaking' as const)
      : agentStateUpper === 'THINKING'
        ? ('thinking' as const)
        : agentStateUpper === 'STT_FINALIZING'
          ? ('transcribing' as const)
          : agentStateUpper === 'CANDIDATE_SPEAKING' ||
              agentStateUpper === 'LISTENING' ||
              agentStateUpper === 'QUESTION_READY' ||
              agentStateUpper === 'INTERRUPTED' ||
              agentStateUpper === 'ENDPOINT_PENDING'
            ? ('listening' as const)
            : status === 'connected'
              ? ('idle' as const)
              : ('initializing' as const);

  // Coding/whiteboard needs width; the conversation view gives it to the stage.
  const isWorkspaceFocused = activeTab === 'code' || activeTab === 'whiteboard';

  return (
    <main className="min-h-screen bg-canvas text-ink">
      <div className="mx-auto max-w-screen-2xl">
        <header className="flex flex-wrap items-center justify-between gap-3 border-b border-line bg-surface px-4 py-3 sm:px-6">
          <div className="min-w-0">
            <p className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wider text-ink-faint">
              <span
                className={`h-2 w-2 rounded-full ${
                  status === 'connected'
                    ? 'bg-emerald-500'
                    : status === 'error'
                      ? 'bg-rose-500'
                      : status === 'connecting' || status === 'reconnecting'
                        ? 'bg-amber-500'
                        : 'bg-ink-faint'
                }`}
              />
              AI interview
            </p>
            <h1 className="mt-0.5 truncate text-base font-semibold text-ink sm:text-lg">
              {(contract as { job_title?: string })?.job_title || 'Technical interview'}
            </h1>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <span
              className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 font-mono text-xs ${
                !micActive
                  ? 'border-line bg-surface-2 text-ink-muted'
                  : proctoringStatus === 'secure'
                    ? 'border-emerald-500/30 bg-emerald-500/10 text-accent-emerald'
                    : 'border-amber-500/30 bg-amber-500/10 text-accent-amber'
              }`}
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              {!micActive
                ? 'Proctoring idle'
                : proctoringStatus === 'secure'
                  ? 'Secure'
                  : `${proctoringWarningCount} warnings`}
            </span>
            <span className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-surface-2 px-3 py-2 font-mono text-xs text-ink-muted">
              <Clock className="h-3.5 w-3.5" />
              {!micActive
                ? 'Not started'
                : contract?.remaining_time_seconds != null
                  ? `${Math.floor(contract.remaining_time_seconds / 60)}:${String(contract.remaining_time_seconds % 60).padStart(2, '0')} left`
                  : 'Time unavailable'}
            </span>
            <button
              type="button"
              disabled={isEnding}
              onClick={() => setShowExitConfirm(true)}
              className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-rose-500 disabled:opacity-50 cursor-pointer"
            >
              <PhoneOff className="h-3.5 w-3.5" />
              {isEnding ? 'Finalizing…' : 'End interview'}
            </button>
          </div>
        </header>

        <div className="space-y-4 p-4 sm:p-6">

        {(wrapupNotice || budgetNotice || error || proctoringAlertBanner || critiqueNotice || experienceCopy.tone !== 'ok') && (
          <div className="space-y-2">
            {experienceCopy.tone !== 'ok' && (
              <div
                className={`rounded-lg border px-4 py-2.5 text-xs ${
                  experienceCopy.tone === 'danger'
                    ? 'border-rose-500/30 bg-rose-500/10 text-accent-rose'
                    : 'border-amber-500/30 bg-amber-500/10 text-accent-amber'
                }`}
              >
                <strong>{experienceCopy.title}:</strong> {experienceCopy.detail}
              </div>
            )}
            {wrapupNotice && (
              <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-accent-amber">
                {wrapupNotice}
              </div>
            )}
            {budgetNotice && (
              <div className="rounded-lg border border-blue-500/30 bg-blue-500/10 px-4 py-2.5 text-xs text-accent-blue">
                {budgetNotice}
              </div>
            )}
            {critiqueNotice && (
              <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-2.5 text-xs text-accent-emerald">
                <strong>Whiteboard critique:</strong> {critiqueNotice}
              </div>
            )}
            {proctoringAlertBanner && (
              <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-accent-amber">
                {proctoringAlertBanner}
              </div>
            )}
            {(error || status === 'error') && (
              <div className="rounded-lg border border-rose-500/30 bg-rose-500/10 px-4 py-2.5 text-xs text-accent-rose">
                {error || 'Audio socket error.'}
              </div>
            )}
          </div>
        )}

        {status === 'reconnecting' && (
          <div
            role="status"
            className="flex items-center gap-2 rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-accent-amber"
          >
            <AlertTriangle className="h-4 w-4 shrink-0" />
            Connection lost — reconnecting to the interviewer. Your answers so far are saved.
          </div>
        )}

        {micActive && !isFullscreen && contract?.mode !== 'practice' && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-2.5 text-xs text-accent-amber">
            <span className="flex items-center gap-2">
              <AlertTriangle className="h-4 w-4 shrink-0" />
              Fullscreen is off. The session is still proctored and this is visible to the hiring team.
            </span>
            <button
              type="button"
              onClick={() => {
                const req = document.documentElement.requestFullscreen?.();
                void req?.catch(() => {});
              }}
              className="shrink-0 rounded-lg border border-amber-500/40 bg-amber-500/15 px-3 py-1.5 font-semibold hover:bg-amber-500/25 cursor-pointer"
            >
              Re-enter fullscreen
            </button>
          </div>
        )}

        <div
          className={`grid grid-cols-1 gap-4 lg:grid-cols-12 ${
            isWorkspaceFocused ? 'lg:h-[calc(100vh-12rem)]' : ''
          }`}
        >
          {/* LEFT: interviewer stage + controls */}
          <section
            className={`space-y-4 ${
              isWorkspaceFocused
                ? 'lg:col-span-5 lg:flex lg:h-full lg:min-h-0 lg:flex-col'
                : 'lg:col-span-7'
            }`}
          >
            {/* STAGE: question strip + interviewer stage + self-view + captions */}
            <div
              className={`overflow-hidden rounded-xl border border-line bg-surface ${
                isWorkspaceFocused ? 'lg:flex lg:min-h-0 lg:flex-1 lg:flex-col' : ''
              }`}
            >
              <div className="flex items-start justify-between gap-3 border-b border-line px-4 py-3">
                <div className="min-w-0">
                  <p className="kicker">
                    Question {contract?.turn_index ?? 1}
                    {contract?.phase?.label ? ` · ${contract.phase.label}` : ''}
                  </p>
                  <p className="mt-1 text-sm font-medium leading-relaxed text-ink">
                    {contract?.question || 'Loading the next question…'}
                  </p>
                </div>
                <span className="shrink-0 rounded-full border border-line bg-surface-2 px-2.5 py-1 font-mono text-[11px] text-ink-muted">
                  {humanizeAgentState(agentState)}
                </span>
              </div>
              {(() => {
                const totalSeconds = Math.max(1, (contract?.duration_minutes ?? 10) * 60);
                const remaining = contract?.remaining_time_seconds;
                if (!micActive || remaining == null) return null;
                const pct = Math.max(0, Math.min(100, ((totalSeconds - remaining) / totalSeconds) * 100));
                return (
                  <div className="h-1 w-full bg-surface-3" aria-hidden="true">
                    <div className="h-full bg-accent-blue transition-[width] duration-1000" style={{ width: `${pct}%` }} />
                  </div>
                );
              })()}

              <div
                className={`relative w-full bg-inverse-canvas ${
                  isWorkspaceFocused ? 'min-h-[280px] flex-1' : 'aspect-video'
                }`}
              >
                <AIAvatarViewport aiState={aiState} name="Sarah" role="AI interviewer" compact className="h-full" />

                <div className="absolute bottom-3 right-3 z-20 w-40 overflow-hidden rounded-lg border border-inverse-line bg-inverse-surface sm:w-52">
                  <CandidateVideoPreview
                    name={(contract as { candidate_name?: string })?.candidate_name || 'Candidate'}
                    isMuted={isMuted}
                    isVideoOff={isVideoOff}
                    compact
                    className="aspect-video w-full"
                  />
                </div>

                <div
                  className="pointer-events-none absolute inset-x-0 bottom-0 z-10 bg-gradient-to-t from-inverse-canvas via-inverse-canvas/80 to-transparent p-4 pr-48 pt-12 sm:pr-60"
                  aria-live="polite"
                >
                  {transcript.partial || transcript.final ? (
                    <p className="text-sm text-inverse-ink">
                      <span className="font-semibold text-inverse-emerald">You:</span>{' '}
                      {transcript.partial || transcript.final}
                    </p>
                  ) : aiState === 'speaking' && contract?.question ? (
                    <p className="text-sm text-inverse-ink">
                      <span className="font-semibold text-inverse-cyan">Sarah:</span> {contract.question}
                    </p>
                  ) : aiState === 'thinking' ? (
                    <p className="text-sm text-inverse-ink-faint">Sarah is thinking…</p>
                  ) : aiState === 'listening' ? (
                    <p className="flex items-center gap-2 text-sm text-inverse-ink-faint">
                      <span className="h-2 w-2 animate-pulse rounded-full bg-emerald-400" />
                      Listening — speak whenever you are ready.
                    </p>
                  ) : null}
                </div>
              </div>
            </div>

            {/* CONTROLS */}
            <div className="flex flex-wrap items-center gap-2 rounded-xl border border-line bg-surface p-3">
              {!micActive && (
                <button
                  type="button"
                  onClick={() => void handleStart()}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-accent-blue px-4 py-2 text-xs font-semibold text-white transition-colors hover:bg-accent-blue-hover cursor-pointer"
                >
                  <Mic className="h-3.5 w-3.5" />
                  Start interview
                </button>
              )}
              {!pushToTalk && (
                <button
                  type="button"
                  onClick={handleToggleMic}
                  disabled={!micActive}
                  aria-pressed={isMuted}
                  title={isMuted ? 'Unmute microphone' : 'Mute microphone'}
                  className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-semibold transition-colors cursor-pointer disabled:cursor-not-allowed disabled:opacity-50 ${
                    isMuted
                      ? 'border-rose-500/40 bg-rose-500/10 text-accent-rose hover:bg-rose-500/20'
                      : 'border-line bg-surface-2 text-ink hover:bg-surface-3'
                  }`}
                >
                  {isMuted ? <MicOff className="h-3.5 w-3.5" /> : <Mic className="h-3.5 w-3.5" />}
                  {isMuted ? 'Unmute mic' : 'Mute mic'}
                </button>
              )}
              {micActive && pushToTalk && (
                <button
                  type="button"
                  onPointerDown={handleTalkStart}
                  onPointerUp={handleTalkEnd}
                  onPointerLeave={handleTalkEnd}
                  onPointerCancel={handleTalkEnd}
                  onKeyDown={(e) => {
                    if (e.key === ' ' || e.key === 'Enter') {
                      e.preventDefault();
                      if (!e.repeat) handleTalkStart();
                    }
                  }}
                  onKeyUp={(e) => {
                    if (e.key === ' ' || e.key === 'Enter') {
                      e.preventDefault();
                      handleTalkEnd();
                    }
                  }}
                  className={`inline-flex select-none items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-semibold transition-colors cursor-pointer ${
                    isHoldingTalk
                      ? 'border-emerald-500/40 bg-emerald-500/15 text-accent-emerald'
                      : 'border-line bg-surface-2 text-ink hover:bg-surface-3'
                  }`}
                >
                  <Mic className="h-3.5 w-3.5" />
                  {isHoldingTalk ? 'Listening… release to stop' : 'Hold to talk'}
                </button>
              )}
              <button
                type="button"
                onClick={handleToggleCamera}
                disabled={!micActive}
                aria-pressed={isVideoOff}
                title={isVideoOff ? 'Turn camera on' : 'Turn camera off'}
                className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-2 text-xs font-semibold transition-colors cursor-pointer disabled:cursor-not-allowed disabled:opacity-50 ${
                  isVideoOff
                    ? 'border-rose-500/40 bg-rose-500/10 text-accent-rose hover:bg-rose-500/20'
                    : 'border-line bg-surface-2 text-ink hover:bg-surface-3'
                }`}
              >
                {isVideoOff ? <VideoOff className="h-3.5 w-3.5" /> : <Video className="h-3.5 w-3.5" />}
                {isVideoOff ? 'Turn camera on' : 'Turn camera off'}
              </button>
              {micActive && (
                <button
                  type="button"
                  onClick={() => (pushToTalk ? disablePushToTalk() : enablePushToTalk())}
                  aria-pressed={pushToTalk}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-line bg-surface px-3 py-2 text-xs font-medium text-ink-muted transition-colors hover:bg-surface-2 hover:text-ink cursor-pointer"
                >
                  {pushToTalk ? 'Open mic mode' : 'Push-to-talk mode'}
                </button>
              )}
              {micActive && (
                <span className="inline-flex items-center gap-2 text-[11px] text-ink-muted">
                  <span>Mic level</span>
                  <span className="h-1.5 w-20 overflow-hidden rounded-full bg-surface-3">
                    <span
                      className="block h-full rounded-full bg-emerald-500 transition-[width] duration-75"
                      style={{ width: `${micLevel}%` }}
                    />
                  </span>
                </span>
              )}
              {micActive && (
                <span
                  className={`ml-auto inline-flex items-center gap-1.5 font-mono text-[11px] ${
                    status === 'connected' ? 'text-accent-emerald' : 'text-accent-amber'
                  }`}
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      status === 'connected' ? 'bg-emerald-500' : 'bg-amber-500'
                    }`}
                  />
                  {status === 'connected'
                    ? 'Live'
                    : status === 'reconnecting'
                      ? 'Reconnecting…'
                      : 'Connecting…'}
                </span>
              )}
              {micActive && (
                <p className="w-full text-[11px] text-ink-muted">
                  {pushToTalk
                    ? 'Push-to-talk is on: the mic opens only while you hold the button.'
                    : 'Mic is open while the interview runs. Mute it when you are not answering.'}
                </p>
              )}
            </div>
          </section>

          {/* RIGHT: workspace */}
          <section className={isWorkspaceFocused ? 'lg:col-span-7 lg:h-full lg:min-h-0' : 'lg:col-span-5'}>
            <div
              className={`overflow-hidden rounded-xl border border-line bg-surface ${
                isWorkspaceFocused ? 'lg:flex lg:h-full lg:min-h-0 lg:flex-col' : ''
              }`}
            >
              <div className="flex items-center gap-1 overflow-x-auto border-b border-line px-2">
                {WORKSPACE_TABS.map((tab) => {
                  const Icon = tab.icon;
                  const isActive = activeTab === tab.id;
                  return (
                    <button
                      key={tab.id}
                      type="button"
                      onClick={() => setActiveTab(tab.id)}
                      aria-pressed={isActive}
                      className={`inline-flex items-center gap-1.5 whitespace-nowrap border-b-2 px-3 py-2 text-xs font-semibold transition-colors cursor-pointer ${
                        isActive
                          ? 'border-accent-blue text-ink'
                          : 'border-transparent text-ink-muted hover:text-ink'
                      }`}
                    >
                      <Icon className="h-3.5 w-3.5" />
                      {tab.label}
                    </button>
                  );
                })}
              </div>

              {activeTab === 'conversation' && (
                <div className="space-y-3 p-4">
                  <div className="space-y-2 rounded-lg border border-line bg-surface-2 p-3 text-sm">
                    <p className="text-[11px] font-semibold text-ink-muted">Conversation</p>
                    {contract?.question && (
                      <p className="text-ink">
                        <span className="font-semibold text-accent-blue">Sarah:</span> {contract.question}
                      </p>
                    )}
                    {transcript.final && (
                      <p className="text-ink-muted">
                        <span className="font-semibold text-accent-emerald">You:</span> {transcript.final}
                      </p>
                    )}
                    {transcript.partial && <p className="italic text-ink-faint">… {transcript.partial}</p>}
                    {!contract?.question && !transcript.final && !transcript.partial && (
                      <p className="text-ink-faint">No speech yet.</p>
                    )}
                  </div>
                  {toolNotes.length > 0 && (
                    <div className="space-y-1 border-t border-line pt-3 text-xs text-ink-muted">
                      <p className="font-semibold text-ink-faint">Attached workspace notes</p>
                      {toolNotes.map((note, idx) => (
                        <p key={idx} className="truncate">{note}</p>
                      ))}
                    </div>
                  )}
                </div>
              )}

              {activeTab === 'code' && (
                <div className={isWorkspaceFocused ? 'min-h-0 flex-1' : 'h-[520px]'}>
                  <CodeEditorPane
                    sessionId={sessionId}
                    onPasteDetected={() => sendProctoring('paste_event', 'code_editor_paste')}
                    onAttachCodeToAnswer={(snippet) => {
                      setToolNotes((prev) => [...prev.slice(-4), `Code (${snippet.length} chars attached)`]);
                      sendMemory({ attached_code: snippet.slice(0, 4000) });
                    }}
                  />
                </div>
              )}

              {activeTab === 'whiteboard' && (
                <div className={isWorkspaceFocused ? 'min-h-0 flex-1' : 'h-[520px]'}>
                  <ArchitectureWhiteboardPane
                    sessionId={sessionId}
                    onSpeakCritique={(line) => setCritiqueNotice(line)}
                    onAttachToAnswer={(summary) => {
                      setToolNotes((prev) => [...prev.slice(-4), `Whiteboard (${summary.length} chars attached)`]);
                      sendMemory({ attached_whiteboard: summary.slice(0, 4000) });
                    }}
                  />
                </div>
              )}
            </div>
          </section>

        </div>

        {/* BOTTOM: collapsible live transcript + diagnostics */}
        <details className="group rounded-xl border border-line bg-surface">
          <summary className="flex cursor-pointer list-none items-center justify-between gap-3 px-4 py-3">
            <span className="flex min-w-0 items-center gap-2 text-xs font-semibold text-ink">
              <MessageSquare className="h-3.5 w-3.5 shrink-0" />
              Live transcript
              <span className="truncate font-normal text-ink-muted">
                {transcript.partial ||
                  transcript.final ||
                  (aiState === 'speaking' ? 'Sarah is speaking…' : 'Waiting for speech…')}
              </span>
            </span>
            <span className="shrink-0 font-mono text-[11px] text-ink-muted">
              {humanizeAgentState(agentState)} · {status}
            </span>
          </summary>

          <div className="space-y-3 border-t border-line p-4">
            <div className="space-y-2 text-sm" aria-live="polite">
              {contract?.question && (
                <p className="text-ink">
                  <span className="font-semibold text-accent-blue">Sarah:</span> {contract.question}
                </p>
              )}
              {transcript.final && (
                <p className="text-ink-muted">
                  <span className="font-semibold text-accent-emerald">You:</span> {transcript.final}
                </p>
              )}
              {transcript.partial && <p className="italic text-ink-faint">… {transcript.partial}</p>}
              {!contract?.question && !transcript.final && !transcript.partial && (
                <p className="text-ink-faint">No speech yet.</p>
              )}
            </div>

            <div className="grid gap-4 border-t border-line pt-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <p className="text-xs font-semibold text-ink">Live metrics</p>
                {turnMetrics ? (
                  <dl className="grid grid-cols-2 gap-x-3 gap-y-1 font-mono text-[11px]">
                    {METRIC_ROWS.map(([key, label]) => {
                      const value = turnMetrics[key];
                      return (
                        <Fragment key={key}>
                          <dt className="text-ink-muted">{label}</dt>
                          <dd className="text-right text-ink">
                            {typeof value === 'number' ? `${Math.round(value)} ms` : '—'}
                          </dd>
                        </Fragment>
                      );
                    })}
                  </dl>
                ) : (
                  <p className="text-[11px] text-ink-muted">
                    Latency metrics appear after the first turn. Answer scoring appears in your report.
                  </p>
                )}
              </div>

              <div className="space-y-1 font-mono text-[11px] text-ink-muted">
                <p className="font-sans text-xs font-semibold text-ink">Session</p>
                <p>Question {contract?.turn_index ?? 1}</p>
                <p>
                  Time left:{' '}
                  {contract?.remaining_time_seconds != null
                    ? `${contract.remaining_time_seconds}s`
                    : 'unavailable'}
                </p>
                <p>
                  Socket: {status} · frames {stats.framesSent}tx/{stats.framesReceived}rx/{stats.framesPlayed} played
                </p>
                <p>
                  Proctoring:{' '}
                  {!micActive
                    ? 'not started'
                    : proctoringStatus === 'secure'
                      ? 'secure'
                      : `${proctoringWarningCount} warnings`}
                  {' · '}fullscreen {isFullscreen ? 'on' : 'off'}
                </p>
                {proctoringUnavailable && <p>Camera checks unavailable in this browser.</p>}
              </div>
            </div>

            <div className="space-y-1 border-t border-line pt-3 text-[11px] text-ink-muted">
              <p className="text-xs font-semibold text-ink">Evaluation</p>
              <p>
                Every answer is scored against the role rubric as you go. The readable scorecard
                opens in your report after the interview.
              </p>
              <Link href="/candidate/reports" className="inline-flex font-semibold text-accent-blue hover:underline">
                Open reports
              </Link>
            </div>

            {toolNotes.length > 0 && (
              <div className="space-y-1 border-t border-line pt-3 text-xs text-ink-muted">
                <p className="font-semibold text-ink-faint">Attached workspace notes</p>
                {toolNotes.map((note, idx) => (
                  <p key={idx} className="truncate">{note}</p>
                ))}
              </div>
            )}
          </div>
        </details>
      </div>
    </div>

      <SessionExitModal
        isOpen={showExitConfirm}
        onClose={() => setShowExitConfirm(false)}
        onConfirmExit={() => {
          setShowExitConfirm(false);
          void handleEndInterview();
        }}
        isConcluding={isEnding}
      />
      <ConcludingOverlay
        isConcluding={isEnding}
        concludingMessage="Saving your responses and preparing your report…"
      />
    </main>
  );
}

export default function AgentRealtimeRoomPage() {
  const params = useParams();
  const sessionId = (params?.id as string) || '';

  if (!sessionId) {
    return null;
  }

  return (
    <MediaSourceProvider sessionId={sessionId}>
      <AgentInterviewRoomInner sessionId={sessionId} />
    </MediaSourceProvider>
  );
}
