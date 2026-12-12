'use client';

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import {
  AlertTriangle,
  BarChart3,
  Brain,
  CheckCircle2,
  Clock,
  Gauge,
  Layers,
  Search,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Target,
  TrendingUp,
  Users,
  X,
  XCircle,
  Zap,
} from 'lucide-react';
import {
  Card,
  CardHeader,
  EmptyState,
  ErrorBanner,
  PageHeader,
  Pill,
  RefreshButton,
  StatCard,
  StatSkeleton,
} from '@/components/super-admin/ui';
import { Skeleton } from '@/components/ui';
import { formatDateTime, formatIstSchedule, formatNumber, saFetch } from '@/lib/super-admin';
import { TimeSeriesChart } from '@/components/super-admin/charts/TimeSeriesChart';

/* ------------------------------------------------------------------- types */

type AptitudeTemplateSection = {
  name: string;
  questionCount: number;
  suggestedMinutes: number;
};

type AptitudeTemplate = {
  id: string;
  title: string;
  subtitle?: string | null;
  description?: string | null;
  durationMinutes: number;
  totalQuestions: number;
  sections: AptitudeTemplateSection[];
  negativeMarking: boolean;
  proctoringStrictness?: string | null;
  exposureCapPerUser: number;
  violationLimits: { tabSwitch?: number; fullscreenExit?: number; devtools?: number };
  benchmarkScore: number;
  cutoffScore?: number;
  blueprintTags: string[];
  version?: number;
  difficultyMix?: Record<string, number>;
  anchorItems?: string[];
};

type RecentAttempt = {
  sessionId: string | null;
  candidateId: string | null;
  candidateName: string;
  candidateEmail?: string | null;
  templateId: string | null;
  templateTitle: string;
  status: string;
  overallScore?: number | null;
  accuracyPercent?: number | null;
  percentile?: number | null;
  trustScore?: number | null;
  integrityVerdict?: string | null;
  attempted?: number | null;
  correct?: number | null;
  startedAt?: string | null;
  completedAt?: string | null;
  durationMinutes?: number | null;
  terminatedReason?: string | null;
};

type AptitudeOverview = {
  success: boolean;
  days: number;
  generatedAt: string;
  templates: AptitudeTemplate[];
  kpis: {
    attempts: number;
    completed: number;
    inProgress: number;
    terminated: number;
    uniqueCandidates: number;
    completionRate: number;
    avgScore: number | null;
    avgAccuracy: number | null;
    avgPercentile: number | null;
    avgTrustScore: number | null;
    passRate: number | null;
    dropOutRate: number | null;
    avgDurationMinutes: number | null;
  };
  statusBreakdown: { status: string; count: number }[];
  templateBreakdown: {
    templateId: string;
    title: string;
    attempts: number;
    completed: number;
    avgScore: number | null;
    avgAccuracy: number | null;
  }[];
  sectionPerformance: {
    section: string;
    total: number;
    attempted: number;
    correct: number;
    accuracy: number;
    avgSeconds: number;
  }[];
  integrity: {
    verdicts: { verdict: string; count: number }[];
    violations: { tabSwitch: number; fullscreenExit: number; devtools: number; copyPaste: number };
    breaches?: { tabSwitch: number; fullscreenExit: number; devtools: number };
  };
  events: { name: string; count: number }[];
  daily: { date: string; started: number; completed: number }[];
  scoreDistribution: { bucket: string; count: number }[];
  trends: { windowStarted: number; previousWindowStarted: number; attemptsDeltaPct: number | null };
  recentAttempts: RecentAttempt[];
};

type TabId = 'overview' | 'attempts' | 'bank' | 'analytics' | 'explorer';

type AptitudeBankStats = {
  staticSeed: number;
  generated: number;
  total: number;
  target: number;
  parameterizedFamilies: number;
  scheduleHoursIst?: number[];
  reusePolicy?: { maxItemExposure: number; minDaysBetweenRepeats: number; minPapersBetweenRepeats: number };
  sectionTargets?: {
    section: string;
    count: number;
    static: number;
    generated: number;
    families: number;
    target: number;
    coverage: number;
    status: string;
  }[];
  bankByDifficulty?: { difficulty: string; n: number }[];
  usage: { totalUsageEvents?: number; uniqueItemsServed?: number; uniqueUsersPracticed?: number };
  generatedBySection: { section: string; n: number }[];
  generatedByDifficulty: { difficulty: string; n: number }[];
  settings: {
    lastRunDate?: string | null;
    lastFailureDate?: string | null;
    lastResult?: { accepted?: number; rejected?: number; at?: string; status?: string } | null;
    dailyBatch?: number;
  } | null;
};

type AptitudeQuestionItem = {
  id: string;
  source: 'static' | 'generated' | 'family';
  section?: string | null;
  topic?: string | null;
  difficulty?: string | null;
  prompt?: string | null;
  options?: string[];
  correctIndex?: number | null;
  correctAnswer?: string | null;
  shortSolution?: string | null;
  detailedSolution?: string | null;
  explanation?: string | null;
  formula?: string | null;
  timeRecommendedSeconds?: number | null;
  tags?: string[];
  createdAt?: string | null;
  timesServed?: number;
  status?: string | null;
  statusReason?: string | null;
  attempts?: number | null;
  pValue?: number | null;
  discrimination?: number | null;
  irtDifficulty?: number | null;
  flag?: string | null;
};

type QuestionExplorerResponse = {
  success: boolean;
  counts: { static: number; generated: number; families: number; all: number };
  total: number;
  page: number;
  limit: number;
  items: AptitudeQuestionItem[];
};

const APTITUDE_SECTIONS = [
  'Quantitative',
  'Logical',
  'Verbal',
  'Data Interpretation',
  'Abstract',
];

const SOURCE_TONE: Record<string, 'cyan' | 'emerald' | 'violet'> = {
  static: 'cyan',
  generated: 'emerald',
  family: 'violet',
};

const SECTION_COLORS: Record<string, string> = {
  Quantitative: 'bg-cyan-500',
  Logical: 'bg-violet-500',
  Verbal: 'bg-emerald-500',
  'Data Interpretation': 'bg-amber-500',
  Abstract: 'bg-rose-500',
};

type ItemStat = {
  itemId: string;
  familyId?: string | null;
  section?: string | null;
  topic?: string | null;
  difficulty?: string | null;
  served: number;
  attempts: number;
  correct: number;
  pValue: number | null;
  discrimination: number | null;
  irtDifficulty?: number | null;
  avgSeconds: number | null;
  flag?: string | null;
  updatedAt?: string | null;
};

type ItemStatsResponse = {
  success: boolean;
  summary: {
    sessionsProcessed?: number;
    items?: number;
    flagged?: number;
    lowExposure?: number;
    avgDiscrimination?: number | null;
    reliability?: {
      bestKr20?: number | null;
      note?: string;
      minSessionsPerForm?: number;
      forms?: Array<{ paperHash: string; sessions: number; items: number; kr20: number }>;
    } | null;
    irt?: {
      status?: string;
      model?: string;
      persons?: number;
      items?: number;
      converged?: boolean;
      minResponsesPerItem?: number;
      reason?: string;
      note?: string;
    } | null;
    computedAt?: string;
  } | null;
  counts: { total: number; calibrated: number; flagged: number; lowExposure: number };
  distributions?: {
    exposure: { band: string; count: number }[];
    pValue: { band: string; count: number }[];
    discrimination: { band: string; count: number }[];
  };
  total: number;
  page: number;
  limit: number;
  items: ItemStat[];
};

/* ----------------------------------------------------------------- helpers */

const STATUS_TONE: Record<string, 'emerald' | 'cyan' | 'rose' | 'amber' | 'neutral'> = {
  completed: 'emerald',
  in_progress: 'cyan',
  terminated: 'rose',
  expired: 'amber',
};

const VERDICT_TONE: Record<string, 'emerald' | 'amber' | 'rose' | 'neutral'> = {
  clean: 'emerald',
  review: 'amber',
  flagged: 'rose',
};

const VERDICT_BAR: Record<string, string> = {
  clean: 'bg-emerald-500',
  review: 'bg-amber-500',
  flagged: 'bg-rose-500',
};

const STATUS_LABEL: Record<string, string> = {
  completed: 'Completed',
  in_progress: 'In progress',
  terminated: 'Terminated',
  expired: 'Expired',
};

function pct(value: number | null | undefined, suffix = '%'): string {
  return value == null ? '—' : `${value}${suffix}`;
}

/* ------------------------------------------------------- question explorer */

