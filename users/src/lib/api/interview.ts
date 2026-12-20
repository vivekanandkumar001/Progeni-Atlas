import { apiFetch } from './client';

/**
 * The single server-authoritative interview contract. Clients render the next
 * step from `state`; they never advance it themselves and never invent fields.
 */
export interface InterviewContract {
  session_id: string;
  state: string;
  status: string;
  mode: string;
  voice_agent?: boolean;
  legacy_room_enabled?: boolean;
  language?: string;
  question_id: string | null;
  question: string | null;
  turn_index: number | null;
  total_turns: number;
  answered_turns: number;
  interviewer_response: string | null;
  can_answer: boolean;
  remaining_time_seconds: number | null;
  question_deadline_at?: string | null;
  question_remaining_seconds?: number | null;
  question_expired?: boolean;
  finished?: boolean;
  outcome?: string;
  is_follow_up?: boolean;
  duration_minutes?: number;
  proctoring_status: string;
  stages?: string[];
  current_stage?: string;
  phase?: { id?: string; label?: string; index?: number; scored?: boolean };
  activeProblem?: any;
  error?: unknown;
}

export interface PreflightReport {
  camera_ok: boolean;
  microphone_ok: boolean;
  requires_livekit?: boolean;
  livekit_connected?: boolean;
  livekit_publishing?: boolean;
  fullscreen?: boolean;
  disclosure_accepted?: boolean;
  face_detected?: boolean;
  face_count?: number | null;
  proctoring_model_loaded?: boolean;
}

export type StartTurnResult = InterviewContract & { duration_minutes?: number };

export interface AnswerTurnResult extends InterviewContract {
  finished: boolean;
  outcome: string;
  scores: { relevance: number | null; depth: number | null; correctness: number | null } | null;
  feedback?: string | null;
  action_decision?: string;
  clarification?: boolean;
  is_follow_up?: boolean;
  next_question?: {
    text: string;
    question_id: string;
    turn_index: number;
    stage: string;
  } | null;
  server_timings?: {
    assess_ms?: number;
    bridge_ms?: number;
    scorecard_ms?: number;
    total_ms?: number;
  };
}

export interface InterviewStateResult extends InterviewContract {
  current_stage: string;
  turn: number;
  recovery_state?: string;
  history: Array<{
    turn_index: number;
    question: string;
    answer: string | null;
    stage: string;
    interviewer_response?: string | null;
    scores: { relevance: number | null; depth: number | null; correctness: number | null } | null;
  }>;
}

export interface FinishSessionResult extends InterviewContract {
  overall_score: number | null;
  recommendation: string;
  executive_summary: string | null;
  strengths: string[];
  concerns: string[];
  competencies?: Array<{
    competency: string;
    score: number | null;
    weight: number | null;
    evidence: string | null;
  }>;
}

export async function startInterviewSession(sessionId: string): Promise<StartTurnResult> {
  const res = await apiFetch(`/api/interview/${sessionId}/start`, { method: 'POST' });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || err.error || `HTTP ${res.status}`);
  }
  return res.json();
}

