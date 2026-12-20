/**
 * One interviewer, one experience contract - client mirror of
 * `backend/core/experience.py`.
 *
 * Voice, proctoring and the code sandbox are capabilities of a single video
 * interviewer, so the room renders one gate instead of three unrelated
 * statuses. The server is authoritative; this module only types the snapshot
 * and provides pure display helpers.
 */

export type ExperienceCapability = 'media' | 'voice' | 'proctoring' | 'sandbox';
export type ExperienceStatus = 'unknown' | 'healthy' | 'degraded' | 'failed';
export type ExperienceGateName = 'open' | 'degraded' | 'paused';
export type ExperiencePolicy = 'recoverable' | 'strict';

export interface ExperienceCapabilityState {
  capability: ExperienceCapability;
  status: ExperienceStatus;
  reason: string;
  updatedAtMs: number;
  failures: number;
  recoveries: number;
}

export interface ExperienceSnapshot {
  sessionId: string;
  stage: string;
  gate: ExperienceGateName;
  policy: ExperiencePolicy;
  scoreMultiplier: number;
  experienceScore: number;
  blockedBy: ExperienceCapability[];
  capabilities: Record<ExperienceCapability, ExperienceCapabilityState>;
  eventCount: number;
  updatedAtMs: number;
  scoreBeforeGate?: number;
}

export const CRITICAL_CAPABILITIES: ExperienceCapability[] = ['media', 'voice', 'proctoring'];

const CODING_STAGE_HINTS = ['cod', 'sandbox', 'whiteboard', 'technical core'];

export function normalizeStage(stage?: string | null): 'coding' | 'interview' {
  const value = String(stage || '').trim().toLowerCase();
  return CODING_STAGE_HINTS.some((hint) => value.includes(hint)) ? 'coding' : 'interview';
}

export function isExperienceSnapshot(value: unknown): value is ExperienceSnapshot {
  if (!value || typeof value !== 'object') return false;
  const gate = (value as { gate?: unknown }).gate;
  return gate === 'open' || gate === 'degraded' || gate === 'paused';
}

export interface ExperienceGateCopy {
  title: string;
  detail: string;
  tone: 'ok' | 'warn' | 'danger';
}

const CAPABILITY_LABELS: Record<ExperienceCapability, string> = {
  media: 'Camera / microphone',
  voice: 'Interviewer voice',
  proctoring: 'Proctoring signal',
  sandbox: 'Code sandbox',
};

export function describeExperienceGate(
  snapshot: ExperienceSnapshot | null,
): ExperienceGateCopy {
  if (!snapshot) {
    return {
      title: 'Interviewer health',
      detail: 'Waiting for the first capability report.',
      tone: 'ok',
    };
  }
  if (snapshot.gate === 'paused') {
    const blocked = (snapshot.blockedBy || [])
      .map((name) => CAPABILITY_LABELS[name] || name)
      .join(', ');
    return {
      title: 'Interview paused',
      detail: blocked
        ? `${blocked} failed. The session is paused until it recovers - nothing is scored silently.`
        : 'A critical capability failed. The session is paused until it recovers.',
      tone: 'danger',
    };
  }
  if (snapshot.gate === 'degraded') {
    return {
      title: 'Interview running with warnings',
      detail: 'A capability is degraded. Integrity counters are disclosed to the hiring team, not auto-scored.',
      tone: 'warn',
    };
  }
  return {
    title: 'Interviewer healthy',
    detail: 'Voice, media and proctoring are reporting healthy.',
    tone: 'ok',
  };
}

/**
 * Apply the all-or-nothing gate client-side for display only. The server
 * remains authoritative for the final dossier score.
 */
export function applyExperienceGate(
  score: number | null,
  snapshot: ExperienceSnapshot | null,
): { score: number | null; experienceScore: number; zeroed: boolean; reason: string } {
  const multiplier = snapshot ? Number(snapshot.scoreMultiplier ?? 1) : 1;
  const zeroed = multiplier <= 0;
  const reason = zeroed
    ? `Experience gate closed: ${(snapshot?.blockedBy || []).join(', ') || 'critical capability failed'}`
    : '';
  if (score === null) {
    return { score: null, experienceScore: zeroed ? 0 : 100, zeroed, reason };
  }
  return {
    score: zeroed ? 0 : score,
    experienceScore: zeroed ? 0 : 100,
    zeroed,
    reason,
  };
}
