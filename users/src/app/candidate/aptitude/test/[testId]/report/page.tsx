'use client';

import React, { useEffect, useState } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from 'next/link';
import {
  Award,
  BookOpen,
  Brain,
  CheckCircle2,
  Clock,
  Filter,
  HelpCircle,
  RotateCcw,
  Share2,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Target,
  TrendingUp,
  XCircle,
  Zap,
} from 'lucide-react';
import { DashboardHeader } from '@/components/dashboard/DashboardHeader';
import { Skeleton, SkeletonStatCards } from '@/components/ui';
import {
  fetchAptitudeReport,
  logAptitudeEvent,
  type AptitudeReportResponse,
  type AptitudeReviewItem,
} from '@/lib/api';
import { copyTextToClipboard } from '@/lib/clipboard';
import { formatPercentile } from '@/lib/formatters';

function scoreVerdict(score: number): { label: string; tone: string } {
  if (score >= 80) return { label: 'Strong', tone: 'border-emerald-500/30 bg-emerald-500/10 text-accent-emerald' };
  if (score >= 60) return { label: 'On track', tone: 'border-cyan-500/30 bg-cyan-500/10 text-accent-cyan' };
  if (score >= 40) return { label: 'Developing', tone: 'border-amber-500/30 bg-amber-500/10 text-accent-amber' };
  return { label: 'Needs practice', tone: 'border-rose-500/30 bg-rose-500/10 text-accent-rose' };
}

function Metric({
  label,
  value,
  sub,
  tone = 'text-ink',
  icon: Icon,
  progress,
  progressTone = 'bg-accent-cyan',
}: {
  label: string;
  value: React.ReactNode;
  sub?: React.ReactNode;
  tone?: string;
  icon?: React.ComponentType<{ className?: string }>;
  progress?: number | null;
  progressTone?: string;
}) {
  return (
    <div className="flex flex-col rounded-xl border border-line bg-surface p-4">
      <div className="flex items-center justify-between gap-2">
        <p className="text-[11px] font-semibold uppercase tracking-wider text-ink-faint">{label}</p>
        {Icon && <Icon className={`h-3.5 w-3.5 shrink-0 ${tone}`} />}
      </div>
      <p className={`mt-1.5 text-xl font-bold tabular-nums leading-tight ${tone}`}>{value}</p>
      {progress != null && (
        <div className="mt-2 h-1 overflow-hidden rounded-full bg-inset" aria-hidden="true">
          <div
            className={`h-full rounded-full transition-all duration-500 ${progressTone}`}
            style={{ width: `${Math.max(0, Math.min(100, progress))}%` }}
          />
        </div>
      )}
      {sub && <p className="mt-1 line-clamp-2 text-[10px] leading-snug text-ink-muted">{sub}</p>}
    </div>
  );
}

