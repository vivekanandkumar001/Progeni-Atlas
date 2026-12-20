import { apiFetch } from './client';

/* ------------------------------------------------ recruiter live & recording */

export interface RecruiterLiveTokenResponse {
  livekitUrl: string;
  jwt: string;
  room: string;
  sessionId: string;
  role: string;
}

export interface InterviewRecordingResponse {
  status: 'available' | 'processing' | 'unavailable' | 'error';
  playbackUrl?: string | null;
  durationSec?: number | null;
  durationSeconds?: number | null;
  publicId?: string | null;
  mimeType?: string;
  message?: string;
  sessionId?: string;
  questionBookmarks?: Array<{ turn_index: number; timestamp: number; question_text: string }>;
  codeTimeline?: Array<{
    turnIndex: number;
    question: string;
    code: string;
    language: string;
    telemetry?: any;
    timestamp?: string;
  }>;
  whiteboardSnapshot?: {
    nodes?: Array<{ id?: string; label?: string; type?: string; x?: number; y?: number }>;
    connections?: Array<{ fromId?: string; toId?: string; id?: string }>;
    summary?: string;
    captured_at?: string;
  } | null;
}

export interface CandidateEvaluationReport {
  sessionId: string;
  candidate: {
    fullName: string | null;
    email: string;
    program?: string | null;
    academicYear?: string | null;
  };
  jobContext: {
    roleTitle: string | null;
    companyName: string | null;
    interviewDate: string | null;
    durationMinutes: number | null;
  };
  overallScore: number | null;
  hiringRecommendation: string | null;
  percentileRank: number | null;
  competencyPillars: Record<string, number> | null;
  executiveSummary: string | null;
  verifiedStrengths: string[];
  targetedGrowthAreas: string[];
  proctoringIntegritySummary: {
    totalEvents: number;
    warningCount: number;
    threshold: number;
    flagged: boolean;
    eventCounts: Record<string, number>;
    tabSwitchCount?: number;
    pasteCount?: number;
    suspiciousEvents?: Array<{
      id: string;
      title: string;
      timestampSec: number;
      formattedTime: string;
      severity: 'low' | 'medium' | 'high';
      reason?: string;
    }>;
  };
  turnReviews: Array<{
    turnIndex: number;
    timestampSec?: number;
    formattedTime?: string;
    stage: string;
    questionAsked: string;
    candidateAnswerSummary: string;
    isWeakAnswer?: boolean;
    scores: {
      relevance?: number | null;
      depth?: number | null;
      correctness?: number | null;
    };
    keyConceptsCovered: string[];
    missingConcepts: string[];
    evaluatorFeedback: string;
    candidate_code?: string;
    code_language?: string;
  }>;
  reportStatus: string;
  transcriptStatus: string;
  interviewState?: string | null;
  verificationDossierId: string;
}

export async function fetchRecruiterLiveToken(sessionId: string): Promise<RecruiterLiveTokenResponse> {
  const res = await apiFetch(`/api/v1/interview-sessions/${sessionId}/recruiter-viewer-token`);
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    const message = err.error || err.detail || `Failed to fetch live monitoring token (${res.status})`;
    const errorObj = new Error(message) as Error & { status_code?: number };
    errorObj.status_code = res.status;
    throw errorObj;
  }
  return res.json();
}

export async function fetchInterviewRecording(sessionId: string): Promise<InterviewRecordingResponse> {
  const res = await apiFetch(`/api/v1/interview-sessions/${sessionId}/recording`);
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    const message = err.error || err.detail || `Failed to fetch recording (${res.status})`;
    const errorObj = new Error(message) as Error & { status_code?: number };
    errorObj.status_code = res.status;
    throw errorObj;
  }
  return res.json();
}

export async function uploadInterviewRecording(
  sessionId: string,
  file: Blob | File,
  durationSec?: number
): Promise<InterviewRecordingResponse> {
  const formData = new FormData();
  formData.append('video', file, `interview-${sessionId}.webm`);
  if (durationSec !== undefined) {
    formData.append('duration_sec', String(durationSec));
  }
  const res = await apiFetch(`/api/v1/interview-sessions/${sessionId}/recording`, {
    method: 'POST',
    body: formData,
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.error || err.detail || `Recording upload failed (${res.status})`);
  }
  return res.json();
}

export async function fetchInterviewReport(sessionId: string): Promise<CandidateEvaluationReport | null> {
  const res = await apiFetch(`/api/v1/interview-sessions/${sessionId}/report`);
  if (!res.ok) {
    if (res.status === 404 || res.status === 409) return null;
    const err = await res.json().catch(() => ({}));
    throw new Error(err.error || err.detail || `Failed to fetch report (${res.status})`);
  }
  return res.json();
}


export interface RecruiterNotification {
  id: string;
  notification_type: string;
  title: string;
  body: string | null;
  payload: {
    session_id?: string;
    job_id?: string;
    candidate_id?: string;
    action_url?: string;
    [key: string]: unknown;
  };
  is_read: boolean;
  created_at: string;
}

export async function fetchRecruiterNotifications(): Promise<RecruiterNotification[]> {
  try {
    const res = await apiFetch('/api/recruiter/notifications');
    if (!res.ok) return [];
    const data = await res.json();
    return Array.isArray(data) ? data : [];
  } catch {
    return [];
  }
}

export async function markRecruiterNotificationsAsRead(notificationIds: string[]): Promise<boolean> {
  if (!notificationIds || notificationIds.length === 0) return true;
  try {
    const res = await apiFetch('/api/recruiter/notifications/mark-read', {
      method: 'POST',
      body: JSON.stringify({ notification_ids: notificationIds }),
    });
    return res.ok;
  } catch {
    return false;
  }
}
