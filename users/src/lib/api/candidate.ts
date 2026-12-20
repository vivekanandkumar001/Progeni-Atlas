import { apiFetch, apiJson, getApiUrl } from './client';

/* ------------------------------------------------------------------ types */

export interface CandidateProfile {
  id: string;
  email: string;
  full_name: string;
  fullName?: string;
  academicYear?: string | null;
  collegeName?: string | null;
  githubUrl?: string | null;
  linkedinUrl?: string | null;
  portfolioUrl?: string | null;
  skillsSummary?: string[];
  role: string;
  status: string;
  is_email_verified: boolean;
  avatar_url: string | null;
  headline: string | null;
  phone: string | null;
  bio: string | null;
  course: string | null;
  branch: string | null;
  academic_year: string | null;
  college_name: string | null;
  github_url: string | null;
  linkedin_url: string | null;
  portfolio_url: string | null;
  location: string | null;
  years_experience: number | null;
  created_at: string;
  resume?: CandidateResume | null;
  /** Seeded profile values are blanked server-side and labelled in the UI. */
  isDemoProfile?: boolean;
}

export interface CandidateSkill {
  name: string;
  category: string | null;
  proficiency?: number | null;
  years_experience?: number | null;
  /** 0-5 stars, derived from practice/interview evidence (0 when untested). */
  scoreOutOf5?: number;
  level?: string;
  assessed?: boolean;
  sources?: Array<'interview' | 'practice'>;
  sessionsCount?: number;
  interviewEvidenceCount?: number;
}

export interface CandidateSkillInsight {
  name: string;
  /** 0-100 mark drawn from real and practice interview evidence. */
  score: number;
  level: string;
  /** Which evidence produced the mark: "interview" and/or "practice". */
  sources?: string[];
  evidenceCount?: number;
}

export interface CandidateSkillInsights {
  overallReadinessScore: number | null;
  readinessTier: string;
  competencies: CandidateSkillInsight[];
  skills?: CandidateSkill[];
  recommendedDrills?: Array<{
    title: string;
    category: string;
    estimatedTime: string;
    difficulty: string;
  }>;
}

export interface CandidateResume {
  id: string;
  file_name: string;
  file_size?: number;
  file_size_bytes?: number;
  fileSizeBytes?: number;
  mime_type?: string;
  status?: string;
  secure_url?: string;
  uploaded_at?: string;
  parse_error?: string | null;
  is_active?: boolean;
}

export interface InterviewSession {
  id: string;
  org_id: string;
  job_id: string | null;
  candidate_id: string;
  session_type: string;
  mode?: string | null;
  status: string;
  current_stage: string;
  agent_state: string;
  scheduled_at: string | null;
  duration_minutes: number | null;
  started_at: string | null;
  ended_at: string | null;
  total_score: number | null;
  final_recommendation: string | null;
  /** Real recruiter-scheduled role/company, denormalised onto the session. */
  job_title?: string | null;
  company_name?: string | null;
  roleTitle?: string | null;
  companyName?: string | null;
  /** Present only when a real report/scorecard exists for the session. */
  reportUrl?: string | null;
  isPractice?: boolean;
  /** Seeded/demo sessions are never presented as verified assessments. */
  isDemo?: boolean;
  demoNumber?: number | string | null;
}

export interface PracticeHistoryItem {
  id: string;
  drillId?: string;
  drillTitle: string;
  category: string;
  difficulty: string;
  score: number;
  durationSeconds: number;
  completedAt: string;
  turns?: Array<{
    turnIndex: number;
    question: string;
    answer?: string;
    scores?: {
      relevance?: number;
      depth?: number;
      correctness?: number;
    };
    feedback?: string;
  }>;
}

export interface PracticeInterviewItem {
  sessionId: string;
  roleTitle: string;
  companyName: string;
  status: string;
  scheduledAt?: string;
  completedAt?: string;
  score?: number | null;
  recommendation?: string | null;
  reportUrl?: string;
  lobbyUrl?: string;
  durationMinutes: number;
}

export interface PracticeHistoryData {
  attempts: PracticeHistoryItem[];
  practice_interviews: PracticeInterviewItem[];
  stats: {
    totalDrillsCompleted: number;
    totalPracticeMinutes: number;
    averageScore: number;
    readinessPercentage: number;
    categoryBreakdown?: Record<string, number>;
  };
}

export interface InterviewInvitation {
  id: string;
  session_id: string;
  candidate_id: string;
  status: string;
  message: string | null;
  created_at: string;
  session: InterviewSession | null;
  job_title: string | null;
  org_name: string | null;
}

