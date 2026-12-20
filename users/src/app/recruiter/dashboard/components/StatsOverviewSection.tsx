import { Award, Briefcase, Sparkles, TrendingUp, Users } from 'lucide-react';
import { SkeletonStatCards } from '@/components/ui';
import type { OverviewStats } from '../dashboard-types';

function displayNumber(value: number | null | undefined): number | '—' {
  return typeof value === 'number' && Number.isFinite(value) ? value : '—';
}

export function StatsOverviewSection({
  overview,
  loading = false,
}: {
  overview: OverviewStats | null;
  loading?: boolean;
}) {
  if (!overview) {
    if (loading) return <SkeletonStatCards count={4} />;

    return (
      <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="card-panel-hover p-5 space-y-4">
          <span className="kicker">Recruiter overview</span>
          <p className="kpi-value">—</p>
          <p className="text-[11px] text-ink-faint">Overview data is unavailable right now.</p>
        </div>
      </section>
    );
  }

  const totalCandidates = displayNumber(overview.totalCandidates);
  const activePositions = displayNumber(overview.activePositions);
  const avgScore = displayNumber(overview.avgMatchScore);
  const demoRemaining = displayNumber(overview.freeDemosRemaining);
  const demoTotal = displayNumber(overview.freeDemosTotal);
  const demoDuration = displayNumber(overview.demoDurationMinutes);
  const quotaAvailable = demoRemaining !== '—' && demoTotal !== '—';

  return (
    <section className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
      {/* STAT CARD 1 */}
      <div className="card-panel-hover p-5 space-y-4">
        <div className="flex items-center justify-between">
          <span className="kicker">Total Candidates Screened</span>
          <div className="p-2 rounded-lg bg-accent-blue/10 text-accent-blue border border-accent-blue/30 shadow-2xs">
            <Users className="w-4 h-4" />
          </div>
        </div>
        <div className="flex items-baseline justify-between">
          <span className="kpi-value">{totalCandidates}</span>
          <span className="text-xs font-mono font-semibold text-accent-emerald flex items-center gap-0.5">
            {typeof overview.totalCandidates === 'number' && overview.totalCandidates > 0 ? (
              <>
                <TrendingUp className="w-3.5 h-3.5" /> Pipeline Active
              </>
            ) : (
              <span className="text-ink-muted">—</span>
            )}
          </span>
        </div>
        <p className="text-[11px] text-ink-faint">Across all configured technical roles</p>
      </div>

      {/* STAT CARD 2 */}
      <div className="card-panel-hover p-5 space-y-4">
        <div className="flex items-center justify-between">
          <span className="kicker">Active Job Openings</span>
          <div className="p-2 rounded-lg bg-surface-2 text-ink-muted border border-line shadow-2xs">
            <Briefcase className="w-4 h-4" />
          </div>
        </div>
        <div className="flex items-baseline justify-between">
          <span className="kpi-value">{activePositions}</span>
          <span className="text-xs font-mono text-accent-blue font-semibold">
            {typeof overview.activePositions === 'number' && overview.activePositions > 0
              ? `${overview.activePositions} Active`
              : '—'}
          </span>
        </div>
        <p className="text-[11px] text-ink-faint">Active AI rubrics configured</p>
      </div>

      {/* STAT CARD 3 */}
      <div className="card-panel-hover p-5 space-y-4">
        <div className="flex items-center justify-between">
          <span className="kicker">Avg AI Match Score</span>
          <div className="p-2 rounded-lg bg-accent-emerald/10 text-accent-emerald border border-accent-emerald/30 shadow-2xs">
            <Award className="w-4 h-4" />
          </div>
        </div>
        <div className="flex items-baseline justify-between">
          <span className="kpi-value">{avgScore === '—' ? '—' : `${avgScore}%`}</span>
          <span className="text-xs font-mono font-semibold text-accent-emerald">
            {avgScore === '—'
              ? '—'
              : avgScore >= 80
              ? 'High Benchmark'
              : avgScore > 0
              ? 'Standard'
              : '—'}
          </span>
        </div>
        <p className="text-[11px] text-ink-faint">Multi-factor technical rubric evaluation</p>
      </div>

      {/* STAT CARD 4: FREE DEMO ALLOWANCE & QUOTA */}
      <div className="card-panel-hover p-5 space-y-4">
        <div className="flex items-center justify-between">
          <span className="kicker">Free Screening Quota</span>
          <div className="p-2 rounded-lg bg-accent-blue/10 text-accent-blue border border-accent-blue/30 shadow-2xs">
            <Sparkles className="w-4 h-4" />
          </div>
        </div>
        <div className="flex items-baseline justify-between">
          <span className="kpi-value">
            {demoRemaining}
            {quotaAvailable && (
              <span className="text-xs font-normal text-ink-faint"> / {demoTotal} Left</span>
            )}
          </span>
          <span className="text-xs font-mono font-semibold text-accent-blue">
            {demoDuration === '—' ? 'Limit unavailable' : `${demoDuration}-Min Limit`}
          </span>
        </div>
        <p className="text-[11px] text-ink-faint">
          {demoRemaining === 0
            ? 'Trial allowance exhausted • Organization wallet active'
            : 'Complimentary screening trials for evaluation'}
        </p>
      </div>
    </section>
  );
}