function QuestionDetailDrawer({
  item,
  stats = null,
  loading = false,
  message = null,
  onClose,
  onStatusChanged,
}: {
  item: AptitudeQuestionItem;
  stats?: ItemStat | null;
  loading?: boolean;
  message?: string | null;
  onClose: () => void;
  onStatusChanged?: () => void;
}) {
  const [itemStatus, setItemStatus] = useState(item.status || 'active');
  const [statusReason, setStatusReason] = useState('');
  const [statusBusy, setStatusBusy] = useState(false);
  const [statusMsg, setStatusMsg] = useState<string | null>(null);

  useEffect(() => {
    setItemStatus(item.status || 'active');
    setStatusReason('');
    setStatusMsg(null);
  }, [item]);

  const updateStatus = useCallback(
    async (status: string) => {
      setStatusBusy(true);
      setStatusMsg(null);
      try {
        await saFetch(`/api/super-admin/aptitude/questions/${encodeURIComponent(item.id)}/status`, {
          method: 'PATCH',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ status, reason: statusReason.trim() }),
        });
        setItemStatus(status);
        setStatusMsg(
          status === 'retired'
            ? 'Item retired — it will no longer be assembled into new papers.'
            : status === 'review'
              ? 'Item marked for review.'
              : 'Item restored to active.'
        );
        onStatusChanged?.();
      } catch (e) {
        setStatusMsg(e instanceof Error ? e.message : 'Unable to update item status.');
      } finally {
        setStatusBusy(false);
      }
    },
    [item.id, statusReason, onStatusChanged]
  );

  return (
    <div className="fixed inset-0 z-50 flex">
      <button
        type="button"
        aria-label="Close question details"
        onClick={onClose}
        className="flex-1 cursor-pointer bg-black/50"
      />
      <aside className="h-full w-full max-w-xl overflow-y-auto border-l border-line bg-surface p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-3 border-b border-line pb-4">
          <div className="flex flex-wrap items-center gap-1.5">
            <Pill tone={SOURCE_TONE[item.source] ?? 'neutral'}>{item.source}</Pill>
            <Pill tone="neutral">{item.section ?? 'General'}</Pill>
            <Pill tone={item.difficulty === 'hard' ? 'rose' : item.difficulty === 'easy' ? 'emerald' : 'amber'}>
              {item.difficulty ?? 'medium'}
            </Pill>
            {stats?.flag && <Pill tone={FLAG_TONE[stats.flag] ?? 'neutral'}>{stats.flag.replace(/_/g, ' ')}</Pill>}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close question details"
            className="cursor-pointer rounded-lg border border-line bg-surface-2 p-1.5 text-ink-muted transition-colors hover:text-ink"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 space-y-4">
          {loading && <Skeleton className="h-20 w-full rounded-xl" />}
          {message && (
            <div className="rounded-xl border border-accent-amber/30 bg-accent-amber/10 p-3 text-xs text-accent-amber">
              {message}
            </div>
          )}

          {item.prompt ? (
            <div>
              <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Question</p>
              <p className="mt-1 whitespace-pre-line text-sm leading-relaxed text-ink">{item.prompt}</p>
            </div>
          ) : !loading ? (
            <div className="rounded-xl border border-line bg-inset p-3 text-xs text-ink-muted">
              {item.source === 'family'
                ? 'Parameterized family: a fresh question is generated at runtime from randomized parameters.'
                : 'Question text is unavailable for this item.'}
            </div>
          ) : null}

          {item.options && item.options.length > 0 ? (
            <div>
              <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Options</p>
              <div className="mt-1.5 space-y-1.5">
                {item.options.map((option, idx) => {
                  const isCorrect = idx === item.correctIndex;
                  return (
                    <div
                      key={idx}
                      className={`flex items-start gap-2 rounded-xl border px-3 py-2 text-xs ${
                        isCorrect
                          ? 'border-emerald-500/40 bg-emerald-500/10 text-ink'
                          : 'border-line bg-inset text-ink-muted'
                      }`}
                    >
                      <span className={`font-mono font-bold ${isCorrect ? 'text-accent-emerald' : 'text-ink-faint'}`}>
                        {String.fromCharCode(65 + idx)}.
                      </span>
                      <span className="flex-1">{option}</span>
                      {isCorrect && <span className="text-[10px] font-bold uppercase text-accent-emerald">correct</span>}
                    </div>
                  );
                })}
              </div>
            </div>
          ) : !loading ? (
            <div className="rounded-xl border border-line bg-inset p-3 text-xs text-ink-muted">
              Options are generated at runtime from this family&apos;s parameters.
            </div>
          ) : null}

          {item.correctAnswer && (
            <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/5 p-3">
              <p className="text-[10px] font-bold uppercase tracking-wider text-accent-emerald">Correct Answer</p>
              <p className="mt-1 text-sm font-semibold text-ink">{item.correctAnswer}</p>
            </div>
          )}

          {/* Lifecycle governance: retire / review / restore (audited server-side) */}
          <div className="rounded-xl border border-line bg-inset p-3">
            <div className="flex items-center justify-between gap-2">
              <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Lifecycle status</p>
              <Pill tone={itemStatus === 'retired' ? 'rose' : itemStatus === 'review' ? 'amber' : 'emerald'}>
                {itemStatus}
              </Pill>
            </div>
            {item.statusReason && (
              <p className="mt-1 text-[10px] text-ink-faint">Last reason: {item.statusReason}</p>
            )}
            {itemStatus !== 'retired' ? (
              <>
                <input
                  value={statusReason}
                  onChange={(e) => setStatusReason(e.target.value)}
                  placeholder="Retirement reason (min 10 characters)…"
                  aria-label="Retirement reason"
                  className="mt-2 w-full rounded-lg border border-line bg-surface px-2.5 py-1.5 text-xs text-ink outline-none focus:border-cyan-500"
                />
                <div className="mt-2 flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={() => void updateStatus('retired')}
                    disabled={statusBusy || statusReason.trim().length < 10}
                    className="cursor-pointer rounded-lg border border-rose-500/30 bg-rose-500/10 px-3 py-1.5 text-[11px] font-bold text-accent-rose transition-colors hover:bg-rose-500/20 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    Retire item
                  </button>
                  <button
                    type="button"
                    onClick={() => void updateStatus('review')}
                    disabled={statusBusy}
                    className="cursor-pointer rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-1.5 text-[11px] font-bold text-accent-amber transition-colors hover:bg-amber-500/20 disabled:cursor-not-allowed disabled:opacity-40"
                  >
                    Mark for review
                  </button>
                </div>
              </>
            ) : (
              <button
                type="button"
                onClick={() => void updateStatus('active')}
                disabled={statusBusy}
                className="mt-2 cursor-pointer rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-3 py-1.5 text-[11px] font-bold text-accent-emerald transition-colors hover:bg-emerald-500/20 disabled:cursor-not-allowed disabled:opacity-40"
              >
                Restore to active
              </button>
            )}
            {statusMsg && <p className="mt-2 text-[10px] text-accent-cyan">{statusMsg}</p>}
          </div>

          {item.shortSolution && (
            <div className="rounded-xl border border-line bg-inset p-3">
              <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Short Solution</p>
              <p className="mt-1 whitespace-pre-line text-xs leading-relaxed text-ink-muted">{item.shortSolution}</p>
            </div>
          )}

          {(item.detailedSolution || item.explanation) && (
            <div className="rounded-xl border border-line bg-inset p-3">
              <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Detailed Solution</p>
              <p className="mt-1 whitespace-pre-line text-xs leading-relaxed text-ink-muted">
                {item.detailedSolution || item.explanation}
              </p>
            </div>
          )}

          {item.formula && (
            <div className="rounded-xl border border-accent-cyan/30 bg-accent-cyan/5 p-3">
              <p className="text-[10px] font-bold uppercase tracking-wider text-accent-cyan">Formula / Rule</p>
              <p className="mt-1 font-mono text-xs text-ink">{item.formula}</p>
            </div>
          )}

          <div className="grid grid-cols-2 gap-2 text-[11px]">
            <div className="rounded-lg bg-inset p-2.5">
              <p className="text-[9px] uppercase text-ink-faint">Item ID</p>
              <p className="mt-0.5 truncate font-mono text-ink" title={item.id}>{item.id}</p>
            </div>
            <div className="rounded-lg bg-inset p-2.5">
              <p className="text-[9px] uppercase text-ink-faint">Topic</p>
              <p className="mt-0.5 truncate text-ink" title={item.topic ?? ''}>{item.topic ?? '—'}</p>
            </div>
            <div className="rounded-lg bg-inset p-2.5">
              <p className="text-[9px] uppercase text-ink-faint">{stats ? 'Avg time / attempt' : 'Recommended time'}</p>
              <p className="mt-0.5 tabular-nums text-ink">
                {stats ? (stats.avgSeconds != null ? `${stats.avgSeconds}s` : '—') : item.timeRecommendedSeconds ? `${item.timeRecommendedSeconds}s` : '—'}
              </p>
            </div>
            <div className="rounded-lg bg-inset p-2.5">
              <p className="text-[9px] uppercase text-ink-faint">Times served</p>
              <p className="mt-0.5 tabular-nums text-ink">{stats ? stats.served : item.timesServed ?? 0}×</p>
            </div>
            {stats && (
              <>
                <div className="rounded-lg bg-inset p-2.5">
                  <p className="text-[9px] uppercase text-ink-faint">Attempts / correct</p>
                  <p className="mt-0.5 tabular-nums text-ink">{stats.attempts} / {stats.correct}</p>
                </div>
                <div className="rounded-lg bg-inset p-2.5">
                  <p className="text-[9px] uppercase text-ink-faint">Correct rate (p-value)</p>
                  <p className="mt-0.5 tabular-nums text-ink">{stats.pValue != null ? `${(stats.pValue * 100).toFixed(1)}%` : '—'}</p>
                </div>
                <div className="rounded-lg bg-inset p-2.5">
                  <p className="text-[9px] uppercase text-ink-faint">Discrimination</p>
                  <p className="mt-0.5 tabular-nums text-ink">{stats.discrimination != null ? stats.discrimination.toFixed(3) : 'Needs ≥ 8 attempts'}</p>
                </div>
                <div className="rounded-lg bg-inset p-2.5">
                  <p className="text-[9px] uppercase text-ink-faint">IRT difficulty (b)</p>
                  <p className="mt-0.5 tabular-nums text-ink">{stats.irtDifficulty != null ? stats.irtDifficulty.toFixed(2) : 'Insufficient data'}</p>
                </div>
                <div className="rounded-lg bg-inset p-2.5">
                  <p className="text-[9px] uppercase text-ink-faint">Family</p>
                  <p className="mt-0.5 truncate font-mono text-ink" title={stats.familyId ?? ''}>{stats.familyId ?? '—'}</p>
                </div>
              </>
            )}
          </div>
        </div>
      </aside>
    </div>
  );
}

