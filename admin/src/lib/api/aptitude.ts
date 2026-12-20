import { apiFetch, apiJson } from './client';

// -----------------------------------------------------------------------------
// APTITUDE & COGNITIVE SCREENING API CONTRACTS & CLIENTS
// -----------------------------------------------------------------------------

export interface AptitudeTemplateSection {
  name: string;
  questionCount: number;
  /** Preferred per-section guidance; the assessment itself uses one overall timer. */
  suggestedMinutes?: number;
  /** Legacy field retained for backward compatibility. */
  timeMinutes?: number;
}

export interface AptitudeTemplate {
  id: string;
  title: string;
  subtitle: string;
  description: string;
  durationMinutes: number;
  totalQuestions: number;
  sections: AptitudeTemplateSection[];
  negativeMarking: boolean;
  proctoringStrictness: string;
  /** Server-enforced integrity thresholds before a session auto-terminates. */
  violationLimits?: { tabSwitch: number; fullscreenExit: number; devtools: number };
  /** `overall` means a single timer covers the whole assessment. */
  timeEnforcement?: 'overall' | 'sectional';
}

export interface AptitudeQuestionPublic {
  id: string;
  index: number;
  section: string;
  topic: string;
  difficulty: string;
  prompt: string;
  options: string[];
  timeRecommendedSeconds: number;
}

export interface AptitudeAnswerRecord {
  selectedOptionIndex?: number | null;
  isMarkedForReview: boolean;
  timeSpentSeconds: number;
  answeredAt?: string;
}

export interface AptitudeSessionData {
  sessionId: string;
  template: AptitudeTemplate;
  templateId?: string;
  templateTitle?: string;
  /** Server-enforced integrity thresholds for this session (also mirrored on `template`). */
  violationLimits?: { tabSwitch: number; fullscreenExit: number; devtools: number };
  questions: AptitudeQuestionPublic[];
  durationSeconds: number;
  startedAt: string;
  expiresAt: string;
  remainingSeconds?: number;
  answers?: Record<string, AptitudeAnswerRecord>;
  status?: string;
  terminatedReason?: string | null;
  telemetry?: {
    tabSwitchCount: number;
    fullscreenExitCount: number;
    devtoolsOpenedCount: number;
    copyPasteAttempts: number;
    unfocusedSeconds?: number;
    violations?: unknown[];
  };
}

export interface AptitudeReviewItem {
  id: string;
  section: string;
  topic: string;
  prompt?: string;
  options?: string[];
  difficulty: string;
  selectedOptionIndex?: number | null;
  correctIndex: number;
  isCorrect: boolean;
  isAttempted: boolean;
  timeSpentSeconds: number;
  explanation: string;
  shortSolution?: string;
  detailedSolution?: string;
  formula?: string;
}

export interface AptitudeScorecard {
  overallScore: number;
  percentile: number;
  totalQuestions: number;
  attempted: number;
  correct: number;
  incorrect: number;
  unanswered: number;
  accuracyPercent: number;
  trustScore: number;
  integrityVerdict?: 'clean' | 'review' | 'flagged';
  speedIndex: string;
  avgSecondsPerQuestion?: number;
  accuracyVsSpeed?: 'fast_accurate' | 'fast_careless' | 'slow_accurate' | 'slow_careless';
  sectionBreakdown: Record<string, { total: number; attempted: number; correct: number; timeSpent: number }>;
  sectionalPercentile?: Record<string, number | null>;
  benchmarkScore?: number;
  radar?: Array<{ pillar: string; score: number; benchmark: number }>;
  deltaVsPrevious?: number | null;
  percentileBasis?: 'norm_pool' | 'insufficient_pool';
  normPoolSize?: number;
  normPoolMin?: number;
  cutoffScore?: number;
  meetsCutoff?: boolean;
  negativeMarking?: boolean;
  penaltyPoints?: number;
  review: AptitudeReviewItem[];
  generatedAt: string;
}

export interface AptitudeReportResponse {
  sessionId: string;
  candidateName: string;
  templateTitle: string;
  startedAt: string;
  completedAt: string;
  status: string;
  telemetry: Record<string, unknown>;
  scorecard: AptitudeScorecard;
  abVariant?: 'A' | 'B';
}

export interface AptitudeAttemptHistory {
  sessionId: string;
  templateTitle: string;
  startedAt: string;
  status: string;
  /** `null` for terminated attempts — no score was produced. */
  score: number | null;
  accuracy: number;
  percentile: number | null;
  percentileBasis?: 'norm_pool' | 'insufficient_pool';
  normPoolSize?: number;
  trustScore: number;
  integrityVerdict?: 'clean' | 'review' | 'flagged';
  speedIndex: string;
  deltaVsPrevious?: number | null;
  terminatedReason?: string | null;
  dataQuality?: { status: string; notice?: string } | null;
}

export interface AptitudeActiveAttempt {
  sessionId: string;
  templateTitle: string;
  startedAt: string;
  expiresAt: string;
  remainingSeconds: number;
  answered: number;
  totalQuestions: number;
}

export interface AptitudeViolationResult {
  ok?: boolean;
  totalTabSwitches?: number;
  totalFullscreenExits?: number;
  totalDevtools?: number;
  totalCopyPaste?: number;
  limits?: { tabSwitch: number; fullscreenExit: number; devtools: number };
  remaining?: { tabSwitch: number; fullscreenExit: number; devtools: number };
  isTerminated?: boolean;
  status?: string;
  error?: string;
}

