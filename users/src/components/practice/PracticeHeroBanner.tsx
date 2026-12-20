'use client';

import React from 'react';
import { PracticeDrillItem } from '@/types/practice';
import { ArrowRight, Sparkles } from 'lucide-react';

interface PracticeHeroBannerProps {
  recommendedDrill?: PracticeDrillItem;
  onLaunchWarmup: (drill: PracticeDrillItem) => void;
}

export const PracticeHeroBanner: React.FC<PracticeHeroBannerProps> = ({
  recommendedDrill,
  onLaunchWarmup
}) => {
  // No invented fallback drill: without a real recommendation the strip is
  // simply absent.
  if (!recommendedDrill) return null;

  return (
    <section className="flex flex-col gap-3 rounded-xl border border-line bg-surface p-4 sm:flex-row sm:items-center sm:justify-between">
      <div className="flex min-w-0 items-start gap-3">
        <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-accent-blue" />
        <div className="min-w-0">
          <p className="kicker">
            Recommended · ~{recommendedDrill.estimatedMinutes} min
          </p>
          <p className="truncate text-sm font-semibold text-ink">{recommendedDrill.title}</p>
          {recommendedDrill.recommendedReason && (
            <p className="line-clamp-1 text-xs text-ink-muted">{recommendedDrill.recommendedReason}</p>
          )}
        </div>
      </div>
      <button
        type="button"
        onClick={() => onLaunchWarmup(recommendedDrill)}
        className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-lg bg-accent-blue px-3.5 py-2 text-xs font-semibold text-white transition-colors hover:bg-accent-blue-hover cursor-pointer"
      >
        <span>Start warmup</span>
        <ArrowRight className="h-3.5 w-3.5" />
      </button>
    </section>
  );
};