function QuestionExplorer() {
  const [items, setItems] = useState<AptitudeQuestionItem[]>([]);
  const [counts, setCounts] = useState<QuestionExplorerResponse['counts'] | null>(null);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [source, setSource] = useState('all');
  const [section, setSection] = useState('all');
  const [difficulty, setDifficulty] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');
  const [search, setSearch] = useState('');
  const [appliedSearch, setAppliedSearch] = useState('');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selected, setSelected] = useState<AptitudeQuestionItem | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      params.set('page', String(page));
      params.set('limit', '15');
      if (source !== 'all') params.set('source', source);
      if (section !== 'all') params.set('section', section);
      if (difficulty !== 'all') params.set('difficulty', difficulty);
      if (statusFilter !== 'all') params.set('status', statusFilter);
      if (appliedSearch.trim()) params.set('q', appliedSearch.trim());
      const body = await saFetch<QuestionExplorerResponse>(
        `/api/super-admin/aptitude/questions?${params.toString()}`
      );
      setItems(body.items ?? []);
      setCounts(body.counts ?? null);
      setTotal(body.total ?? 0);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load questions.');
    } finally {
      setLoading(false);
    }
  }, [page, source, section, difficulty, statusFilter, appliedSearch]);

  useEffect(() => {
    void load();
  }, [load]);

  const totalPages = Math.max(1, Math.ceil(total / 15));
  const selectClass =
    'cursor-pointer rounded-xl border border-line bg-inset px-3 py-2 text-xs font-semibold text-ink outline-none transition-colors hover:border-line-strong';

  return (
    <>
      <Card className="p-6">
        <CardHeader
          title="Question Explorer"
          subtitle="Every aptitude item with options, correct answer and short / detailed solutions"
          icon={Brain}
          action={
            counts ? (
              <div className="flex flex-wrap gap-1.5">
                <Pill tone="neutral">{counts.all} total</Pill>
                <Pill tone="cyan">{counts.static} static</Pill>
                <Pill tone="emerald">{counts.generated} LLM</Pill>
                <Pill tone="violet">{counts.families} families</Pill>
              </div>
            ) : null
          }
        />

        {/* Filters */}
        <div className="mt-4 flex flex-wrap items-center gap-2">
          <select
            value={source}
            onChange={(e) => { setSource(e.target.value); setPage(1); }}
            aria-label="Filter by source"
            className={selectClass}
          >
            <option value="all">All sources</option>
            <option value="generated">LLM bank</option>
            <option value="static">Static seed</option>
            <option value="families">Families</option>
          </select>
          <select
            value={section}
            onChange={(e) => { setSection(e.target.value); setPage(1); }}
            aria-label="Filter by section"
            className={selectClass}
          >
            <option value="all">All sections</option>
            {APTITUDE_SECTIONS.map((s) => (
              <option key={s} value={s}>{s}</option>
            ))}
          </select>
          <select
            value={difficulty}
            onChange={(e) => { setDifficulty(e.target.value); setPage(1); }}
            aria-label="Filter by difficulty"
            className={selectClass}
          >
            <option value="all">All difficulties</option>
            <option value="easy">Easy</option>
            <option value="medium">Medium</option>
            <option value="hard">Hard</option>
          </select>
          <select
            value={statusFilter}
            onChange={(e) => { setStatusFilter(e.target.value); setPage(1); }}
            aria-label="Filter by lifecycle status"
            className={selectClass}
          >
            <option value="all">All statuses</option>
            <option value="active">Active</option>
            <option value="review">Review</option>
            <option value="retired">Retired</option>
          </select>
          <div className="flex min-w-[200px] flex-1 items-center gap-2 rounded-xl border border-line bg-inset px-3 py-1.5">
            <Search className="h-3.5 w-3.5 shrink-0 text-ink-faint" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') { setAppliedSearch(search); setPage(1); }
              }}
              placeholder="Search prompt, topic or answer… (Enter)"
              aria-label="Search questions"
              className="w-full bg-transparent text-xs text-ink outline-none placeholder:text-ink-faint"
            />
            {search && (
              <button
                type="button"
                onClick={() => { setSearch(''); setAppliedSearch(''); setPage(1); }}
                aria-label="Clear search"
                className="cursor-pointer text-ink-faint hover:text-ink"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
          <RefreshButton onClick={load} loading={loading} label="Refresh questions" />
        </div>

        {error && <div className="mt-4"><ErrorBanner message={error} /></div>}

        {/* List */}
        <div className="mt-4 divide-y divide-line/60">
          {loading && items.length === 0 ? (
            <div className="space-y-2 py-4">
              <Skeleton className="h-16 w-full rounded-xl" />
              <Skeleton className="h-16 w-full rounded-xl" />
              <Skeleton className="h-16 w-full rounded-xl" />
            </div>
          ) : items.length === 0 ? (
            <EmptyState
              title="No questions match these filters"
              hint="Try a different section, difficulty, source or search term."
              icon={Brain}
            />
          ) : (
            items.map((item) => (
              <button
                key={`${item.source}-${item.id}`}
                type="button"
                onClick={() => setSelected(item)}
                className="flex w-full cursor-pointer items-start gap-3 py-3 text-left transition-colors hover:bg-surface-2/60"
              >
                <div className="flex flex-1 flex-col gap-1.5">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Pill tone={SOURCE_TONE[item.source] ?? 'neutral'}>{item.source}</Pill>
                    <Pill tone="neutral">{item.section ?? 'General'}</Pill>
                    <Pill tone={item.difficulty === 'hard' ? 'rose' : item.difficulty === 'easy' ? 'emerald' : 'amber'}>
                      {item.difficulty ?? 'medium'}
                    </Pill>
                    {item.status && item.status !== 'active' && (
                      <Pill tone={item.status === 'retired' ? 'rose' : 'amber'}>{item.status}</Pill>
                    )}
                    <span className="font-mono text-[10px] text-ink-faint">{item.id}</span>
                  </div>
                  <p className="line-clamp-2 text-xs text-ink-muted">
                    {item.prompt || `${item.topic} — parameterized family (item generated at runtime)`}
                  </p>
                  {item.source !== 'family' && (
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-0.5 text-[10px] text-ink-faint">
                      <span>attempts <b className="font-bold text-ink-muted">{item.attempts ?? 0}</b></span>
                      <span>
                        p <b className="font-bold text-ink-muted">
                          {item.attempts != null && item.attempts >= 5 && item.pValue != null
                            ? `${(item.pValue * 100).toFixed(0)}%`
                            : 'n/a'}
                        </b>
                      </span>
                      <span>r <b className="font-bold text-ink-muted">{item.discrimination != null ? item.discrimination.toFixed(2) : 'n/a'}</b></span>
                      <span>b <b className="font-bold text-ink-muted">{item.irtDifficulty != null ? item.irtDifficulty.toFixed(2) : 'n/a'}</b></span>
                    </div>
                  )}
                </div>
                <div className="shrink-0 text-right">
                  <p className="text-[10px] font-mono uppercase text-ink-faint">served</p>
                  <p className="text-sm font-black tabular-nums text-ink">{item.timesServed ?? 0}×</p>
                </div>
              </button>
            ))
          )}
        </div>

        {/* Pagination */}
        <div className="mt-4 flex items-center justify-between border-t border-line pt-4">
          <p className="text-[11px] text-ink-muted">
            {total} matching · page {page} of {totalPages}
          </p>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              disabled={page <= 1 || loading}
              aria-label="Previous page"
              className="cursor-pointer rounded-lg border border-line bg-surface-2 px-2.5 py-1.5 text-[11px] font-semibold text-ink transition-colors hover:bg-surface-3 disabled:cursor-not-allowed disabled:opacity-40"
            >
              Prev
            </button>
            <button
              type="button"
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              disabled={page >= totalPages || loading}
              aria-label="Next page"
              className="cursor-pointer rounded-lg border border-line bg-surface-2 px-2.5 py-1.5 text-[11px] font-semibold text-ink transition-colors hover:bg-surface-3 disabled:cursor-not-allowed disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </div>
      </Card>

      {selected && (
        <QuestionDetailDrawer
          item={selected}
          onClose={() => setSelected(null)}
          onStatusChanged={load}
        />
      )}
    </>
  );
}

/* ---------------------------------------------------------- item analytics */

const FLAG_TONE: Record<string, 'rose' | 'amber' | 'neutral' | 'emerald'> = {
  review_discrimination: 'rose',
  review_difficulty: 'amber',
  low_exposure: 'neutral',
};

