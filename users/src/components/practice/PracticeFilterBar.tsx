'use client';

import React from 'react';
import { PracticeCategory } from '@/types/practice';
import { Search } from 'lucide-react';

interface PracticeFilterBarProps {
  selectedCategory: PracticeCategory;
  onSelectCategory: (cat: PracticeCategory) => void;
  selectedDifficulty: string;
  onSelectDifficulty: (diff: string) => void;
  searchQuery: string;
  onSearchChange: (q: string) => void;
  totalFilteredCount: number;
}

const DOMAINS: { id: PracticeCategory; label: string }[] = [
  { id: 'ALL', label: 'All topics' },
  { id: 'SYSTEM_DESIGN', label: 'System design' },
  { id: 'DATA_STRUCTURES', label: 'Data structures' },
  { id: 'DISTRIBUTED_SYSTEMS', label: 'Distributed systems' },
  { id: 'DATABASE_INTERNALS', label: 'Databases' },
  { id: 'BEHAVIORAL', label: 'Behavioral' },
];

const DIFFICULTIES = [
  { id: 'ALL', label: 'All levels' },
  { id: 'BEGINNER', label: 'Beginner' },
  { id: 'INTERMEDIATE', label: 'Intermediate' },
  { id: 'ADVANCED', label: 'Advanced' },
];

export const PracticeFilterBar: React.FC<PracticeFilterBarProps> = ({
  selectedCategory,
  onSelectCategory,
  selectedDifficulty,
  onSelectDifficulty,
  searchQuery,
  onSearchChange,
  totalFilteredCount
}) => {
  return (
    <div className="space-y-3">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-muted" />
          <input
            type="search"
            aria-label="Search drills"
            placeholder="Search drills by topic or skill"
            value={searchQuery}
            onChange={(e) => onSearchChange(e.target.value)}
            className="w-full rounded-lg border border-line bg-surface py-2 pl-9 pr-3 text-sm text-ink placeholder:text-ink-faint transition-colors hover:border-line-strong focus:border-accent-blue focus:outline-none"
          />
        </div>
        <div className="flex items-center justify-between gap-3 sm:justify-end">
          <label htmlFor="drill-difficulty" className="sr-only">
            Difficulty
          </label>
          <select
            id="drill-difficulty"
            value={selectedDifficulty}
            onChange={(e) => onSelectDifficulty(e.target.value)}
            className="rounded-lg border border-line bg-surface px-3 py-2 text-xs font-medium text-ink transition-colors hover:border-line-strong focus:border-accent-blue focus:outline-none cursor-pointer"
          >
            {DIFFICULTIES.map((difficulty) => (
              <option key={difficulty.id} value={difficulty.id}>
                {difficulty.label}
              </option>
            ))}
          </select>
          <span className="whitespace-nowrap text-xs tabular-nums text-ink-muted">
            {totalFilteredCount} drills
          </span>
        </div>
      </div>

      <div className="-mb-px flex items-center gap-1 overflow-x-auto border-b border-line scrollbar-none">
        {DOMAINS.map((domain) => {
          const isActive = selectedCategory === domain.id;
          return (
            <button
              key={domain.id}
              type="button"
              onClick={() => onSelectCategory(domain.id)}
              aria-pressed={isActive}
              className={`whitespace-nowrap border-b-2 px-3 py-2 text-xs font-medium transition-colors cursor-pointer ${
                isActive
                  ? 'border-accent-blue text-ink'
                  : 'border-transparent text-ink-muted hover:text-ink'
              }`}
            >
              {domain.label}
            </button>
          );
        })}
      </div>
    </div>
  );
};