export interface DemoAllowance {
  userId: string;
  role: string;
  freeDemosTotal: number;
  freeDemosUsed: number;
  freeDemosRemaining: number;
  hasFreeDemoAvailable: boolean;
  demoDurationLimitSeconds: number;
  demoDurationMinutes: number;
  sessionsCount: number;
  updatedAt?: string;
}

export interface CandidateDashboard {
  profile_completion: number;
  has_resume: boolean;
  resume_status: string | null;
  skill_count: number;
  unread_notifications: number;
  upcoming_interviews: InterviewSession[];
  recent_interviews: InterviewSession[];
  demo_allowance?: DemoAllowance;
  demoQuota?: {
    totalAllowed: number;
    completed: number;
    remaining: number;
    maxDurationSeconds?: number;
  };
  free_demos_total?: number;
  free_demos_used?: number;
  free_demos_remaining?: number;
  demo_duration_limit_minutes?: number;
  candidate?: {
    name?: string;
    academicTag?: string;
    status?: string;
    readinessScore?: number;
    /** Human-readable basis for the readiness number (never invented). */
    readinessBasis?: string | null;
    percentileRank?: number;
    growthChange?: number;
  };
  resumeStatus?: {
    fileName?: string;
    sizeBytes?: number;
    status?: string;
    extractedSkills?: string[];
  };
}

export interface DemoQuotaSummary {
  total: number;
  used: number;
  remaining: number;
}

/**
 * Single quota shape from the server: `demoQuota`. The dashboard, wallet and
 * lobby all receive it from one backend resolver, so the UI never reconciles
 * competing legacy fields. Return null when it is missing so the UI shows an
 * empty state instead of inventing "2 free demos".
 */
export function candidateDemoQuota(dashboard: CandidateDashboard | null | undefined): DemoQuotaSummary | null {
  const quota = dashboard?.demoQuota;
  if (!quota || !Number.isFinite(quota.totalAllowed) || !Number.isFinite(quota.remaining)) {
    return null;
  }
  return {
    total: Math.max(0, quota.totalAllowed),
    remaining: Math.max(0, quota.remaining),
    used: Number.isFinite(quota.completed) ? Math.max(0, quota.completed) : Math.max(0, quota.totalAllowed - quota.remaining),
  };
}

export interface ScorecardCompetency {
  competency: string;
  score: number | null;
  weight: number | null;
  evidence: string | null;
  evaluator_comment: string | null;
}

export interface EvaluationParameterScore {
  name: string;
  score: number | null;
  max_score: number;
  weight?: number;
  percentage?: number | null;
  description?: string;
}

export interface SessionScorecard {
  id?: string;
  session_id: string;
  status?: string;
  overall_score: number | null;
  recommendation: string | null;
  executive_summary: string | null;
  strengths: string[];
  concerns: string[];
  model_used?: string | null;
  generated_at?: string | null;
  competencies: ScorecardCompetency[];
  overall_parameter_scores?: EvaluationParameterScore[];
}

export interface CandidateNotification {
  id: string;
  notification_type: string;
  title: string;
  body: string | null;
  payload: Record<string, unknown>;
  is_read: boolean;
  created_at: string;
}

export interface SessionQuestion {
  id: string;
  turn_index: number;
  stage: string;
  prompt_text: string;
  expected_concepts: string[];
  is_ai_generated: boolean;
  candidate_answer?: string | null;
  score?: number | null;
  max_score?: number;
  score_percentage?: number | null;
  scores?: {
    relevance?: number | null;
    depth?: number | null;
    correctness?: number | null;
  } | null;
  parameter_scores?: EvaluationParameterScore[];
  missing_concepts?: string[];
  evaluator_feedback?: string | null;
  ideal_answer?: string | null;
}

/* ------------------------------------------------------------- endpoints */

export function fetchCandidateProfile(): Promise<CandidateProfile | null> {
  return apiJson<CandidateProfile>('/api/candidate/profile');
}

export async function fetchCandidateSkills(options: { skipCache?: boolean } = {}): Promise<CandidateSkill[] | null> {
  const data = await apiJson<any>('/api/candidate/skills', {}, options);
  if (Array.isArray(data)) return data;
  if (data && Array.isArray(data.skills)) return data.skills;
  if (data && Array.isArray(data.competencies)) return data.competencies;
  // A failed request must never be presented as "zero skills".
  return null;
}

export function fetchCandidateResumes(): Promise<CandidateResume[] | null> {
  return apiJson<CandidateResume[]>('/api/candidate/resume');
}