function ItemAnalytics() {
  const [items, setItems] = useState<ItemStat[]>([]);
  const [summary, setSummary] = useState<ItemStatsResponse['summary']>(null);
  const [counts, setCounts] = useState<ItemStatsResponse['counts'] | null>(null);
  const [total, setTotal] = useState(0);
  const [page, setPage] = useState(1);
  const [flag, setFlag] = useState('all');
  const [sort, setSort] = useState('flag');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [computing, setComputing] = useState(false);
  const [computeMsg, setComputeMsg] = useState<string | null>(null);
  const [distributions, setDistributions] = useState<ItemStatsResponse['distributions'] | null>(null);
  const [detailItem, setDetailItem] = useState<AptitudeQuestionItem | null>(null);
  const [detailStats, setDetailStats] = useState<ItemStat | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailMessage, setDetailMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      params.set('page', String(page));
      params.set('limit', '15');
      params.set('sort', sort);
      if (flag !== 'all') params.set('flag', flag);
      const body = await saFetch<ItemStatsResponse>(
        `/api/super-admin/aptitude/item-stats?${params.toString()}`
      );
      setItems(body.items ?? []);
      setSummary(body.summary ?? null);
      setCounts(body.counts ?? null);
      setDistributions(body.distributions ?? null);
      setTotal(body.total ?? 0);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load item analytics.');
    } finally {
      setLoading(false);
    }
  }, [page, flag, sort]);

  useEffect(() => {
    void load();
  }, [load]);

  const recompute = useCallback(async () => {
    setComputing(true);
    setComputeMsg(null);
    try {
      const res = await saFetch<{
        success: boolean;
        sessionsProcessed?: number;
        items?: number;
        flagged?: number;
        lowExposure?: number;
        avgDiscrimination?: number | null;
      }>('/api/super-admin/aptitude/item-stats/recompute', { method: 'POST' });
      setComputeMsg(
        `Calibrated ${res.items ?? 0} items from ${res.sessionsProcessed ?? 0} completed attempts · flagged ${res.flagged ?? 0} · low exposure ${res.lowExposure ?? 0} · avg discrimination ${res.avgDiscrimination ?? '—'}.`
      );
      await load();
    } catch (e) {
      setComputeMsg(e instanceof Error ? e.message : 'Recompute failed.');
    } finally {
      setComputing(false);
    }
  }, [load]);

  const openDetail = useCallback(async (stat: ItemStat) => {
    setDetailStats(stat);
    setDetailItem({
      id: stat.itemId,
      source: stat.familyId?.startsWith('generated:')
        ? 'generated'
        : stat.familyId?.startsWith('static:')
          ? 'static'
          : 'family',
      section: stat.section,
      topic: stat.topic,
      difficulty: stat.difficulty,
      prompt: '',
      options: [],
      correctIndex: null,
      correctAnswer: '',
      shortSolution: '',
      detailedSolution: '',
      explanation: '',
      formula: '',
      timesServed: stat.served,
    });
    setDetailLoading(true);
    setDetailMessage(null);
    try {
      const body = await saFetch<{ success: boolean; item: AptitudeQuestionItem }>(
        `/api/super-admin/aptitude/questions/${encodeURIComponent(stat.itemId)}`
      );
      if (body.item) setDetailItem({ ...body.item, timesServed: stat.served });
    } catch {
      setDetailMessage(
        'Question text is not available for this item (runtime-generated family variant or retired item). Statistics are shown below.'
      );
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const totalPages = Math.max(1, Math.ceil(total / 15));
  const selectClass =
    'cursor-pointer rounded-xl border border-line bg-inset px-3 py-2 text-xs font-semibold text-ink outline-none transition-colors hover:border-line-strong';

  const discTone = (value: number | null | undefined) =>
    value == null ? 'text-ink-faint' : value < 0.15 ? 'text-accent-rose' : value < 0.3 ? 'text-accent-amber' : 'text-accent-emerald';

  return (
    <>
    <Card className="p-6">
      <CardHeader
        title="Item Analytics"
        subtitle="Classical test theory: exposure, difficulty (p-value) and discrimination (point-biserial vs rest score)"
        icon={Gauge}
        action={
          counts ? (
            <div className="flex flex-wrap gap-1.5">
              <Pill tone="emerald">{counts.calibrated} calibrated</Pill>
              <Pill tone="rose">{counts.flagged} flagged</Pill>
              <Pill tone="amber">{counts.lowExposure} low exposure</Pill>
            </div>
          ) : null
        }
      />

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <select value={flag} onChange={(e) => { setFlag(e.target.value); setPage(1); }} aria-label="Filter by flag" className={selectClass}>
          <option value="all">All items</option>
          <option value="review_discrimination">Review · discrimination</option>
          <option value="review_difficulty">Review · difficulty</option>
          <option value="low_exposure">Insufficient data</option>
          <option value="clean">Clean</option>
        </select>
        <select value={sort} onChange={(e) => { setSort(e.target.value); setPage(1); }} aria-label="Sort items" className={selectClass}>
          <option value="flag">Worst first</option>
          <option value="discrimination">Discrimination ↑</option>
          <option value="pValue">Correct rate ↑</option>
          <option value="served">Most served</option>
          <option value="attempts">Most attempts</option>
        </select>
        <div className="flex-1" />
        <button
          type="button"
          onClick={recompute}
          disabled={computing}
          className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-gradient-to-r from-cyan-500 to-indigo-600 px-4 py-2 text-xs font-bold text-white transition-opacity hover:opacity-95 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <Sparkles className="h-3.5 w-3.5" />
          {computing ? 'Calibrating…' : 'Recompute analytics'}
        </button>
        <RefreshButton onClick={load} loading={loading} label="Refresh item analytics" />
      </div>

      {/* Summary tiles: state, not vanity numbers */}
      <div className="mt-4 grid grid-cols-2 gap-2 sm:grid-cols-3 xl:grid-cols-6">
        {[
          { label: 'Items tracked', value: counts?.total ?? 0, tone: 'text-ink' },
          { label: 'Calibrated', value: counts?.calibrated ?? 0, tone: 'text-accent-emerald' },
          { label: 'Needs review', value: counts?.flagged ?? 0, tone: 'text-accent-rose' },
          { label: 'Insufficient data', value: counts?.lowExposure ?? 0, tone: 'text-accent-amber' },
          { label: 'Avg discrimination', value: summary?.avgDiscrimination ?? 'n/a', tone: 'text-ink' },
          { label: 'KR-20 reliability', value: summary?.reliability?.bestKr20 ?? 'n/a', tone: 'text-ink' },
        ].map((tile) => (
          <div key={tile.label} className="rounded-xl border border-line bg-surface-2 p-3 text-center">
            <p className="text-[9px] font-mono uppercase tracking-wide text-ink-faint">{tile.label}</p>
            <p className={`mt-0.5 text-lg font-black tabular-nums ${tile.tone}`}>{tile.value}</p>
          </div>
        ))}
      </div>

      {/* Distributions: the standard psychometric at-a-glance view */}
      {distributions && (
        <div className="mt-4 grid gap-3 lg:grid-cols-3">
          {[
            { title: 'Exposure · items', rows: distributions.exposure, tone: 'bg-cyan-500' },
            { title: 'Difficulty p-value · ≥5 attempts', rows: distributions.pValue, tone: 'bg-violet-500' },
            { title: 'Discrimination · calibrated', rows: distributions.discrimination, tone: 'bg-emerald-500' },
          ].map((chart) => {
            const max = Math.max(...chart.rows.map((r) => r.count), 1);
            const all = chart.rows.reduce((sum, r) => sum + r.count, 0);
            return (
              <div key={chart.title} className="rounded-xl border border-line p-3">
                <div className="flex items-baseline justify-between">
                  <p className="text-[9px] font-bold uppercase tracking-wider text-ink-faint">{chart.title}</p>
                  <span className="text-[9px] tabular-nums text-ink-faint">{all}</span>
                </div>
                <div className="mt-2 space-y-1.5">
                  {chart.rows.map((row) => (
                    <div key={row.band} className="flex items-center gap-2 text-[10px]">
                      <span className="w-12 shrink-0 text-right font-mono text-ink-faint">{row.band}</span>
                      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-inset">
                        <div className={`h-full rounded-full ${chart.tone}`} style={{ width: `${(row.count / max) * 100}%` }} />
                      </div>
                      <span className="w-6 shrink-0 tabular-nums text-ink-muted">{row.count}</span>
                    </div>
                  ))}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {summary?.computedAt && (
        <p className="mt-2 text-[10px] text-ink-faint">
          Last computed {formatDateTime(summary.computedAt)} · {summary.items ?? 0} items · avg discrimination{' '}
          {summary.avgDiscrimination ?? '—'} · KR-20{' '}
          {summary.reliability?.bestKr20 != null ? summary.reliability.bestKr20 : 'insufficient data'} · IRT{' '}
          {summary.irt?.items ? `${summary.irt.items} items` : 'insufficient data'} · no LLM spend
        </p>
      )}
      {computeMsg && (
        <div className="mt-3 rounded-xl border border-accent-cyan/30 bg-accent-cyan/10 px-3.5 py-2.5 text-[11px] text-accent-cyan">
          {computeMsg}
        </div>
      )}
      {error && <div className="mt-3"><ErrorBanner message={error} /></div>}

      <div className="mt-4 overflow-x-auto">
        <table className="w-full min-w-[860px] text-left text-sm">
          <thead>
            <tr className="border-b border-line text-[11px] font-bold uppercase tracking-wider text-ink-faint">
              <th className="pb-3 pr-4">Item</th>
              <th className="pb-3 pr-4">Served</th>
              <th className="pb-3 pr-4">Attempts</th>
              <th className="pb-3 pr-4">P-value</th>
              <th className="pb-3 pr-4">Discrimination</th>
              <th className="pb-3 pr-4">Avg time</th>
              <th className="pb-3">Flag</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line/60">
            {loading && items.length === 0 ? (
              <tr>
                <td colSpan={7} className="py-4">
                  <Skeleton className="h-24 w-full rounded-xl" />
                </td>
              </tr>
            ) : items.length === 0 ? (
              <tr>
                <td colSpan={7}>
                  <EmptyState
                    title="No item statistics yet"
                    hint="Run “Recompute analytics” after some completed attempts to calibrate the bank."
                    icon={Gauge}
                  />
                </td>
              </tr>
            ) : (
              items.map((item) => (
                <tr key={item.itemId} className="transition-colors hover:bg-surface-2/60">
                  <td className="py-3 pr-4">
                    <button
                      type="button"
                      onClick={() => openDetail(item)}
                      className="max-w-[260px] cursor-pointer truncate text-left font-mono text-[11px] text-accent-cyan hover:underline"
                      title={`View ${item.itemId}`}
                    >
                      {item.itemId}
                    </button>
                    <p className="text-[10px] text-ink-faint">
                      {item.section ?? 'General'} · {item.topic ?? '—'} · {item.difficulty ?? 'medium'}
                    </p>
                  </td>
                  <td className="py-3 pr-4 tabular-nums text-ink-muted">{item.served}</td>
                  <td className="py-3 pr-4 tabular-nums text-ink-muted">{item.attempts}</td>
                  <td className="py-3 pr-4 tabular-nums font-semibold text-ink">
                    {item.attempts >= 5 && item.pValue != null ? (
                      `${(item.pValue * 100).toFixed(1)}%`
                    ) : (
                      <span className="text-ink-faint" title="Needs ≥ 5 attempts for a stable p-value">n/a</span>
                    )}
                  </td>
                  <td className={`py-3 pr-4 tabular-nums font-semibold ${discTone(item.discrimination)}`}>
                    {item.discrimination != null ? item.discrimination.toFixed(3) : 'n/a'}
                  </td>
                  <td className="py-3 pr-4 tabular-nums text-ink-muted">
                    {item.avgSeconds != null ? `${item.avgSeconds}s` : '—'}
                  </td>
                  <td className="py-3">
                    {item.flag ? (
                      <Pill tone={FLAG_TONE[item.flag] ?? 'neutral'}>
                        {item.flag === 'low_exposure' ? 'insufficient data' : item.flag.replace(/_/g, ' ')}
                      </Pill>
                    ) : (
                      <Pill tone="emerald">clean</Pill>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>
      </div>

      <div className="mt-4 flex items-center justify-between border-t border-line pt-4">
        <p className="text-[11px] text-ink-muted">{total} matching · page {page} of {totalPages}</p>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setPage((p) => Math.max(1, p - 1))}
            disabled={page <= 1 || loading}
            aria-label="Previous page"
            className="cursor-pointer rounded-lg border border-line bg-surface-2 px-2.5 py-1.5 text-[11px] font-semibold text-ink transition-colors hover:bg-surface-3 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Prev
          </button>
          <button
            type="button"
            onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
            disabled={page >= totalPages || loading}
            aria-label="Next page"
            className="cursor-pointer rounded-lg border border-line bg-surface-2 px-2.5 py-1.5 text-[11px] font-semibold text-ink transition-colors hover:bg-surface-3 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Next
          </button>
        </div>
      </div>
    </Card>
      {detailItem && (
        <QuestionDetailDrawer
          item={detailItem}
          stats={detailStats}
          loading={detailLoading}
          message={detailMessage}
          onStatusChanged={load}
          onClose={() => {
            setDetailItem(null);
            setDetailStats(null);
          }}
        />
      )}
    </>
  );
}

/* ----------------------------------------------------------- llm providers */

type LlmProviderHealth = {
  configured: boolean;
  available: boolean;
  model?: string;
  detail: string;
};

type LlmHealthResponse = {
  success: boolean;
  active_provider: string;
} & Record<'gemini' | 'openrouter' | 'openai' | 'ollama', LlmProviderHealth>;

function LlmProviders() {
  const [health, setHealth] = useState<LlmHealthResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setHealth(await saFetch<LlmHealthResponse>('/api/super-admin/aptitude/llm-health'));
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load provider health.');
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const providers: Array<'gemini' | 'openrouter' | 'openai' | 'ollama'> = [
    'gemini',
    'openrouter',
    'openai',
    'ollama',
  ];

  return (
    <Card className="p-6">
      <CardHeader
        title="LLM Providers"
        subtitle="Generation pipeline fallback chain: Gemini → OpenRouter → OpenAI → Ollama"
        icon={Zap}
        action={
          <div className="flex items-center gap-2">
            {health?.active_provider && <Pill tone="emerald">active: {health.active_provider}</Pill>}
            <RefreshButton onClick={load} loading={loading} label="Refresh provider health" />
          </div>
        }
      />
      {error && <div className="mt-3"><ErrorBanner message={error} /></div>}
      <div className="mt-4 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        {loading && !health
          ? providers.map((p) => <Skeleton key={p} className="h-24 rounded-xl" />)
          : health
            ? providers.map((name) => {
                const provider = health[name];
                const tone = provider.available ? 'emerald' : provider.configured ? 'rose' : 'neutral';
                return (
                  <div key={name} className="rounded-xl border border-line bg-surface-2 p-3">
                    <div className="flex items-center justify-between gap-2">
                      <p className="text-xs font-bold capitalize text-ink">{name}</p>
                      <Pill tone={tone}>
                        {provider.available ? 'available' : provider.configured ? 'unavailable' : 'not configured'}
                      </Pill>
                    </div>
                    <p className="mt-1 truncate font-mono text-[10px] text-ink-faint" title={provider.model ?? ''}>
                      {provider.model ?? '—'}
                    </p>
                    <p className="mt-1 line-clamp-2 text-[10px] leading-relaxed text-ink-muted" title={provider.detail}>
                      {provider.detail}
                    </p>
                  </div>
                );
              })
            : null}
      </div>
    </Card>
  );
}

function ScoreDistribution({
  data,
  benchmark,
  passRate,
}: {
  data: { bucket: string; count: number }[];
  benchmark: number;
  passRate: number | null;
}) {
  const max = Math.max(...data.map((d) => d.count), 1);
  const total = data.reduce((sum, d) => sum + d.count, 0);
  return (
    <Card className="p-6">
      <CardHeader
        title="Score Distribution"
        subtitle="Completed attempts by overall score band"
        icon={BarChart3}
        action={
          <Pill tone="violet">
            {total} scored · {passRate ?? '—'}% at/above {benchmark}%
          </Pill>
        }
      />
      {total === 0 ? (
        <EmptyState
          title="No completed attempts yet"
          hint="The distribution appears once candidates submit tests."
          icon={BarChart3}
        />
      ) : (
        <>
          <div className="mt-6 flex h-44 items-end gap-1.5 sm:gap-3">
            {data.map((d, idx) => {
              const height = Math.max(2, Math.round((d.count / max) * 120));
              const above = idx * 10 >= benchmark;
              return (
                <div
                  key={d.bucket}
                  className="group flex flex-1 flex-col items-center justify-end gap-1"
                  title={`${d.bucket}: ${d.count} attempts`}
                >
                  <span className="text-[9px] tabular-nums text-ink-faint">{d.count > 0 ? d.count : ''}</span>
                  <div
                    className={`w-full rounded-t-md transition-all duration-300 group-hover:opacity-80 ${
                      above
                        ? 'bg-gradient-to-t from-emerald-500/30 to-emerald-400'
                        : 'bg-gradient-to-t from-rose-500/30 to-rose-400'
                    }`}
                    style={{ height }}
                  />
                  <span className="text-[9px] text-ink-faint">{d.bucket.split('-')[0]}</span>
                </div>
              );
            })}
          </div>
          <p className="mt-3 text-[10px] text-ink-faint">
            Green bars are at or above the {benchmark}% benchmark line; red bars are below it.
          </p>
        </>
      )}
    </Card>
  );
}

/* -------------------------------------------------------------------- page */

export default function SuperAdminAptitudePage() {
  const [overview, setOverview] = useState<AptitudeOverview | null>(null);
  const [days, setDays] = useState(14);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [bank, setBank] = useState<AptitudeBankStats | null>(null);
  const [bankLoading, setBankLoading] = useState(true);
  const [bankError, setBankError] = useState<string | null>(null);
  const [armGenerate, setArmGenerate] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [genResult, setGenResult] = useState<string | null>(null);
  const [tab, setTab] = useState<TabId>('overview');
  const [track, setTrack] = useState('all');

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      params.set('days', String(days));
      if (track !== 'all') params.set('templateId', track);
      const body = await saFetch<AptitudeOverview>(
        `/api/super-admin/aptitude/overview?${params.toString()}`
      );
      setOverview(body);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load aptitude analytics.');
    } finally {
      setLoading(false);
    }
  }, [days, track]);

  const loadBank = useCallback(async () => {
    setBankLoading(true);
    setBankError(null);
    try {
      const body = await saFetch<{ success: boolean; bank?: AptitudeBankStats }>(
        '/api/super-admin/aptitude/bank-stats'
      );
      setBank(body.bank ?? null);
    } catch (e) {
      setBankError(e instanceof Error ? e.message : 'Unable to load question-bank stats.');
    } finally {
      setBankLoading(false);
    }
  }, []);

  const runGenerate = useCallback(async () => {
    setArmGenerate(false);
    setGenerating(true);
    setGenResult(null);
    try {
      const res = await saFetch<{
        success: boolean;
        accepted?: number;
        rejected?: number;
        deduped?: number;
        bankTotal?: number;
      }>('/api/super-admin/aptitude/generate-now', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ confirm_spend: true, count: 50 }),
      });
      setGenResult(
        `Banked ${res.accepted ?? 0} verified items (rejected ${res.rejected ?? 0}, deduped ${res.deduped ?? 0}) — bank total ${res.bankTotal ?? '-'} / 2000.`
      );
      await loadBank();
    } catch (e) {
      setGenResult(e instanceof Error ? e.message : 'Generation failed.');
    } finally {
      setGenerating(false);
    }
  }, [loadBank]);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    void loadBank();
  }, [loadBank]);

  const benchmark = overview?.templates[0]?.benchmarkScore ?? 60;
  const strictestTemplate = overview?.templates.find((t) => t.proctoringStrictness === 'STRICT');
  const kpis = overview?.kpis;
  const startedInWindow = useMemo(
    () => (overview?.daily ?? []).reduce((sum, d) => sum + d.started, 0),
    [overview]
  );
  const templateStatsById = useMemo(() => {
    const map: Record<string, AptitudeOverview['templateBreakdown'][number]> = {};
    for (const row of overview?.templateBreakdown ?? []) map[row.templateId] = row;
    return map;
  }, [overview]);

  const sectionTargets = bank?.sectionTargets ?? [];
  const coverageTotal = sectionTargets.reduce((sum, row) => sum + (row.count ?? 0), 0);
  const coverageTarget = sectionTargets.reduce((sum, row) => sum + (row.target ?? 0), 0);

  const verdictRows = overview?.integrity.verdicts ?? [];
  const verdictTotal = verdictRows.reduce((sum, row) => sum + row.count, 0);
  const reviewAttempts = (overview?.recentAttempts ?? [])
    .filter(
      (attempt) =>
        attempt.status === 'terminated' ||
        (attempt.integrityVerdict != null && attempt.integrityVerdict !== 'clean')
    )
    .slice(0, 5);

  return (
    <div className="space-y-6">
      <PageHeader
        title="Aptitude & Cognitive Screening"
        description="Question-bank health, standardized test blueprints, candidate attempt analytics, sectional performance and integrity posture for the 5-pillar aptitude engine."
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={track}
              onChange={(e) => setTrack(e.target.value)}
              aria-label="Track filter"
              className="cursor-pointer rounded-xl border border-line bg-inset px-3 py-1.5 text-xs font-semibold text-ink outline-none transition-colors hover:border-line-strong"
            >
              <option value="all">All tracks</option>
              {(overview?.templates ?? []).map((template) => (
                <option key={template.id} value={template.id}>{template.title}</option>
              ))}
            </select>
            <select
              value={days}
              onChange={(e) => setDays(Number(e.target.value))}
              aria-label="Trend window"
              className="cursor-pointer rounded-xl border border-line bg-inset px-3 py-1.5 text-xs font-semibold text-ink outline-none transition-colors hover:border-line-strong"
            >
              <option value={7}>Last 7 days</option>
              <option value={14}>Last 14 days</option>
              <option value={30}>Last 30 days</option>
              <option value={90}>Last 90 days</option>
            </select>
            <RefreshButton onClick={load} loading={loading} label="Refresh aptitude analytics" />
          </div>
        }
      />

      {error && <ErrorBanner message={error} />}

      {loading && !overview ? (
        <div className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            <StatSkeleton />
            <StatSkeleton />
            <StatSkeleton />
            <StatSkeleton />
            <StatSkeleton />
            <StatSkeleton />
            <StatSkeleton />
            <StatSkeleton />
          </div>
          <Skeleton className="h-64 w-full rounded-2xl" />
        </div>
      ) : overview && kpis ? (
        <>
          {/* Responsive KPI strip: 1 col mobile · 2 sm · 3 lg · 4 xl */}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 xl:grid-cols-4">
            <StatCard
              label="Total attempts"
              value={formatNumber(kpis.attempts)}
              icon={Brain}
              tone="cyan"
              hint={`${overview.trends.windowStarted} started in ${overview.days}d${
                overview.trends.attemptsDeltaPct != null
                  ? ` · ${overview.trends.attemptsDeltaPct > 0 ? '+' : ''}${overview.trends.attemptsDeltaPct}% vs prev`
                  : ''
              }`}
            />
            <StatCard
              label="Completion rate"
              value={`${kpis.completionRate}%`}
              icon={CheckCircle2}
              tone="emerald"
              hint={`${kpis.completed}/${kpis.attempts} completed · ${kpis.dropOutRate ?? '—'}% drop-out`}
            />
            <StatCard
              label="Average score"
              value={pct(kpis.avgScore)}
              icon={Target}
              tone="violet"
              hint={`vs ${benchmark}% benchmark · ${kpis.passRate ?? '—'}% pass`}
            />
            <StatCard
              label="Average accuracy"
              value={pct(kpis.avgAccuracy)}
              icon={Gauge}
              tone="emerald"
              hint="correct ÷ attempted across completed attempts"
            />
            <StatCard
              label="Average percentile"
              value={kpis.avgPercentile != null ? `${kpis.avgPercentile}th` : '—'}
              icon={TrendingUp}
              tone="violet"
              hint={kpis.avgPercentile != null ? 'against the track norm pool' : 'benchmarking until the norm pool grows'}
            />
            <StatCard
              label="Integrity trust"
              value={kpis.avgTrustScore != null ? `${kpis.avgTrustScore}/100` : '—'}
              icon={ShieldCheck}
              tone="amber"
              hint={`${kpis.terminated} terminated · avg ${kpis.avgDurationMinutes ?? '—'} min`}
            />
            <StatCard
              label="Terminated"
              value={formatNumber(kpis.terminated)}
              icon={XCircle}
              tone="amber"
              hint="auto-ended by integrity limits"
            />
            <StatCard
              label="Unique candidates"
              value={formatNumber(kpis.uniqueCandidates)}
              icon={Users}
              tone="cyan"
              hint="distinct candidates who attempted"
            />
          </div>

          {/* Console tabs */}
          <div className="flex gap-1 overflow-x-auto border-b border-line [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
            {(
              [
                ['overview', 'Overview'],
                ['attempts', 'Attempts'],
                ['bank', 'Question Bank'],
                ['analytics', 'Item Analytics'],
                ['explorer', 'Explorer'],
              ] as const
            ).map(([id, label]) => (
              <button
                key={id}
                type="button"
                onClick={() => setTab(id)}
                className={`relative shrink-0 cursor-pointer whitespace-nowrap px-4 py-2.5 text-xs font-bold transition-colors ${
                  tab === id ? 'text-accent-cyan' : 'text-ink-muted hover:text-ink'
                }`}
              >
                {label}
                {tab === id && <span className="absolute inset-x-2 bottom-0 h-0.5 rounded-full bg-accent-cyan" />}
              </button>
            ))}
          </div>

          {tab === 'overview' && (
            <>
          {/* Attempt volume */}
          <Card className="p-6">
            <CardHeader
              title={`Aptitude Attempt Volume · Last ${overview.days} Days`}
              subtitle="Tests started per day (server-recorded timestamps)"
              icon={TrendingUp}
              action={<Pill tone="cyan">{startedInWindow} started</Pill>}
            />
            <div className="mt-4">
              <TimeSeriesChart
                data={overview.daily.map((d) => ({ date: d.date, count: d.started }))}
                days={overview.days}
                title="Aptitude Attempts"
                subtitle="Started per day"
                tone="violet"
                unit="attempts"
              />
            </div>
          </Card>

          <ScoreDistribution
            data={overview.scoreDistribution}
            benchmark={benchmark}
            passRate={kpis.passRate}
          />
            </>
          )}

          {tab === 'bank' && (
            <>
          {/* Question bank */}
          <Card className="p-6">
            <CardHeader
              title="Aptitude Question Bank"
              subtitle="Parameterized families + verified LLM items · 2000-item hard cap · per-candidate exposure ≤ 3"
              icon={Sparkles}
              action={
                <Pill tone="violet">
                  {bank ? `${bank.total} / ${bank.target} banked` : bankLoading ? 'Loading…' : 'Unavailable'}
                </Pill>
              }
            />
            {bankError && (
              <div className="mt-3 rounded-xl border border-accent-rose/30 bg-accent-rose/10 px-4 py-2.5 text-xs text-accent-rose">
                {bankError}
              </div>
            )}
            {bank ? (
              <div className="mt-4 grid gap-5 lg:grid-cols-5">
                <div className="space-y-4 lg:col-span-2">
                  <div>
                    <div className="flex items-baseline justify-between text-xs">
                      <span className="font-semibold text-ink-muted">Bank capacity</span>
                      <span className="tabular-nums font-black text-ink">
                        {bank.total} <span className="text-ink-faint">/ {bank.target}</span>
                      </span>
                    </div>
                    <div className="mt-1.5 h-2 overflow-hidden rounded-full bg-inset">
                      <div
                        className="h-full bg-gradient-to-r from-cyan-500 to-indigo-600 transition-all duration-500"
                        style={{ width: `${Math.min(100, (bank.total / Math.max(1, bank.target)) * 100)}%` }}
                      />
                    </div>
                    <p className="mt-1.5 text-[10px] leading-relaxed text-ink-faint">
                      Daily {formatIstSchedule(bank.scheduleHoursIst)} auto-batch runs if the admin misses one; generation pauses permanently at 2000 banked items. Solver-verified items only.
                    </p>
                    <p className="mt-1 text-[10px] leading-relaxed text-ink-faint">
                      Reuse policy: max {bank.reusePolicy?.maxItemExposure ?? 2} exposures per item · a repeat needs{' '}
                      {bank.reusePolicy?.minDaysBetweenRepeats ?? 10} days or {bank.reusePolicy?.minPapersBetweenRepeats ?? 10} papers gap.
                    </p>
                  </div>

                  <div className="grid grid-cols-3 gap-2 text-center">
                    <div className="rounded-xl bg-inset p-3">
                      <p className="text-[10px] font-mono uppercase text-ink-faint">Families</p>
                      <p className="mt-0.5 text-xl font-black tabular-nums text-accent-cyan">{bank.parameterizedFamilies}</p>
                      <p className="text-[9px] text-ink-faint">parameterized</p>
                    </div>
                    <div className="rounded-xl bg-inset p-3">
                      <p className="text-[10px] font-mono uppercase text-ink-faint">Static</p>
                      <p className="mt-0.5 text-xl font-black tabular-nums text-ink">{bank.staticSeed}</p>
                      <p className="text-[9px] text-ink-faint">seed items</p>
                    </div>
                    <div className="rounded-xl bg-inset p-3">
                      <p className="text-[10px] font-mono uppercase text-ink-faint">LLM</p>
                      <p className="mt-0.5 text-xl font-black tabular-nums text-accent-emerald">{bank.generated}</p>
                      <p className="text-[9px] text-ink-faint">verified &amp; banked</p>
                    </div>
                  </div>

                  <div className="rounded-xl border border-line bg-surface-2 p-3 text-[10px] leading-relaxed text-ink-muted">
                    {bank.settings?.lastResult
                      ? `Last batch ${bank.settings.lastRunDate ?? ''}: ${bank.settings.lastResult.accepted ?? 0} accepted / ${bank.settings.lastResult.rejected ?? 0} rejected · ${bank.settings.lastResult.at ? new Date(bank.settings.lastResult.at).toLocaleString() : ''}`
                      : `No batch generated yet — auto-run at ${formatIstSchedule(bank.scheduleHoursIst)} or trigger one manually below.`}
                    {bank.settings?.lastFailureDate && (
                      <span className="mt-1 block text-accent-amber">
                        Last failure {bank.settings.lastFailureDate} — auto-retry is suppressed until the next day.
                      </span>
                    )}
                  </div>

                  {genResult && (
                    <div className="rounded-xl border border-accent-cyan/30 bg-accent-cyan/10 px-3.5 py-2.5 text-[11px] text-accent-cyan">
                      {genResult}
                    </div>
                  )}

                  <button
                    type="button"
                    onClick={
                      armGenerate
                        ? runGenerate
                        : () => {
                            setArmGenerate(true);
                            window.setTimeout(() => setArmGenerate(false), 4000);
                          }
                    }
                    disabled={generating || bank.total >= bank.target}
                    className={`inline-flex w-full items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-xs font-bold transition-all cursor-pointer disabled:cursor-not-allowed disabled:opacity-40 ${
                      armGenerate
                        ? 'bg-gradient-to-r from-rose-500 to-rose-600 text-white shadow-lg'
                        : 'bg-gradient-to-r from-cyan-500 to-indigo-600 text-white hover:opacity-95'
                    }`}
                  >
                    {generating
                      ? 'Generating & verifying…'
                      : armGenerate
                        ? 'Confirm — spend LLM tokens'
                        : bank.total >= bank.target
                          ? 'Bank Full (2000)'
                          : 'Generate 50 Now'}
                  </button>
                </div>

                <div className="space-y-4 lg:col-span-3">
                  <div className="grid grid-cols-3 gap-2 text-center">
                    <div className="rounded-xl bg-inset p-3">
                      <p className="text-[10px] font-mono uppercase text-ink-faint">Exposures</p>
                      <p className="mt-0.5 text-xl font-black tabular-nums text-ink">{bank.usage.totalUsageEvents ?? 0}</p>
                      <p className="text-[9px] text-ink-faint">items served</p>
                    </div>
                    <div className="rounded-xl bg-inset p-3">
                      <p className="text-[10px] font-mono uppercase text-ink-faint">Unique Served</p>
                      <p className="mt-0.5 text-xl font-black tabular-nums text-ink">{bank.usage.uniqueItemsServed ?? 0}</p>
                      <p className="text-[9px] text-ink-faint">distinct items</p>
                    </div>
                    <div className="rounded-xl bg-inset p-3">
                      <p className="text-[10px] font-mono uppercase text-ink-faint">Practiced</p>
                      <p className="mt-0.5 text-xl font-black tabular-nums text-ink">{bank.usage.uniqueUsersPracticed ?? 0}</p>
                      <p className="text-[9px] text-ink-faint">distinct users</p>
                    </div>
                  </div>

                  <div>
                    <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Generated items by section</p>
                    <div className="mt-1.5 flex flex-wrap gap-1.5">
                      {bank.generatedBySection.length === 0 ? (
                        <span className="text-[11px] italic text-ink-faint">
                          LLM bank empty — family + static seeds cover current load
                        </span>
                      ) : (
                        bank.generatedBySection.map((s) => (
                          <span
                            key={s.section}
                            className="rounded-full border border-accent-cyan/25 bg-accent-cyan/10 px-2.5 py-0.5 text-[10px] font-bold text-accent-cyan"
                          >
                            {s.section} · {s.n}
                          </span>
                        ))
                      )}
                    </div>
                  </div>

                  <div>
                    <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">
                      Bank by difficulty <span className="normal-case tracking-normal text-ink-faint">(static + LLM)</span>
                    </p>
                    <div className="mt-1.5 flex flex-wrap gap-1.5">
                      {(bank.bankByDifficulty ?? []).map((d) => {
                        const bankTotal = (bank.bankByDifficulty ?? []).reduce((sum, row) => sum + row.n, 0);
                        const share = bankTotal ? Math.round((d.n / bankTotal) * 100) : 0;
                        return (
                          <span
                            key={d.difficulty}
                            className={`rounded-full border px-2.5 py-0.5 text-[10px] font-bold ${
                              d.difficulty === 'hard'
                                ? 'border-rose-500/25 bg-rose-500/10 text-accent-rose'
                                : d.difficulty === 'easy'
                                  ? 'border-emerald-500/25 bg-emerald-500/10 text-accent-emerald'
                                  : 'border-amber-500/25 bg-amber-500/10 text-accent-amber'
                            }`}
                          >
                            {d.difficulty} · {d.n} <span className="opacity-60">({share}%)</span>
                          </span>
                        );
                      })}
                    </div>
                    <div className="mt-2 flex h-1.5 overflow-hidden rounded-full bg-inset">
                      {(bank.bankByDifficulty ?? []).map((d) => {
                        const bankTotal = (bank.bankByDifficulty ?? []).reduce((sum, row) => sum + row.n, 0);
                        const width = bankTotal ? (d.n / bankTotal) * 100 : 0;
                        return (
                          <div
                            key={d.difficulty}
                            className={
                              d.difficulty === 'hard'
                                ? 'bg-rose-500'
                                : d.difficulty === 'easy'
                                  ? 'bg-emerald-500'
                                  : 'bg-amber-500'
                            }
                            style={{ width: `${width}%` }}
                            title={`${d.difficulty}: ${d.n}`}
                          />
                        );
                      })}
                    </div>
                    <p className="mt-1 text-[9px] text-ink-faint">
                      LLM-verified only:{' '}
                      {bank.generatedByDifficulty.length > 0
                        ? bank.generatedByDifficulty.map((d) => `${d.difficulty} ${d.n}`).join(' · ')
                        : 'none'}
                    </p>
                  </div>

                  {sectionTargets.length > 0 && (
                    <div>
                      <div className="flex items-baseline justify-between">
                        <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Coverage vs section targets</p>
                        <span className="text-[9px] tabular-nums text-ink-faint">
                          {coverageTotal} / {coverageTarget}
                        </span>
                      </div>
                      <div className="mt-2 overflow-hidden rounded-xl border border-line">
                        <table className="w-full min-w-[420px] text-left text-[10px]">
                          <thead className="bg-surface-2 text-[9px] uppercase tracking-wider text-ink-faint">
                            <tr>
                              <th className="px-2.5 py-1.5 font-bold">Section</th>
                              <th className="px-2.5 py-1.5 text-right font-bold">Banked</th>
                              <th className="px-2.5 py-1.5 text-right font-bold">Fam</th>
                              <th className="px-2.5 py-1.5 font-bold">Coverage</th>
                              <th className="px-2.5 py-1.5 text-right font-bold">Status</th>
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-line/60">
                            {sectionTargets.map((target) => {
                              const coverage = Number.isFinite(target.coverage) ? Math.min(100, target.coverage) : 0;
                              const goal = target.target ?? 0;
                              const staticShare = goal ? Math.min(100, ((target.static ?? 0) / goal) * 100) : 0;
                              const llmShare = goal
                                ? Math.min(100 - staticShare, ((target.generated ?? 0) / goal) * 100)
                                : 0;
                              return (
                                <tr key={target.section} className="group transition-colors hover:bg-surface-2/60">
                                  <td className="px-2.5 py-2">
                                    <Link
                                      href={`/super-admin/aptitude/questions?section=${encodeURIComponent(target.section)}`}
                                      className="font-semibold text-ink transition-colors group-hover:text-accent-cyan"
                                      title={`View ${target.section} questions`}
                                    >
                                      {target.section}
                                    </Link>
                                  </td>
                                  <td className="px-2.5 py-2 text-right">
                                    <span className="font-bold tabular-nums text-ink">{target.count ?? 0}</span>
                                    <span className="tabular-nums text-ink-faint">/{goal}</span>
                                  </td>
                                  <td className="px-2.5 py-2 text-right tabular-nums text-ink-muted">{target.families ?? 0}</td>
                                  <td className="px-2.5 py-2">
                                    <div className="flex items-center gap-2">
                                      <div className="flex h-1.5 w-full max-w-[120px] overflow-hidden rounded-full bg-inset">
                                        <div
                                          className="bg-cyan-400"
                                          style={{ width: `${staticShare}%` }}
                                          title={`${target.static ?? 0} static seed`}
                                        />
                                        <div
                                          className="bg-emerald-400"
                                          style={{ width: `${llmShare}%` }}
                                          title={`${target.generated ?? 0} LLM-verified`}
                                        />
                                      </div>
                                      <span className="shrink-0 tabular-nums text-ink-muted">{coverage.toFixed(1)}%</span>
                                    </div>
                                  </td>
                                  <td className="px-2.5 py-2 text-right">
                                    <Pill tone={target.status === 'met' ? 'emerald' : target.status === 'building' ? 'amber' : 'rose'}>
                                      {target.status === 'met' ? 'Met' : target.status === 'building' ? 'Building' : 'Gap'}
                                    </Pill>
                                  </td>
                                </tr>
                              );
                            })}
                          </tbody>
                        </table>
                      </div>
                      <p className="mt-1.5 text-[9px] text-ink-faint">
                        Banked = static seed + verified LLM items (bar: <span className="text-cyan-400">static</span> /{' '}
                        <span className="text-emerald-400">LLM</span>). Families generate unlimited runtime variants and are not counted in the bank.
                      </p>
                    </div>
                  )}
                </div>
              </div>
            ) : (
              <div className="mt-4">
                <StatSkeleton />
              </div>
            )}
          </Card>

          {/* LLM provider health for the generation pipeline */}
          <LlmProviders />

          {/* Test blueprints */}
          <Card className="p-6">
            <CardHeader
              title="Standardized Test Blueprints"
              subtitle="Tracks candidates can attempt, with section weighting, timing and proctoring policy"
              icon={Layers}
              action={<Pill tone="violet">{overview.templates.length} tracks</Pill>}
            />
            <div className="mt-5 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
              {overview.templates.map((template) => {
                const stats = templateStatsById[template.id];
                const mix = template.difficultyMix ?? {};
                const mixTotal = ['easy', 'medium', 'hard'].reduce((sum, level) => sum + (mix[level] ?? 0), 0) || 1;
                return (
                  <div key={template.id} className="flex flex-col overflow-hidden rounded-2xl border border-line bg-surface-2">
                    {/* Blueprint header */}
                    <div className="border-b border-line/70 p-4">
                      <div className="flex items-start justify-between gap-2">
                        <div className="min-w-0">
                          <p className="truncate text-sm font-bold text-ink" title={template.title}>{template.title}</p>
                          <p className="text-[11px] text-ink-muted">{template.subtitle}</p>
                        </div>
                        <div className="flex shrink-0 flex-col items-end gap-1">
                          <Pill tone="cyan">{template.durationMinutes} min</Pill>
                          <span className="font-mono text-[9px] text-ink-faint">v{template.version ?? 1}</span>
                        </div>
                      </div>
                      <div className="mt-2 flex flex-wrap gap-1">
                        {template.blueprintTags.map((tag) => (
                          <Pill key={tag} tone="neutral">{tag}</Pill>
                        ))}
                      </div>
                    </div>

                    <div className="space-y-3 p-4">
                      {/* Section composition */}
                      <div>
                        <div className="flex items-baseline justify-between text-[10px]">
                          <span className="font-bold uppercase tracking-wider text-ink-faint">Section composition</span>
                          <span className="tabular-nums text-ink-muted">
                            {template.totalQuestions} items · {template.durationMinutes} min
                          </span>
                        </div>
                        <div className="mt-1.5 flex h-2 overflow-hidden rounded-full bg-inset">
                          {template.sections.map((section) => (
                            <div
                              key={section.name}
                              className={SECTION_COLORS[section.name] ?? 'bg-ink-faint'}
                              style={{ width: `${(section.questionCount / Math.max(1, template.totalQuestions)) * 100}%` }}
                              title={`${section.name}: ${section.questionCount} questions`}
                            />
                          ))}
                        </div>
                        <div className="mt-2 space-y-1">
                          {template.sections.map((section) => (
                            <div key={section.name} className="flex items-center justify-between text-[11px]">
                              <span className="flex items-center gap-1.5 text-ink-muted">
                                <span className={`h-1.5 w-1.5 rounded-full ${SECTION_COLORS[section.name] ?? 'bg-ink-faint'}`} />
                                {section.name}
                              </span>
                              <span className="tabular-nums text-ink-muted">
                                {section.questionCount} Q · {section.suggestedMinutes} min
                              </span>
                            </div>
                          ))}
                        </div>
                      </div>

                      {/* Difficulty mix */}
                      {Object.keys(mix).length > 0 && (
                        <div>
                          <div className="flex items-baseline justify-between text-[10px]">
                            <span className="font-bold uppercase tracking-wider text-ink-faint">Difficulty mix</span>
                            <span className="tabular-nums text-ink-muted">
                              {(['easy', 'medium', 'hard'] as const)
                                .filter((level) => (mix[level] ?? 0) > 0)
                                .map((level) => `${level[0].toUpperCase()}${Math.round((mix[level] ?? 0) * 100)}`)
                                .join(' / ')}
                            </span>
                          </div>
                          <div className="mt-1.5 flex h-2 overflow-hidden rounded-full bg-inset">
                            <div className="bg-emerald-500" style={{ width: `${((mix.easy ?? 0) / mixTotal) * 100}%` }} title={`Easy ${Math.round((mix.easy ?? 0) * 100)}%`} />
                            <div className="bg-amber-500" style={{ width: `${((mix.medium ?? 0) / mixTotal) * 100}%` }} title={`Medium ${Math.round((mix.medium ?? 0) * 100)}%`} />
                            <div className="bg-rose-500" style={{ width: `${((mix.hard ?? 0) / mixTotal) * 100}%` }} title={`Hard ${Math.round((mix.hard ?? 0) * 100)}%`} />
                          </div>
                        </div>
                      )}

                      {/* Policy spec grid */}
                      <div className="grid grid-cols-2 gap-1.5 text-[10px]">
                        {[
                          ['Scoring', template.negativeMarking ? '−0.25 / wrong' : 'No negative'],
                          ['Proctoring', template.proctoringStrictness ?? 'STANDARD'],
                          ['Exposure cap', `≤ ${template.exposureCapPerUser}`],
                          ['Benchmark', `${template.benchmarkScore}%`],
                          ['Cut-off', `${template.cutoffScore ?? 60}%`],
                          ['Anchor items', String(template.anchorItems?.length ?? 0)],
                          ['Timing', 'Overall'],
                        ].map(([label, value]) => (
                          <div key={label} className="flex items-center justify-between gap-2 rounded-lg bg-inset px-2 py-1.5">
                            <span className="text-ink-faint">{label}</span>
                            <span className="truncate font-semibold text-ink" title={value}>{value}</span>
                          </div>
                        ))}
                      </div>

                      <p className="font-mono text-[10px] text-ink-faint">
                        limits: tab {template.violationLimits.tabSwitch ?? '—'} · fullscreen{' '}
                        {template.violationLimits.fullscreenExit ?? '—'} · devtools {template.violationLimits.devtools ?? '—'}
                      </p>
                    </div>

                    {/* Outcome footer */}
                    <div className="mt-auto grid grid-cols-3 gap-1.5 border-t border-line/70 p-3 text-center">
                      <div className="rounded-lg bg-inset px-1 py-1.5">
                        <p className="text-sm font-black tabular-nums text-ink">{stats?.attempts ?? 0}</p>
                        <p className="text-[9px] text-ink-faint">attempts</p>
                      </div>
                      <div className="rounded-lg bg-inset px-1 py-1.5">
                        <p className="text-sm font-black tabular-nums text-ink">{stats?.avgScore != null ? `${stats.avgScore}%` : '—'}</p>
                        <p className="text-[9px] text-ink-faint">avg score</p>
                      </div>
                      <div className="rounded-lg bg-inset px-1 py-1.5">
                        <p className="text-sm font-black tabular-nums text-ink">{stats?.avgAccuracy != null ? `${stats.avgAccuracy}%` : '—'}</p>
                        <p className="text-[9px] text-ink-faint">avg accuracy</p>
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </Card>
            </>
          )}

          {tab === 'overview' && (
            <>
          {/* Sectional performance + integrity */}
          <div className="grid gap-6 xl:grid-cols-2">
            <Card className="p-6">
              <CardHeader
                title="Sectional Performance"
                subtitle="Accuracy pooled across every completed attempt"
                icon={Gauge}
                action={
                  overview.sectionPerformance.length > 0 ? (
                    <Pill tone="emerald">
                      {overview.sectionPerformance.reduce((s, r) => s + r.correct, 0) /
                        Math.max(1, overview.sectionPerformance.reduce((s, r) => s + r.attempted, 0)) *
                        100 >= 60
                        ? 'Above benchmark'
                        : 'Below benchmark'}
                    </Pill>
                  ) : null
                }
              />
              <div className="mt-5 space-y-4">
                {overview.sectionPerformance.length === 0 ? (
                  <EmptyState
                    title="No completed attempts yet"
                    hint="Sectional accuracy appears once candidates submit their first test."
                    icon={Gauge}
                  />
                ) : (
                  overview.sectionPerformance.map((row) => (
                    <div key={row.section}>
                      <div className="flex items-baseline justify-between text-xs">
                        <span className="font-semibold text-ink">{row.section}</span>
                        <span className="tabular-nums text-ink-muted">
                          {row.correct}/{row.attempted} correct · {row.accuracy}%
                        </span>
                      </div>
                      <div className="mt-1 h-2 overflow-hidden rounded-full bg-surface-3">
                        <div
                          className={`h-full rounded-full transition-all duration-500 ${
                            row.accuracy >= 60
                              ? 'bg-gradient-to-r from-emerald-400 to-emerald-600'
                              : 'bg-gradient-to-r from-amber-400 to-rose-500'
                          }`}
                          style={{ width: `${Math.min(100, row.accuracy)}%` }}
                        />
                      </div>
                      <p className="mt-0.5 text-[10px] text-ink-faint">
                        {row.avgSeconds}s avg per attempted question · {row.total} delivered
                      </p>
                    </div>
                  ))
                )}
              </div>
            </Card>

            <Card className="p-6">
              <CardHeader
                title="Integrity & Proctoring"
                subtitle="Trust score, verdict mix and recorded violations across all attempts"
                icon={ShieldAlert}
                action={<Pill tone={kpis.terminated > 0 ? 'rose' : 'emerald'}>{kpis.terminated} terminated</Pill>}
              />

              {/* Trust score + verdict mix */}
              <div className="mt-5 grid gap-3 sm:grid-cols-2">
                <div className="rounded-xl border border-line bg-inset p-3">
                  <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Avg trust score</p>
                  <div className="mt-1 flex items-baseline gap-1.5">
                    <span className="text-2xl font-black tabular-nums text-ink">{kpis.avgTrustScore ?? '—'}</span>
                    <span className="text-[11px] text-ink-faint">/ 100</span>
                  </div>
                  <div className="mt-2 h-2 overflow-hidden rounded-full bg-surface-3">
                    <div
                      className={`h-full rounded-full transition-all duration-500 ${
                        (kpis.avgTrustScore ?? 0) >= 90
                          ? 'bg-accent-emerald'
                          : (kpis.avgTrustScore ?? 0) >= 75
                            ? 'bg-accent-amber'
                            : 'bg-accent-rose'
                      }`}
                      style={{ width: `${Math.min(100, kpis.avgTrustScore ?? 0)}%` }}
                    />
                  </div>
                  <p className="mt-1 text-[9px] text-ink-faint">100 minus proctoring penalties</p>
                </div>

                <div className="rounded-xl border border-line bg-inset p-3">
                  <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Verdict mix · completed</p>
                  {verdictRows.length === 0 ? (
                    <p className="mt-2 text-[11px] italic text-ink-faint">No completed attempts yet</p>
                  ) : (
                    <>
                      <div className="mt-2 flex h-2 overflow-hidden rounded-full bg-surface-3">
                        {verdictRows.map((row) => (
                          <div
                            key={row.verdict}
                            className={VERDICT_BAR[row.verdict] ?? 'bg-ink-faint'}
                            style={{ width: `${(row.count / Math.max(1, verdictTotal)) * 100}%` }}
                            title={`${row.verdict}: ${row.count}`}
                          />
                        ))}
                      </div>
                      <div className="mt-2 space-y-1">
                        {verdictRows.map((row) => (
                          <div key={row.verdict} className="flex items-center justify-between text-[10px]">
                            <span className="flex items-center gap-1.5 text-ink-muted">
                              <span className={`h-1.5 w-1.5 rounded-full ${VERDICT_BAR[row.verdict] ?? 'bg-ink-faint'}`} />
                              {row.verdict}
                            </span>
                            <span className="tabular-nums text-ink-faint">
                              {row.count} · {Math.round((row.count / Math.max(1, verdictTotal)) * 100)}%
                            </span>
                          </div>
                        ))}
                      </div>
                    </>
                  )}
                </div>
              </div>

              {/* Violations with severity */}
              <div className="mt-4">
                <div className="flex items-baseline justify-between">
                  <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Recorded violations</p>
                  <span className="text-[9px] text-ink-faint">all attempts · {kpis.attempts} papers</span>
                </div>
                <div className="mt-1.5 grid grid-cols-2 gap-2">
                  {[
                    { label: 'Tab switches', value: overview.integrity.violations.tabSwitch, severity: 'medium', color: 'text-accent-amber', icon: AlertTriangle },
                    { label: 'Fullscreen exits', value: overview.integrity.violations.fullscreenExit, severity: 'high', color: 'text-accent-amber', icon: XCircle },
                    { label: 'DevTools openings', value: overview.integrity.violations.devtools, severity: 'critical', color: 'text-accent-rose', icon: ShieldAlert },
                    { label: 'Copy / paste', value: overview.integrity.violations.copyPaste, severity: 'low', color: 'text-ink-faint', icon: Zap },
                  ].map(({ label, value, severity, color, icon: Icon }) => (
                    <div key={label} className="rounded-xl bg-inset p-3">
                      <div className="flex items-center justify-between">
                        <Icon className="h-3.5 w-3.5 text-ink-faint" />
                        <span className={`text-[8px] font-bold uppercase tracking-wide ${color}`}>{severity}</span>
                      </div>
                      <p className="mt-1 text-lg font-black tabular-nums leading-none text-ink">{formatNumber(value)}</p>
                      <p className="mt-1 text-[10px] text-ink-faint">{label}</p>
                    </div>
                  ))}
                </div>
              </div>

              {/* Terminations by breach + attempts needing review */}
              <div className="mt-4 grid gap-2 sm:grid-cols-2">
                <div className="rounded-xl border border-line bg-surface-2 p-3">
                  <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Terminations by breach</p>
                  <div className="mt-1.5 flex flex-wrap gap-1.5">
                    <Pill tone="neutral">tab · {overview.integrity.breaches?.tabSwitch ?? 0}</Pill>
                    <Pill tone="neutral">fullscreen · {overview.integrity.breaches?.fullscreenExit ?? 0}</Pill>
                    <Pill tone="neutral">devtools · {overview.integrity.breaches?.devtools ?? 0}</Pill>
                  </div>
                </div>
                <div className="rounded-xl border border-line bg-surface-2 p-3">
                  <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Attempts needing review</p>
                  {reviewAttempts.length === 0 ? (
                    <p className="mt-1.5 flex items-center gap-1.5 text-[10px] font-semibold text-accent-emerald">
                      <CheckCircle2 className="h-3.5 w-3.5" /> No attempts need review
                    </p>
                  ) : (
                    <div className="mt-1.5 space-y-1">
                      {reviewAttempts.map((attempt) => (
                        <div
                          key={attempt.sessionId ?? `${attempt.candidateName}-${attempt.startedAt}`}
                          className="flex items-center justify-between gap-2 text-[10px]"
                        >
                          <span className="truncate text-ink-muted" title={`${attempt.candidateName} · ${attempt.templateTitle}`}>
                            {attempt.candidateName} · {attempt.templateTitle}
                          </span>
                          <Pill tone={attempt.integrityVerdict ? VERDICT_TONE[attempt.integrityVerdict] ?? 'neutral' : 'rose'}>
                            {attempt.integrityVerdict ?? attempt.status}
                          </Pill>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              {/* Attempt status mix */}
              <div className="mt-4">
                <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Attempt status mix</p>
                <div className="mt-1.5 flex flex-wrap gap-1.5">
                  {overview.statusBreakdown.map((s) => (
                    <Pill key={s.status} tone={STATUS_TONE[s.status] ?? 'neutral'}>
                      {STATUS_LABEL[s.status] ?? s.status} · {s.count}
                    </Pill>
                  ))}
                </div>
              </div>

              <p className="mt-4 rounded-xl border border-line bg-surface-2 p-3 text-[10px] leading-relaxed text-ink-muted">
                Limits on the strictest track: {strictestTemplate?.violationLimits.tabSwitch ?? 3} tab
                switches · {strictestTemplate?.violationLimits.fullscreenExit ?? 2} fullscreen
                exits · {strictestTemplate?.violationLimits.devtools ?? 1} DevTools opening
                before auto-termination. Trust score starts at 100 and drops per event.
              </p>
            </Card>
          </div>
            </>
          )}

          {tab === 'attempts' && (
            <>
          {/* Recent attempts */}
          <Card className="p-6">
            <CardHeader
              title="Recent Attempts"
              subtitle="Latest 25 candidate test sessions across every track"
              icon={Clock}
              action={<Pill tone="neutral">{overview.recentAttempts.length} shown</Pill>}
            />
            <div className="mt-5 overflow-x-auto">
              <table className="w-full min-w-[980px] text-left text-sm">
                <thead>
                  <tr className="border-b border-line text-[11px] font-bold uppercase tracking-wider text-ink-faint">
                    <th className="pb-3 pr-4">Candidate</th>
                    <th className="pb-3 pr-4">Track</th>
                    <th className="pb-3 pr-4">Status</th>
                    <th className="pb-3 pr-4">Score</th>
                    <th className="pb-3 pr-4">Accuracy</th>
                    <th className="pb-3 pr-4">Percentile</th>
                    <th className="pb-3 pr-4">Trust</th>
                    <th className="pb-3 pr-4">Started</th>
                    <th className="pb-3">Completed</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line/60">
                  {overview.recentAttempts.length === 0 ? (
                    <tr>
                      <td colSpan={9}>
                        <EmptyState
                          title="No aptitude attempts yet"
                          hint="Candidate attempts appear here as soon as a test is started."
                          icon={Brain}
                        />
                      </td>
                    </tr>
                  ) : (
                    overview.recentAttempts.map((attempt) => (
                      <tr key={attempt.sessionId ?? `${attempt.candidateName}-${attempt.startedAt}`} className="transition-colors hover:bg-surface-2/60">
                        <td className="py-3.5 pr-4">
                          <p className="font-semibold text-ink">{attempt.candidateName}</p>
                          <p className="text-[11px] text-ink-faint">{attempt.candidateEmail ?? attempt.candidateId ?? 'No email on record'}</p>
                        </td>
                        <td className="py-3.5 pr-4">
                          <p className="max-w-[220px] truncate text-xs font-medium text-ink-muted" title={attempt.templateTitle}>
                            {attempt.templateTitle}
                          </p>
                        </td>
                        <td className="py-3.5 pr-4">
                          <Pill tone={STATUS_TONE[attempt.status] ?? 'neutral'}>
                            {STATUS_LABEL[attempt.status] ?? attempt.status}
                          </Pill>
                        </td>
                        <td className="py-3.5 pr-4 tabular-nums font-semibold text-ink">{pct(attempt.overallScore)}</td>
                        <td className="py-3.5 pr-4 tabular-nums text-ink-muted">{pct(attempt.accuracyPercent)}</td>
                        <td className="py-3.5 pr-4 tabular-nums text-ink-muted">
                          {attempt.percentile != null ? `${attempt.percentile}th` : attempt.status === 'completed' ? 'Benchmarking' : '—'}
                        </td>
                        <td className="py-3.5 pr-4">
                          <div className="flex items-center gap-1.5">
                            <span className="tabular-nums text-xs font-semibold text-ink">{attempt.trustScore ?? '—'}</span>
                            {attempt.integrityVerdict && (
                              <Pill tone={VERDICT_TONE[attempt.integrityVerdict] ?? 'neutral'}>
                                {attempt.integrityVerdict}
                              </Pill>
                            )}
                          </div>
                        </td>
                        <td className="py-3.5 pr-4 text-[11px] text-ink-muted">{formatDateTime(attempt.startedAt) || '—'}</td>
                        <td className="py-3.5 text-[11px] text-ink-muted">
                          {attempt.completedAt ? formatDateTime(attempt.completedAt) : attempt.durationMinutes ? `${attempt.durationMinutes} min limit` : '—'}
                          {attempt.terminatedReason && (
                            <p className="mt-0.5 max-w-[220px] truncate text-[10px] text-accent-rose" title={attempt.terminatedReason}>
                              {attempt.terminatedReason}
                            </p>
                          )}
                        </td>
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>
          </Card>
            </>
          )}

          {tab === 'explorer' && <QuestionExplorer />}

          {tab === 'analytics' && <ItemAnalytics />}

          {/* Report funnel events */}
          {tab === 'overview' && overview.events.length > 0 && (
            <Card className="p-6">
              <CardHeader
                title="Report Funnel Events"
                subtitle="Instrumented aptitude events for A/B analysis"
                icon={Zap}
              />
              <div className="mt-4 grid grid-cols-2 gap-2 md:grid-cols-4">
                {overview.events.map((event) => (
                  <div key={event.name} className="rounded-xl bg-inset p-3 text-center">
                    <p className="text-lg font-black tabular-nums text-ink">{formatNumber(event.count)}</p>
                    <p className="font-mono text-[10px] text-ink-muted">{event.name}</p>
                  </div>
                ))}
              </div>
            </Card>
          )}
        </>
      ) : (
        <Card className="p-10">
          <EmptyState
            title="No aptitude data available"
            hint="The aptitude engine has not recorded any sessions yet."
            icon={Brain}
          />
        </Card>
      )}
    </div>
  );
}
