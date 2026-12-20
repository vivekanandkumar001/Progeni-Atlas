'use client';

import React, { useEffect, useState } from 'react';
import Link from 'next/link';
import { Lightbulb, Play, Target } from 'lucide-react';
import { Skeleton } from '@/components/ui';
import { fetchCompetencyProfile, type CompetencyProfile } from '@/lib/api';

const BAR_COLORS = ['bg-cyan-400', 'bg-emerald-400', 'bg-indigo-400', 'bg-sky-400', 'bg-amber-400'];

/**
 * Flat competency map - thin single-pixel bars, no boxes, no shadows.
 * One server-side aggregation (canonical taxonomy) instead of fetching every
 * scorecard on the client.
 */
export const CompetencyMap: React.FC = () => {
  const [profile, setProfile] = useState<CompetencyProfile | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let cancelled = false;
    void (async () => {
      try {
        const data = await fetchCompetencyProfile();
        if (cancelled) return;
        if (data === null) {
          setFailed(true);
        } else {
          setProfile(data);
        }
      } catch {
        if (!cancelled) setFailed(true);
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  const competencies = profile?.competencies ?? [];
  const hasData = competencies.length > 0;
  const strongest = profile?.strongest ?? null;
  const weakest = profile?.weakest ?? null;
  const scoredSessions = profile?.scoredSessions ?? 0;

  return (
    <div>
      <div className="mb-3 flex items-baseline justify-between gap-3">
        <h2 className="kicker">Competency map</h2>
        {loading ? (
          <Skeleton className="h-3 w-28" />
        ) : (
          <span
            className="font-mono text-[11px] text-ink-faint"
            title="Scorecards from interviews and assessments that carry competency data"
          >
            {failed
              ? 'Unavailable'
              : scoredSessions > 0
                ? `${scoredSessions} scorecard${scoredSessions === 1 ? '' : 's'}`
                : 'No scored sessions'}
          </span>
        )}
      </div>

      {loading ? (
        <div aria-hidden="true" className="divide-y divide-line border-t border-line">
          {Array.from({ length: 4 }).map((_, idx) => (
            <div key={idx} className="space-y-2 py-3">
              <div className="flex items-center justify-between gap-3">
                <Skeleton className="h-3.5 w-36" />
                <Skeleton className="h-3.5 w-12" />
              </div>
              <Skeleton className="h-[3px] w-full rounded-full" />
            </div>
          ))}
        </div>
      ) : failed ? (
        <div className="border-t border-line pt-5">
          <p className="text-xs leading-relaxed text-ink-muted">
            Competency scores could not be loaded. Refresh the page to try again.
          </p>
        </div>
      ) : !hasData ? (
        <div className="border-t border-line pt-5">
          <p className="text-xs leading-relaxed text-ink-muted">
            Scores appear once an interview includes competency feedback. They are averaged across every session with scored competency data.
          </p>
          <Link
            href="/candidate/practice"
            className="btn-primary-gradient mt-3 inline-flex cursor-pointer items-center gap-2 rounded-lg px-4 py-2 text-xs font-bold text-on-brand transition-all"
          >
            <Play className="h-3.5 w-3.5 fill-current" />
            Start your first practice interview
          </Link>
        </div>
      ) : (
        <ul className="divide-y divide-line border-t border-line">
          {competencies.map((item, idx) => (
            <li key={item.id} className="py-3">
              <div className="mb-1.5 flex items-center justify-between gap-3 text-xs">
                <span className="truncate font-semibold text-ink" title={(item.rawNames ?? []).join(', ')}>
                  {item.label}
                </span>
                <span className="shrink-0 font-mono font-bold tabular-nums text-ink">
                  {item.score}
                  <span className="text-ink-faint">/100</span>
                </span>
              </div>
              <div className="h-[3px] w-full overflow-hidden rounded-full bg-surface-3">
                <div
                  className={`h-full rounded-full ${BAR_COLORS[idx % BAR_COLORS.length]} transition-all duration-700`}
                  style={{ width: `${Math.max(0, Math.min(100, item.score))}%` }}
                />
              </div>
            </li>
          ))}
        </ul>
      )}

      {strongest && !loading && (
        <p className="mt-4 flex items-start gap-2 border-t border-line pt-3 text-[11px] leading-normal text-ink-muted">
          <Lightbulb className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent-amber" />
          <span>
            <span className="font-semibold text-ink">Strongest:</span> {strongest.label} — {strongest.score}/100 across{' '}
            {strongest.sessions} scorecard{strongest.sessions === 1 ? '' : 's'}.
          </span>
        </p>
      )}
      {weakest && strongest && weakest.id !== strongest.id && !loading && (
        <p className="mt-2 flex items-start gap-2 text-[11px] leading-normal text-ink-muted">
          <Target className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent-cyan" />
          <span>
            <span className="font-semibold text-ink">Focus area:</span> {weakest.label} — {weakest.score}/100
            {weakest.score < weakest.benchmark ? ` (benchmark ${weakest.benchmark})` : ''}.
          </span>
        </p>
      )}
    </div>
  );
};