export async function uploadCandidateResumeFile(
  file: File,
): Promise<{ success?: boolean; message?: string; resume?: CandidateResume } & Partial<CandidateResume> | null> {
  const contentType = file.type || 'application/pdf';
  try {
    const presign = await apiJson<{
      success?: boolean;
      mode?: string;
      uploadUrl?: string | null;
      storageKey?: string;
      contentType?: string;
    }>('/api/candidate/resume/presign', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ fileName: file.name, contentType }),
    });

    if (presign?.mode === 'presigned_put' && presign.uploadUrl && presign.storageKey) {
      const putRes = await fetch(presign.uploadUrl, {
        method: 'PUT',
        headers: { 'Content-Type': presign.contentType || contentType },
        body: file,
      });
      if (putRes.ok) {
        return apiJson('/api/candidate/resume', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            fileName: file.name,
            fileSizeBytes: file.size,
            storageKey: presign.storageKey,
          }),
        });
      }
    }
  } catch {
    // Fall back cleanly to direct multipart upload when presigning is not active.
  }

  const formData = new FormData();
  formData.append('file', file);
  return apiJson('/api/candidate/resume', {
    method: 'POST',
    body: formData,
  });
}

export function fetchCandidateDashboard(): Promise<CandidateDashboard | null> {
  return apiJson<CandidateDashboard>('/api/candidate/dashboard');
}

export async function fetchCandidateInterviews(): Promise<InterviewSession[] | null> {
  const data = await apiJson<any>('/api/candidate/interviews');
  if (!data) return null;
  const list = Array.isArray(data) ? data : [...(data.upcoming || []), ...(data.completed || [])];
  if (!Array.isArray(list)) return null;
  return list.map((item) => {
    const id = item.id || item.sessionId || item.session_id || '';
    const config = item.config && typeof item.config === 'object' ? item.config : {};
    const demoNumber = item.demoNumber ?? item.demo_number ?? config.demo_number ?? null;
    return {
      ...item,
      id,
      sessionId: item.sessionId || id,
      scheduled_at: item.scheduled_at || item.scheduledTime || item.scheduledAt || item.completedAt || null,
      duration_minutes: item.duration_minutes ?? item.durationMinutes ?? null,
      total_score: item.total_score ?? item.score ?? null,
      final_recommendation: item.final_recommendation ?? item.recommendation ?? null,
      reportUrl: item.reportUrl || (item.status === 'completed' ? `/candidate/interview/${id}/report` : null),
      isPractice: Boolean(item.isPractice || item.sessionType === 'mock' || item.is_practice),
      isDemo: Boolean(item.isDemo || item.is_demo || demoNumber || config.is_demo || item.sessionType === 'demo'),
      demoNumber,
    } as InterviewSession;
  });
}

export async function fetchCandidatePracticeHistory(): Promise<PracticeHistoryData | null> {
  const data = await apiJson<any>('/api/candidate/practice/history');
  if (!data || data.success === false) return null;
  return {
    attempts: Array.isArray(data.attempts) ? data.attempts : [],
    practice_interviews: Array.isArray(data.practice_interviews) ? data.practice_interviews : [],
    stats: data.stats || {
      totalDrillsCompleted: 0,
      totalPracticeMinutes: 0,
      averageScore: 0,
      readinessPercentage: 0,
    },
  };
}

export function fetchCandidateSkillInsights(): Promise<CandidateSkillInsights | null> {
  return apiJson<CandidateSkillInsights>('/api/candidate/skill-insights');
}

export function fetchCandidateInvitations(): Promise<InterviewInvitation[] | null> {
  return apiJson<InterviewInvitation[]>('/api/candidate/invitations');
}

export async function fetchCandidateNotifications(): Promise<CandidateNotification[] | null> {
  const data = await apiJson<any>('/api/candidate/notifications');
  if (Array.isArray(data)) return data;
  if (data && Array.isArray(data.notifications)) return data.notifications;
  return null;
}

export async function markCandidateNotificationsAsRead(notificationIds: string[]): Promise<boolean> {
  if (!notificationIds || notificationIds.length === 0) return true;
  try {
    const res = await apiFetch('/api/candidate/notifications/mark-read', {
      method: 'POST',
      body: JSON.stringify({ notification_ids: notificationIds }),
    });
    return res.ok;
  } catch {
    return false;
  }
}

export function fetchSessionScorecard(sessionId: string | null | undefined): Promise<SessionScorecard | null> {
  if (!sessionId) return Promise.resolve(null);
  return apiJson<SessionScorecard>(`/api/v1/interview-sessions/${sessionId}/scorecard`);
}