export async function fetchAptitudeTemplates(): Promise<AptitudeTemplate[] | null> {
  const data = await apiJson<{ templates?: AptitudeTemplate[] }>('/api/aptitude/templates');
  if (!data) return null;
  return Array.isArray(data.templates) ? data.templates : [];
}

export async function startAptitudeSession(templateId: string): Promise<AptitudeSessionData | null> {
  let res: Response;
  try {
    res = await apiFetch('/api/aptitude/sessions/start', {
      method: 'POST',
      body: JSON.stringify({ templateId }),
    });
  } catch {
    return null;
  }
  if (!res.ok) {
    const errData = await res.json().catch(() => ({} as Record<string, unknown>));
    const failure = new Error(
      typeof errData.error === 'string'
        ? errData.error
        : typeof errData.detail === 'string'
          ? errData.detail
          : `Server returned HTTP ${res.status}`,
    ) as Error & { code?: string; activeSessionId?: string };
    if (typeof errData.code === 'string') failure.code = errData.code;
    if (typeof errData.activeSessionId === 'string') failure.activeSessionId = errData.activeSessionId;
    throw failure;
  }
  return await res.json();
}

export async function fetchAptitudeSession(sessionId: string): Promise<AptitudeSessionData | null> {
  if (!sessionId) return null;
  try {
    const res = await apiFetch(`/api/aptitude/sessions/${sessionId}`);
    if (!res.ok) return null;
    return await res.json();
  } catch {
    return null;
  }
}

export async function submitAptitudeAnswer(
  sessionId: string,
  questionId: string,
  selectedOptionIndex: number | null,
  isMarkedForReview: boolean,
  timeSpentSeconds: number
): Promise<boolean> {
  if (!sessionId || !questionId) return false;
  try {
    const res = await apiFetch(`/api/aptitude/sessions/${sessionId}/answer`, {
      method: 'POST',
      body: JSON.stringify({
        questionId,
        selectedOptionIndex,
        isMarkedForReview,
        timeSpentSeconds,
      }),
    });
    return res.ok;
  } catch {
    return false;
  }
}

export async function logAptitudeViolation(
  sessionId: string,
  type: 'TAB_SWITCH' | 'FULLSCREEN_EXIT' | 'DEVTOOLS_OPENED' | 'COPY_PASTE',
  details?: string
): Promise<AptitudeViolationResult> {
  if (!sessionId) return { ok: false, error: 'Missing session id.' };
  try {
    const res = await apiFetch(`/api/aptitude/sessions/${sessionId}/violation`, {
      method: 'POST',
      body: JSON.stringify({ type, details: details || '' }),
    });
    if (!res.ok) {
      const errData = await res.json().catch(() => ({} as Record<string, unknown>));
      return {
        ok: false,
        error: typeof errData.error === 'string'
          ? errData.error
          : typeof errData.detail === 'string'
            ? errData.detail
            : `Server returned HTTP ${res.status}`,
      };
    }
    const data = await res.json();
    return { ok: true, ...data };
  } catch {
    return { ok: false, error: 'Could not reach the server.' };
  }
}

export async function submitAptitudeTest(sessionId: string): Promise<AptitudeScorecard | null> {
  if (!sessionId) return null;
  try {
    const res = await apiFetch(`/api/aptitude/sessions/${sessionId}/submit`, {
      method: 'POST',
    });
    if (!res.ok) return null;
    const data = await res.json();
    return data.scorecard || null;
  } catch {
    return null;
  }
}

export async function logAptitudeEvent(name: 'report_view' | 'retake_click' | 'share_click' | 'pdf_download', sessionId: string): Promise<boolean> {
  try {
    const res = await apiFetch('/api/aptitude/events', {
      method: 'POST',
      body: JSON.stringify({ name, sessionId }),
    });
    return res.ok;
  } catch {
    return false;
  }
}

export async function fetchAptitudeReport(sessionId: string): Promise<AptitudeReportResponse | null> {
  if (!sessionId) return null;
  const res = await apiFetch(`/api/aptitude/sessions/${sessionId}/report`);
  if (!res.ok) {
    const errData = await res.json().catch(() => ({} as Record<string, unknown>));
    const failure = new Error(
      typeof errData.error === 'string'
        ? errData.error
        : typeof errData.detail === 'string'
          ? errData.detail
          : `Report request failed (HTTP ${res.status})`,
    ) as Error & { code?: string; status?: number };
    if (typeof errData.code === 'string') failure.code = errData.code;
    failure.status = res.status;
    throw failure;
  }
  return await res.json();
}

export async function fetchCandidateAptitudeHistory(): Promise<AptitudeAttemptHistory[] | null> {
  const data = await apiJson<{ attempts?: AptitudeAttemptHistory[] }>('/api/candidate/aptitude/history');
  if (!data) return null;
  return Array.isArray(data.attempts) ? data.attempts : [];
}

export async function fetchCandidateAptitudeOverview(): Promise<{
  attempts: AptitudeAttemptHistory[];
  activeAttempts: AptitudeActiveAttempt[];
} | null> {
  const data = await apiJson<{
    attempts?: AptitudeAttemptHistory[];
    activeAttempts?: AptitudeActiveAttempt[];
  }>('/api/candidate/aptitude/history');
  if (!data) return null;
  return {
    attempts: Array.isArray(data.attempts) ? data.attempts : [],
    activeAttempts: Array.isArray(data.activeAttempts) ? data.activeAttempts : [],
  };
}