export async function runInterviewPreflight(
  sessionId: string,
  report: PreflightReport,
): Promise<InterviewContract> {
  const res = await apiFetch(`/api/interview/${sessionId}/preflight`, {
    method: 'POST',
    body: JSON.stringify({ report }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    const failures = Array.isArray(err.failures)
      ? err.failures.filter((f: unknown): f is string => typeof f === 'string')
      : [];
    const base =
      typeof err.detail === 'string'
        ? err.detail
        : typeof err.error === 'string'
          ? err.error
          : `HTTP ${res.status}`;
    // Surface every failed check, not just the summary line, so the room can
    // show the candidate the exact media reason preflight was rejected.
    const message = failures.length > 0 ? `${base} – ${failures.join('; ')}` : base;
    const errorObj = new Error(message) as Error & { status_code?: number; current_state?: string };
    errorObj.status_code = res.status;
    errorObj.current_state = typeof err.current_state === 'string' ? err.current_state : undefined;
    throw errorObj;
  }
  return res.json();
}

export async function reportInterviewMediaState(
  sessionId: string,
  connected: boolean,
  reason?: string,
): Promise<InterviewContract> {
  const res = await apiFetch(`/api/interview/${sessionId}/media-state`, {
    method: 'POST',
    body: JSON.stringify({ connected, reason }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || err.error || `HTTP ${res.status}`);
  }
  return res.json();
}

export async function retryInterviewStage(
  sessionId: string,
  retryOf: string,
): Promise<InterviewContract> {
  const res = await apiFetch(`/api/interview/${sessionId}/retry`, {
    method: 'POST',
    body: JSON.stringify({ retry_of: retryOf }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || err.error || `HTTP ${res.status}`);
  }
  return res.json();
}

export async function answerInterviewQuestion(
  sessionId: string,
  answer: string,
  questionId?: string | null,
  requestId?: string,
  code?: string,
  codeLanguage?: string,
  telemetry?: any,
  clientEvents?: any[],
): Promise<AnswerTurnResult> {
  const res = await apiFetch(`/api/interview/${sessionId}/answer`, {
    method: 'POST',
    body: JSON.stringify({
      answer,
      ...(questionId ? { question_id: questionId } : {}),
      ...(requestId ? { request_id: requestId } : {}),
      ...(code ? { code } : {}),
      ...(codeLanguage ? { code_language: codeLanguage } : {}),
      ...(telemetry ? { telemetry } : {}),
      ...(clientEvents && clientEvents.length ? { client_events: clientEvents } : {}),
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    const failure = new Error(err.detail || err.error || `HTTP ${res.status}`) as Error & {
      errorCode?: string;
      status?: number;
    };
    failure.errorCode = typeof err.error_code === 'string'
      ? err.error_code
      : typeof err.reason_code === 'string'
        ? err.reason_code
        : undefined;
    failure.status = res.status;
    throw failure;
  }
  return res.json();
}

export async function timeoutInterviewQuestion(
  sessionId: string,
  questionId: string,
  partialAnswer: string,
): Promise<InterviewContract & { finished: boolean; outcome: string }> {
  const res = await apiFetch(`/api/interview/${sessionId}/question-timeout`, {
    method: 'POST',
    body: JSON.stringify({ question_id: questionId, partial_answer: partialAnswer }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    const failure = new Error(err.detail || err.error || `HTTP ${res.status}`) as Error & {
      recoveryState?: string;
      status?: number;
    };
    failure.recoveryState = typeof err.recovery_state === 'string' ? err.recovery_state : undefined;
    failure.status = res.status;
    throw failure;
  }
  return res.json();
}


export type VoiceFailure = Error & {
  /** Machine-readable backend code, e.g. `speech_not_configured`. */
  errorCode?: string;
  /** False when retrying cannot help (operator must fix configuration). */
  retryable?: boolean;
};

/**
 * Fetch real interviewer audio from the server-side speech provider.
 *
 * The backend is authoritative for interviewer voice. Any non-audio response
 * (an error envelope, an HTML error page from a proxy, an empty body) is
 * rejected here so the room can never advance a turn on silent audio.
 */
export async function speakInterviewText(
  sessionId: string,
  text: string,
  signal?: AbortSignal,
  voice?: "en" | "hinglish" | "default" | string,
): Promise<Blob> {
  const payload: { text: string; voice?: string } = { text };
  if (voice && voice !== "default") {
    payload.voice = voice;
  }
  const res = await apiFetch(`/api/interview/${sessionId}/speak`, {
    method: 'POST',
    body: JSON.stringify(payload),
    signal,
  });

  if (!res.ok) {
    const err = await res.json().catch(() => ({}) as Record<string, unknown>);
    const serverMessage = typeof err.error === 'string' ? err.error : typeof err.detail === 'string' ? err.detail : '';
    const failure = new Error(
      serverMessage || 'The interviewer’s voice is temporarily unavailable. Please use Replay to try again.',
    ) as VoiceFailure;
    failure.errorCode = typeof err.error_code === 'string' ? err.error_code : undefined;
    failure.retryable = typeof err.retryable === 'boolean' ? err.retryable : res.status !== 503;
    throw failure;
  }

  // Guard against a proxy that answers 200 with an error page or empty body.
  const contentType = res.headers.get('content-type') || '';
  if (!contentType.toLowerCase().startsWith('audio/')) {
    const failure = new Error(
      'The interviewer’s voice could not be loaded. Please use Replay to try again.',
    ) as VoiceFailure;
    failure.errorCode = 'speech_invalid_content_type';
    failure.retryable = true;
    throw failure;
  }

  const blob = await res.blob();
  if (blob.size === 0) {
    const failure = new Error('The interviewer’s voice came back empty. Please use Replay to try again.') as VoiceFailure;
    failure.errorCode = 'speech_empty_audio';
    failure.retryable = true;
    throw failure;
  }
  return blob;
}

export async function transcribeInterviewAudio(
  sessionId: string,
  audio: Blob,
  signal?: AbortSignal,
): Promise<string> {
  const form = new FormData();
  const extension = audio.type.includes('mp4') ? 'mp4' : 'webm';
  form.append('audio', audio, `answer.${extension}`);
  const res = await apiFetch(`/api/interview/${sessionId}/transcribe`, {
    method: 'POST',
    body: form,
    ...(signal ? { signal } : {}),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}) as Record<string, unknown>);
    const serverMessage = typeof err.error === 'string' ? err.error : typeof err.detail === 'string' ? err.detail : '';
    const failure = new Error(
      serverMessage || `Your answer could not be transcribed (HTTP ${res.status}). Please record again.`,
    ) as VoiceFailure;
    failure.errorCode = typeof err.error_code === 'string' ? err.error_code : undefined;
    failure.retryable = typeof err.retryable === 'boolean' ? err.retryable : true;
    throw failure;
  }
  const result = await res.json();
  if (typeof result.transcript !== 'string' || !result.transcript.trim()) {
    const failure = new Error('No speech was detected. Please record your answer again.') as VoiceFailure;
    failure.errorCode = 'transcription_empty';
    failure.retryable = true;
    throw failure;
  }
  return result.transcript.trim();
}

export async function getInterviewState(sessionId: string): Promise<InterviewStateResult> {
  const res = await apiFetch(`/api/interview/${sessionId}/state`);
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    const message = err.error || err.detail || `HTTP ${res.status}`;
    const errorObj = new Error(message) as Error & { status_code?: number; recoveryState?: string };
    errorObj.status_code = res.status;
    errorObj.recoveryState = typeof err.recovery_state === 'string' ? err.recovery_state : undefined;
    throw errorObj;
  }
  return res.json();
}

export async function finishInterviewSession(sessionId: string): Promise<FinishSessionResult> {
  const res = await apiFetch(`/api/interview/${sessionId}/finish`, { method: 'POST' });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || err.error || `HTTP ${res.status}`);
  }
  return res.json();
}