export interface CompetencyScore {
  id: string;
  label: string;
  score: number;
  sessions: number;
  benchmark: number;
  evidence?: string;
  rawNames?: string[];
}

export interface CompetencyProfile {
  competencies: CompetencyScore[];
  scoredSessions: number;
  totalSessions: number;
  strongest: CompetencyScore | null;
  weakest: CompetencyScore | null;
  taxonomy?: Array<{ id: string; label: string; benchmark: number }>;
}

/** Canonical competency profile aggregated server-side from interview scorecards. */
export function fetchCompetencyProfile(): Promise<CompetencyProfile | null> {
  return apiJson<CompetencyProfile>('/api/candidate/competencies');
}

export function fetchSession(sessionId: string | null | undefined): Promise<InterviewSession | null> {
  if (!sessionId) return Promise.resolve(null);
  return apiJson<InterviewSession>(`/api/v1/interview-sessions/${sessionId}`);
}

/**
 * The questions asked during a session. The candidate's own answers, per-turn
 * evaluator scores and audio clips are NOT returned by this endpoint, so a UI
 * built on it must not display them.
 */
export function fetchSessionQuestions(sessionId: string | null | undefined): Promise<SessionQuestion[] | null> {
  if (!sessionId) return Promise.resolve(null);
  return apiJson<SessionQuestion[]>(`/api/v1/interview-sessions/${sessionId}/questions`);
}

export interface CreatePracticeInterviewPayload {
  job_role: string;
  job_description?: string;
  file?: File;
}

export interface PracticeInterviewResult {
  session_id: string;
  job_id: string;
  target_url: string;
  status: string;
}

export async function createPracticeInterview(
  payload: CreatePracticeInterviewPayload
): Promise<PracticeInterviewResult> {
  let body: BodyInit;
  const headers: Record<string, string> = {};

  if (payload.file) {
    const formData = new FormData();
    formData.append('file', payload.file);
    formData.append('job_role', payload.job_role);
    body = formData;
  } else {
    body = JSON.stringify({
      job_role: payload.job_role,
      job_description: payload.job_description || '',
    });
    headers['Content-Type'] = 'application/json';
  }

  const res = await apiFetch('/api/candidate/practice-interview', {
    method: 'POST',
    body,
    headers,
  });

  if (!res.ok) {
    let errMessage = `Server returned HTTP ${res.status}`;
    try {
      const errData = await res.json();
      if (errData && typeof errData.error === 'string') {
        errMessage = errData.error;
      } else if (errData && typeof errData.detail === 'string') {
        errMessage = errData.detail;
      } else if (errData && typeof errData.message === 'string') {
        errMessage = errData.message;
      }
    } catch {
      // ignore json parse error
    }
    const requestId = res.status >= 500 ? res.headers.get('X-Request-ID') : null;
    if (requestId) errMessage = `${errMessage} (request ID: ${requestId})`;
    throw new Error(errMessage);
  }

  return (await res.json()) as PracticeInterviewResult;
}

export interface PracticeJobRoleOptions {
  roles: string[];
}

/**
 * Role suggestions for the practice setup dropdown, sourced from live job
 * postings plus the candidate's own past target roles (never a hardcoded enum).
 * The candidate can always type a role that is not in this list.
 */
export async function fetchPracticeJobRoles(): Promise<string[]> {
  const data = await apiJson<PracticeJobRoleOptions>('/api/candidate/practice/job-roles');
  return data?.roles ?? [];
}

export interface SuggestedJobDescription {
  job_description: string;
  source: 'job_posting' | 'ai_generated' | string;
  job_title?: string | null;
  company_name?: string | null;
}

/**
 * Ask the backend to draft a job description for a typed role. The backend reuses
 * a matching live job posting when available and otherwise generates the text on
 * demand; it never returns a canned/templated description.
 */
export async function suggestPracticeJobDescription(jobRole: string): Promise<SuggestedJobDescription> {
  const res = await apiFetch('/api/candidate/practice/suggest-jd', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ job_role: jobRole }),
  });

  if (!res.ok) {
    let errMessage = `Server returned HTTP ${res.status}`;
    try {
      const errData = await res.json();
      if (errData && typeof errData.error === 'string') {
        errMessage = errData.error;
      } else if (errData && typeof errData.detail === 'string') {
        errMessage = errData.detail;
      }
    } catch {
      // ignore json parse error
    }
    throw new Error(errMessage);
  }

  return (await res.json()) as SuggestedJobDescription;
}
