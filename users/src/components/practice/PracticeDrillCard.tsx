'use client';

import React from 'react';
import { PracticeDrillItem } from '@/types/practice';
import { ArrowRight, Clock } from 'lucide-react';

interface PracticeDrillCardProps {
  drill: PracticeDrillItem;
  onStartDrill: (drill: PracticeDrillItem) => void;
}

const DIFFICULTY: Record<string, { label: string; dot: string }> = {
  BEGINNER: { label: 'Beginner', dot: 'bg-emerald-500' },
  INTERMEDIATE: { label: 'Intermediate', dot: 'bg-amber-500' },
  ADVANCED: { label: 'Advanced', dot: 'bg-rose-500' },
};

export const PracticeDrillCard: React.FC<PracticeDrillCardProps> = ({ drill, onStartDrill }) => {
  const difficulty = DIFFICULTY[drill.difficulty] ?? {
    label: String(drill.difficulty ?? '').toLowerCase(),
    dot: 'bg-ink-faint',
  };
  const categoryLabel = drill.category.replaceAll('_', ' ').toLowerCase();

  return (
    <article className="group flex flex-col justify-between rounded-xl border border-line bg-surface p-5 transition-colors hover:border-line-strong">
      <div>
        <div className="flex items-center justify-between gap-2">
          <span className="truncate text-xs font-mono font-semibold uppercase tracking-wider text-ink-muted">
            {categoryLabel}
          </span>
          <span className="inline-flex shrink-0 items-center gap-1.5 text-xs font-medium text-ink-muted">
            <span className={`h-1.5 w-1.5 rounded-full ${difficulty.dot}`} />
            {difficulty.label}
          </span>
        </div>

        <h3 className="mt-3 line-clamp-2 text-sm font-semibold leading-snug text-ink transition-colors group-hover:text-accent-blue">
          {drill.title}
        </h3>
        <p className="mt-1 line-clamp-2 text-xs leading-relaxed text-ink-muted">
          {drill.description}
        </p>

        {drill.coreSkillsTested.length > 0 && (
          <div className="mt-3 flex flex-wrap gap-1.5">
            {drill.coreSkillsTested.slice(0, 4).map((skill) => (
              <span
                key={skill}
                className="rounded border border-line bg-surface-2 px-1.5 py-0.5 text-xs text-ink-muted"
              >
                {skill}
              </span>
            ))}
          </div>
        )}
      </div>

      <div className="mt-4 flex items-center justify-between gap-3 border-t border-line pt-3">
        <div className="flex items-center gap-3 text-xs text-ink-muted">
          <span className="inline-flex items-center gap-1">
            <Clock className="h-3 w-3" />
            {drill.estimatedMinutes} min
          </span>
          {drill.userBestScore !== undefined ? (
            <span className="font-medium text-accent-emerald">Best {drill.userBestScore}</span>
          ) : (
            <span>Not attempted</span>
          )}
        </div>

        <button
          type="button"
          onClick={() => onStartDrill(drill)}
          className="inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs font-semibold text-accent-blue transition-colors hover:bg-accent-blue/10 cursor-pointer"
        >
          <span>Start</span>
          <ArrowRight className="h-3 w-3" />
        </button>
      </div>
    </article>
  );
};
