'use client';

import React from 'react';
import { CandidatePracticeStats } from '@/types/practice';

interface PracticeHeaderStatsProps {
  stats: CandidatePracticeStats;
}

export const PracticeHeaderStats: React.FC<PracticeHeaderStatsProps> = ({ stats }) => {
  const metrics = [
    { label: 'Drills completed', value: String(stats.totalDrillsCompleted) },
    { label: 'Average score', value: `${stats.averageScore}%` },
    { label: 'Practice time', value: `${stats.totalPracticeMinutes} min` },
    { label: 'Readiness', value: `${stats.readinessPercentage}%` },
  ];

  return (
    <div className="grid grid-cols-2 gap-px overflow-hidden rounded-xl border border-line bg-line md:grid-cols-4">
      {metrics.map((metric) => (
        <div key={metric.label} className="bg-surface p-4">
          <p className="kicker">{metric.label}</p>
          <p className="mt-1.5 text-xl font-bold tabular-nums text-ink">{metric.value}</p>
        </div>
      ))}
    </div>
  );
};