export default function AptitudeReportPage() {
  const params = useParams();
  const router = useRouter();
  const sessionId = Array.isArray(params.testId) ? params.testId[0] : (params.testId as string);

  const [report, setReport] = useState<AptitudeReportResponse | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<'all' | 'correct' | 'incorrect' | 'unanswered'>('all');
  const [shareStatus, setShareStatus] = useState<'idle' | 'copied' | 'failed'>('idle');
  const [openItems, setOpenItems] = useState<Record<string, boolean>>({});

  useEffect(() => {
    let isMounted = true;
    async function loadReport() {
      if (!sessionId) return;
      setLoading(true);
      try {
        const res = await fetchAptitudeReport(sessionId);
        if (isMounted) {
          if (res && res.scorecard) {
            setReport(res);
            void logAptitudeEvent('report_view', sessionId);
          } else {
            setError('Report details are currently being finalized or session not found.');
          }
        }
      } catch (err: unknown) {
        if (isMounted) {
          setError(err instanceof Error ? err.message : 'Failed to retrieve assessment scorecard.');
        }
      } finally {
        if (isMounted) setLoading(false);
      }
    }
    void loadReport();
    return () => {
      isMounted = false;
    };
  }, [sessionId]);

  const handleShare = async () => {
    if (typeof window === 'undefined') return;
    const copied = await copyTextToClipboard(window.location.href);
    void logAptitudeEvent('share_click', sessionId);
    setShareStatus(copied ? 'copied' : 'failed');
    setTimeout(() => setShareStatus('idle'), 2500);
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-canvas text-ink" role="status" aria-busy="true" aria-label="Loading aptitude scorecard">
        <DashboardHeader />
        <main className="mx-auto w-full max-w-6xl px-4 py-8 sm:px-6 lg:px-8">
          <div className="space-y-6">
            <div className="space-y-3 rounded-2xl border border-line bg-surface p-6">
              <Skeleton className="h-4 w-32 rounded-full" />
              <Skeleton className="h-7 w-72 max-w-full" />
              <Skeleton className="h-4 w-56" />
            </div>
            <SkeletonStatCards count={4} />
            <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
              <Skeleton className="h-64 w-full rounded-2xl" />
              <Skeleton className="h-64 w-full rounded-2xl" />
            </div>
          </div>
        </main>
      </div>
    );
  }

  if (error || !report) {
    const isTerminatedError = Boolean(error && /terminated/i.test(error));
    return (
      <div className="flex min-h-screen flex-col items-center justify-center gap-4 bg-canvas p-6 text-center text-ink">
        <div
          className={`rounded-2xl p-4 ${
            isTerminatedError
              ? 'border border-amber-500/20 bg-amber-500/10 text-accent-amber'
              : 'border border-rose-500/20 bg-rose-500/10 text-accent-rose'
          }`}
        >
          {isTerminatedError ? (
            <ShieldAlert className="mx-auto mb-2 h-12 w-12" />
          ) : (
            <XCircle className="mx-auto mb-2 h-12 w-12" />
          )}
          <h2 className="text-xl font-bold">{isTerminatedError ? 'Assessment Terminated' : 'Scorecard Unavailable'}</h2>
          <p className="mt-1 max-w-md text-sm text-ink-muted">{error || 'Session could not be located.'}</p>
        </div>
        <Link
          href="/candidate/aptitude"
          className="inline-flex items-center gap-2 rounded-xl bg-accent-cyan px-5 py-2.5 text-sm font-semibold text-white transition hover:bg-accent-cyan/90"
        >
          <RotateCcw className="h-4 w-4" />
          Return to Aptitude Hub
        </Link>
      </div>
    );
  }

  const { scorecard, templateTitle, candidateName, telemetry } = report;
  const {
    overallScore,
    percentile,
    totalQuestions,
    attempted,
    correct,
    incorrect,
    unanswered,
    accuracyPercent,
    trustScore,
    integrityVerdict,
    speedIndex,
    avgSecondsPerQuestion,
    accuracyVsSpeed,
    sectionalPercentile,
    radar,
    deltaVsPrevious,
    percentileBasis,
    normPoolSize,
    normPoolMin,
    cutoffScore,
    meetsCutoff,
    negativeMarking,
    penaltyPoints,
    sectionBreakdown,
    review = [],
  } = scorecard;

  const filteredReview = review.filter((item: AptitudeReviewItem) => {
    if (filter === 'correct') return item.isCorrect;
    if (filter === 'incorrect') return item.isAttempted && !item.isCorrect;
    if (filter === 'unanswered') return !item.isAttempted;
    return true;
  });

  const verdict = scoreVerdict(overallScore);
  const paceRushed =
    accuracyPercent < 50 &&
    avgSecondsPerQuestion != null &&
    avgSecondsPerQuestion < 25;
  const integrityLabel =
    integrityVerdict === 'clean'
      ? 'Clean session'
      : integrityVerdict === 'review'
        ? 'Review recommended'
        : 'Flagged for review';
  const integrityTone =
    integrityVerdict === 'clean'
      ? 'text-accent-emerald'
      : integrityVerdict === 'review'
        ? 'text-accent-amber'
        : 'text-accent-rose';

  const quadrant = {
    fast_accurate: 'Fast & accurate',
    fast_careless: 'Fast but error-prone',
    slow_accurate: 'Accurate but slow',
    slow_careless: 'Needs speed and accuracy work',
  }[accuracyVsSpeed ?? 'slow_accurate'];

  const filterPills: Array<{ id: typeof filter; label: string; count: number }> = [
    { id: 'all', label: 'All', count: review.length },
    { id: 'correct', label: 'Correct', count: correct },
    { id: 'incorrect', label: 'Incorrect', count: incorrect },
    { id: 'unanswered', label: 'Unanswered', count: unanswered },
  ];

  return (
    <div className="flex min-h-screen flex-col bg-canvas text-ink">
      <DashboardHeader />

      <main className="mx-auto w-full max-w-6xl flex-1 space-y-6 px-4 py-6 sm:px-6 sm:py-8 lg:px-8">
        {/* Header */}
        <div className="flex flex-col gap-4 border-b border-line pb-5 sm:flex-row sm:items-end sm:justify-between">
          <div className="min-w-0">
            <nav aria-label="Breadcrumb" className="flex items-center gap-1.5 text-xs text-ink-muted">
              <Link href="/candidate/aptitude" className="transition-colors hover:text-accent-cyan">
                Aptitude
              </Link>
              <span aria-hidden="true" className="text-ink-faint">/</span>
              <span className="text-ink">Assessment report</span>
            </nav>
            <h1 className="mt-1 text-xl font-bold tracking-tight text-ink sm:text-2xl">Assessment Report</h1>
            <p className="mt-1 truncate text-xs text-ink-muted sm:text-sm">
              {templateTitle || 'Aptitude Assessment'} · {candidateName || 'Verified Candidate'}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <a
              href={`/api/aptitude/sessions/${sessionId}/report/pdf`}
              target="_blank"
              rel="noreferrer"
              onClick={() => void logAptitudeEvent('pdf_download', sessionId)}
              className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-line bg-surface px-3.5 py-2 text-xs font-semibold text-ink transition hover:bg-surface-2"
              title="Open print-ready scorecard (save as PDF)"
            >
              <BookOpen className="h-3.5 w-3.5" />
              PDF
            </a>
            <button
              type="button"
              onClick={() => void handleShare()}
              className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-line bg-surface px-3.5 py-2 text-xs font-semibold text-ink transition hover:bg-surface-2"
              title="Copy shareable scorecard URL"
              aria-live="polite"
            >
              <Share2 className="h-3.5 w-3.5" />
              {shareStatus === 'copied' ? 'Copied!' : shareStatus === 'failed' ? 'Copy failed' : 'Share'}
            </button>
          </div>
        </div>

        {/* Summary: overall score + secondary metrics */}
        <section className="grid gap-4 lg:grid-cols-5">
          <div className="rounded-2xl border border-line bg-surface p-5 lg:col-span-2">
            <div className="flex items-start justify-between gap-2">
              <p className="text-[11px] font-semibold uppercase tracking-wider text-ink-faint">Overall score</p>
              <Award className="h-4 w-4 text-accent-cyan" />
            </div>
            <div className="mt-2 flex items-end gap-2">
              <span className="text-4xl font-black tabular-nums leading-none text-ink sm:text-5xl">{overallScore}%</span>
              <span className="pb-1 text-xs text-ink-muted">
                {correct}/{totalQuestions} correct
              </span>
            </div>
            <div className="mt-3 h-2 overflow-hidden rounded-full bg-inset">
              <div
                className="h-full rounded-full bg-gradient-to-r from-cyan-500 to-indigo-500 transition-all duration-500"
                style={{ width: `${Math.min(100, Math.max(0, overallScore))}%` }}
              />
            </div>
            <div className="mt-3 flex flex-wrap gap-1.5">
              <span className={`rounded-full border px-2.5 py-1 text-[10px] font-bold uppercase tracking-wide ${verdict.tone}`}>
                {verdict.label}
              </span>
              {cutoffScore != null && (
                <span
                  className={`rounded-full border px-2.5 py-1 text-[10px] font-bold uppercase tracking-wide ${
                    meetsCutoff
                      ? 'border-emerald-500/30 bg-emerald-500/10 text-accent-emerald'
                      : 'border-rose-500/30 bg-rose-500/10 text-accent-rose'
                  }`}
                >
                  {meetsCutoff ? 'Above' : 'Below'} cut-off · {cutoffScore}%
                </span>
              )}
              {deltaVsPrevious != null && (
                <span
                  className={`rounded-full border px-2.5 py-1 text-[10px] font-bold uppercase tracking-wide ${
                    deltaVsPrevious >= 0
                      ? 'border-emerald-500/30 bg-emerald-500/10 text-accent-emerald'
                      : 'border-rose-500/30 bg-rose-500/10 text-accent-rose'
                  }`}
                >
                  {deltaVsPrevious >= 0 ? '▲' : '▼'} {Math.abs(deltaVsPrevious)} pts vs last
                </span>
              )}
            </div>
            {negativeMarking && (
              <p className="mt-2 text-[10px] leading-relaxed text-ink-faint">
                Penalized score: {correct} correct − {penaltyPoints ?? 0} penalty (0.25 × {incorrect} wrong answers)
              </p>
            )}
          </div>

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-4 lg:col-span-3 lg:grid-cols-2 xl:grid-cols-4">
            <Metric
              label="Percentile"
              icon={TrendingUp}
              value={percentile != null ? formatPercentile(percentile) : 'N/A'}
              tone={percentile != null ? 'text-accent-violet' : 'text-ink-muted'}
              progress={normPoolMin ? ((normPoolSize ?? 0) / normPoolMin) * 100 : null}
              progressTone="bg-violet-500"
              sub={
                percentileBasis === 'norm_pool'
                  ? `vs ${normPoolSize} completed attempts`
                  : `Benchmarking · norm pool ${normPoolSize ?? 0}/${normPoolMin ?? 300}`
              }
            />
            <Metric
              label="Accuracy"
              icon={Target}
              value={`${accuracyPercent}%`}
              tone="text-accent-emerald"
              progress={accuracyPercent}
              progressTone="bg-emerald-500"
              sub={`${correct} of ${attempted} attempted`}
            />
            <Metric
              label="Pace"
              icon={Zap}
              value={paceRushed ? 'Rushed' : speedIndex}
              tone={paceRushed ? 'text-accent-rose' : 'text-ink'}
              sub={
                avgSecondsPerQuestion != null
                  ? `${avgSecondsPerQuestion}s / question${paceRushed ? ' · slow down for accuracy' : ''}`
                  : 'Response cadence'
              }
            />
            <Metric
              label="Integrity"
              icon={ShieldCheck}
              value={`${trustScore}/100`}
              tone={integrityTone}
              progress={trustScore}
              progressTone={
                integrityVerdict === 'clean'
                  ? 'bg-emerald-500'
                  : integrityVerdict === 'review'
                    ? 'bg-amber-500'
                    : 'bg-rose-500'
              }
              sub={integrityLabel}
            />
          </div>
        </section>

        {/* Section performance */}
        {Object.keys(sectionBreakdown || {}).length > 0 && (
          <section className="rounded-2xl border border-line bg-surface p-5">
            <div className="flex items-center justify-between gap-2">
              <h2 className="flex items-center gap-2 text-sm font-bold text-ink">
                <Brain className="h-4 w-4 text-accent-cyan" />
                Section performance
              </h2>
              <span className="hidden text-[11px] text-ink-faint sm:inline">Benchmark 60%</span>
            </div>
            <div className="mt-4 space-y-4">
              {Object.entries(sectionBreakdown || {}).map(([secName, stats]) => {
                const scorePct = stats.total > 0 ? Math.round((stats.correct / stats.total) * 100) : 0;
                const mins = Math.floor(stats.timeSpent / 60);
                const secs = Math.round(stats.timeSpent % 60);
                return (
                  <div key={secName}>
                    <div className="flex items-baseline justify-between gap-2 text-xs">
                      <span className="font-semibold text-ink">{secName}</span>
                      <span className="tabular-nums text-ink-muted">
                        {stats.correct}/{stats.total} correct · {scorePct}%
                        <span className="ml-2 text-ink-faint">
                          <Clock className="mr-1 inline h-3 w-3" />
                          {mins > 0 ? `${mins}m ` : ''}{secs}s
                        </span>
                        {sectionalPercentile?.[secName] != null && (
                          <span className="ml-2 font-semibold text-accent-violet">
                            {formatPercentile(sectionalPercentile[secName])}
                          </span>
                        )}
                      </span>
                    </div>
                    <div className="mt-1 h-2 overflow-hidden rounded-full bg-inset">
                      <div
                        className={`h-full rounded-full transition-all duration-500 ${
                          scorePct >= 60 ? 'bg-accent-emerald' : scorePct >= 40 ? 'bg-accent-amber' : 'bg-accent-rose'
                        }`}
                        style={{ width: `${scorePct}%` }}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </section>
        )}

        {/* Cognitive radar + accuracy/speed quadrant */}
        {radar && radar.length >= 3 && (() => {
          const axes = radar.length;
          const R = 78;
          const CX = 100;
          const CY = 92;
          const axisPoint = (i: number, frac: number) => {
            const angle = (Math.PI * 2 * i) / axes - Math.PI / 2;
            return [CX + R * frac * Math.cos(angle), CY + R * frac * Math.sin(angle)];
          };
          const polygon = (values: number[]) =>
            values.map((v, i) => axisPoint(i, Math.max(0, Math.min(100, v)) / 100).join(',')).join(' ');
          const gridRings = [0.25, 0.5, 0.75, 1];
          return (
            <section className="rounded-2xl border border-line bg-surface p-5">
              <div className="flex items-center justify-between gap-2">
                <h2 className="flex items-center gap-2 text-sm font-bold text-ink">
                  <TrendingUp className="h-4 w-4 text-accent-violet" />
                  Cognitive profile
                </h2>
                <span className="hidden text-[11px] text-ink-faint sm:inline">
                  Benchmark line: {Math.round(radar[0]?.benchmark ?? 60)}%
                </span>
              </div>

              <div className="mt-4 grid grid-cols-1 gap-4 lg:grid-cols-5">
                <div className="flex items-center justify-center rounded-xl border border-line bg-surface-2/50 p-3 lg:col-span-2">
                  <svg viewBox="0 0 200 184" className="w-full max-w-[240px] text-ink-muted" role="img" aria-label="Section scores vs benchmark">
                    {gridRings.map((frac, i) => (
                      <polygon
                        key={i}
                        points={Array.from({ length: axes }, (_, j) => axisPoint(j, frac).join(',')).join(' ')}
                        fill="none"
                        stroke="currentColor"
                        strokeOpacity="0.15"
                        strokeWidth="1"
                      />
                    ))}
                    {Array.from({ length: axes }, (_, i) => (
                      <line
                        key={i}
                        x1={CX}
                        y1={CY}
                        x2={axisPoint(i, 1)[0]}
                        y2={axisPoint(i, 1)[1]}
                        stroke="currentColor"
                        strokeOpacity="0.15"
                        strokeWidth="1"
                      />
                    ))}
                    <polygon points={polygon(radar.map((r) => r.score))} fill="rgba(6,182,212,0.18)" stroke="#06b6d4" strokeWidth="2" />
                    <polygon points={polygon(radar.map((r) => r.benchmark))} fill="none" stroke="#8b5cf6" strokeWidth="1.5" strokeDasharray="4 3" />
                    {radar.map((r, i) => {
                      const [x, y] = axisPoint(i, 1.14);
                      return (
                        <text key={i} x={x} y={y} textAnchor="middle" dominantBaseline="middle" fill="currentColor" fontSize="8" fontWeight="600">
                          {r.pillar.length > 10 ? `${r.pillar.slice(0, 9)}…` : r.pillar}
                        </text>
                      );
                    })}
                    {radar.map((r, i) => {
                      const [x, y] = axisPoint(i, Math.max(0, Math.min(100, r.score)) / 100);
                      return <circle key={`p${i}`} cx={x} cy={y} r="2.2" fill="#06b6d4" />;
                    })}
                  </svg>
                </div>

                <div className="space-y-3 lg:col-span-3">
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    {radar.map((r) => (
                      <div key={r.pillar} className="flex items-center justify-between gap-3 rounded-xl border border-line bg-surface-2/50 p-3">
                        <div className="min-w-0">
                          <p className="truncate text-xs font-semibold text-ink">{r.pillar}</p>
                          <p className="mt-0.5 text-[10px] text-ink-faint">Benchmark {Math.round(r.benchmark)}%</p>
                        </div>
                        <span className={`text-sm font-extrabold tabular-nums ${r.score >= r.benchmark ? 'text-accent-emerald' : 'text-accent-rose'}`}>
                          {Math.round(r.score)}%
                        </span>
                      </div>
                    ))}
                  </div>
                  <div className="rounded-xl border border-line bg-surface-2/50 p-3">
                    <p className="text-xs font-bold text-ink">Accuracy × speed — {quadrant}</p>
                    <p className="mt-0.5 text-[11px] leading-relaxed text-ink-muted">
                      {accuracyVsSpeed === 'fast_accurate' && 'High velocity with strong accuracy.'}
                      {accuracyVsSpeed === 'fast_careless' && 'Fast but error-prone. Slowing down ~15% usually lifts accuracy and percentile.'}
                      {accuracyVsSpeed === 'slow_accurate' && 'Accurate but slow. Speed drills on your weakest pillar convert accuracy into percentile.'}
                      {accuracyVsSpeed === 'slow_careless' && 'Both speed and accuracy need work. Retake a short sprint after targeted drills.'}
                    </p>
                  </div>
                </div>
              </div>
            </section>
          );
        })()}

        {/* Question review */}
        <section className="space-y-4">
          <div className="flex flex-col justify-between gap-3 border-b border-line pb-3 sm:flex-row sm:items-center">
            <div>
              <h2 className="flex items-center gap-2 text-sm font-bold text-ink">
                <BookOpen className="h-4 w-4 text-accent-cyan" />
                Question review
              </h2>
              <p className="mt-0.5 text-[11px] text-ink-muted">
                Your selection, the correct answer and the full solution for each question.
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-1 rounded-xl border border-line bg-surface-2 p-1 text-[11px]">
              <span className="hidden items-center gap-1 px-2 py-1 text-ink-faint sm:flex">
                <Filter className="h-3 w-3" />
              </span>
              {filterPills.map((pill) => (
                <button
                  key={pill.id}
                  type="button"
                  onClick={() => setFilter(pill.id)}
                  className={`cursor-pointer rounded-lg px-2.5 py-1 font-semibold transition ${
                    filter === pill.id ? 'bg-accent-cyan text-white' : 'text-ink-muted hover:text-ink'
                  }`}
                >
                  {pill.label} ({pill.count})
                </button>
              ))}
            </div>
          </div>

          <div className="space-y-3">
            {filteredReview.length === 0 ? (
              <div className="rounded-2xl border border-line bg-surface p-8 text-center text-sm text-ink-muted">
                No questions in this filter.
              </div>
            ) : (
              filteredReview.map((item: AptitudeReviewItem, idx: number) => {
                const hasOptions = Array.isArray(item.options) && item.options.length > 0;
                const hasPrompt = Boolean(item.prompt);
                const itemKey = item.id || String(idx);
                const isOpen = Boolean(openItems[itemKey]);

                return (
                  <div key={itemKey} className="overflow-hidden rounded-2xl border border-line bg-surface">
                    <button
                      type="button"
                      onClick={() => setOpenItems((prev) => ({ ...prev, [itemKey]: !prev[itemKey] }))}
                      aria-expanded={isOpen}
                      className="flex w-full cursor-pointer flex-wrap items-center justify-between gap-2 px-4 py-3 text-left transition-colors hover:bg-surface-2/60"
                    >
                      <div className="flex min-w-0 flex-wrap items-center gap-2">
                        <span className="rounded-md border border-line bg-surface-2 px-2 py-0.5 text-[11px] font-bold text-ink-muted">
                          Q{idx + 1}
                        </span>
                        <span className="text-xs font-semibold text-ink">{item.section}</span>
                        <span className="truncate text-[11px] text-ink-muted">· {item.topic}</span>
                        <span
                          className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${
                            item.difficulty === 'hard'
                              ? 'bg-rose-500/10 text-accent-rose'
                              : item.difficulty === 'medium'
                                ? 'bg-amber-500/10 text-accent-amber'
                                : 'bg-surface-2 text-ink-faint'
                          }`}
                        >
                          {item.difficulty}
                        </span>
                      </div>

                      <div className="flex items-center gap-3 text-[11px]">
                        <span className="flex items-center gap-1 text-ink-faint">
                          <Clock className="h-3 w-3" />
                          {Math.round(item.timeSpentSeconds || 0)}s
                        </span>
                        {item.isCorrect ? (
                          <span className="inline-flex items-center gap-1 font-semibold text-accent-emerald">
                            <CheckCircle2 className="h-3.5 w-3.5" /> Correct
                          </span>
                        ) : item.isAttempted ? (
                          <span className="inline-flex items-center gap-1 font-semibold text-accent-rose">
                            <XCircle className="h-3.5 w-3.5" /> Incorrect
                          </span>
                        ) : (
                          <span className="inline-flex items-center gap-1 font-medium text-ink-muted">
                            <HelpCircle className="h-3.5 w-3.5" /> Unanswered
                          </span>
                        )}
                        <span className="w-4 text-center font-mono text-sm font-bold text-ink-faint">{isOpen ? '−' : '+'}</span>
                      </div>
                    </button>

                    {isOpen && (
                      <div className="border-t border-line px-4 pb-4">
                        {hasPrompt && (
                          <p className="py-3 text-sm font-medium leading-relaxed text-ink">{item.prompt}</p>
                        )}

                        {hasOptions ? (
                          <div className="my-3 space-y-1.5">
                            {item.options!.map((opt: string, optIdx: number) => {
                              const isCorrectOption = optIdx === item.correctIndex;
                              const isSelectedByCandidate = optIdx === item.selectedOptionIndex;
                              return (
                                <div
                                  key={optIdx}
                                  className={`flex items-center gap-2 rounded-xl border px-3 py-2 text-xs ${
                                    isCorrectOption
                                      ? 'border-emerald-500/50 bg-emerald-500/10 text-ink'
                                      : isSelectedByCandidate
                                        ? 'border-rose-500/50 bg-rose-500/10 text-ink'
                                        : 'border-line bg-surface-2/40 text-ink-muted'
                                  }`}
                                >
                                  <span
                                    className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-md text-[10px] font-bold ${
                                      isCorrectOption
                                        ? 'bg-accent-emerald text-white'
                                        : isSelectedByCandidate
                                          ? 'bg-accent-rose text-white'
                                          : 'border border-line bg-surface text-ink-faint'
                                    }`}
                                  >
                                    {String.fromCharCode(65 + optIdx)}
                                  </span>
                                  <span className="min-w-0 flex-1">{opt}</span>
                                  {isCorrectOption && <span className="shrink-0 text-[10px] font-bold uppercase text-accent-emerald">Correct</span>}
                                  {isSelectedByCandidate && !isCorrectOption && (
                                    <span className="shrink-0 text-[10px] font-bold uppercase text-accent-rose">Yours</span>
                                  )}
                                </div>
                              );
                            })}
                          </div>
                        ) : (
                          <div className="my-2 rounded-lg bg-inset p-2.5 text-xs text-ink-muted">
                            Answer key: Option {String.fromCharCode(65 + item.correctIndex)} was correct.
                            {item.selectedOptionIndex !== null && item.selectedOptionIndex !== undefined
                              ? ` You chose Option ${String.fromCharCode(65 + item.selectedOptionIndex)}.`
                              : ' Not attempted.'}
                          </div>
                        )}

                        <div className="mt-3 space-y-2 border-t border-line pt-3">
                          {item.shortSolution && (
                            <div className="rounded-xl border border-emerald-500/20 bg-emerald-500/5 p-3">
                              <p className="flex items-center gap-1.5 text-[11px] font-bold text-accent-emerald">
                                <CheckCircle2 className="h-3.5 w-3.5" />
                                Short solution
                              </p>
                              <p className="mt-1 whitespace-pre-line text-xs leading-relaxed text-ink-muted">{item.shortSolution}</p>
                            </div>
                          )}

                          {(item.detailedSolution || item.explanation) && (
                            <div className="rounded-xl bg-inset p-3">
                              <p className="flex items-center gap-1.5 text-[11px] font-bold text-accent-cyan">
                                <Sparkles className="h-3.5 w-3.5" />
                                Detailed solution
                              </p>
                              <p className="mt-1 whitespace-pre-line text-xs leading-relaxed text-ink-muted">
                                {item.detailedSolution || item.explanation}
                              </p>
                            </div>
                          )}

                          {item.formula && (
                            <div className="flex items-center gap-2 rounded-lg border border-accent-cyan/30 bg-accent-cyan/5 p-2.5 text-xs text-ink">
                              <Zap className="h-3.5 w-3.5 shrink-0 text-accent-cyan" />
                              <div>
                                <span className="font-bold text-accent-cyan">Formula: </span>
                                <span className="font-mono">{item.formula}</span>
                              </div>
                            </div>
                          )}
                        </div>
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </section>

        {/* Integrity audit trail */}
        {telemetry && (
          <section className="rounded-2xl border border-line bg-surface p-5">
            <h3 className="flex items-center gap-2 text-sm font-bold text-ink">
              <ShieldCheck className="h-4 w-4 text-accent-emerald" />
              Integrity audit trail
            </h3>
            <div className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
              {([
                ['Tab switches', telemetry.tabSwitchCount],
                ['Fullscreen exits', telemetry.fullscreenExitCount],
                ['DevTools', telemetry.devtoolsOpenedCount],
                ['Copy / paste', telemetry.copyPasteAttempts],
              ] as Array<[string, unknown]>).map(([label, value]) => (
                <div key={label} className="rounded-lg border border-line bg-inset p-2.5">
                  <span className="block text-[10px] uppercase tracking-wide text-ink-faint">{label}</span>
                  <span className="text-base font-bold tabular-nums text-ink">{String(value ?? 0)}</span>
                </div>
              ))}
            </div>
          </section>
        )}

        {/* Next actions */}
        <div className="flex flex-col items-center justify-between gap-4 border-t border-line pt-5 sm:flex-row">
          <div className="text-center sm:text-left">
            <h3 className="text-sm font-bold text-ink">What next?</h3>
            <p className="mt-0.5 text-xs text-ink-muted">Try another track, or practice a real AI interview.</p>
          </div>
          <div className="flex flex-wrap items-center justify-center gap-2">
            <Link
              href="/candidate/aptitude"
              className="cursor-pointer rounded-xl border border-line bg-surface-2 px-4 py-2 text-xs font-semibold text-ink transition hover:bg-surface-3"
            >
              Other tracks
            </Link>
            <button
              type="button"
              onClick={() => router.push('/candidate/dashboard')}
              className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-accent-cyan px-4 py-2 text-xs font-semibold text-white transition hover:bg-accent-cyan/90"
            >
              Back to dashboard
            </button>
          </div>
        </div>
      </main>
    </div>
  );
}
