'use client';

import React, { useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { FileText } from 'lucide-react';
import { PracticeInterviewSetup } from '@/components/practice/PracticeInterviewSetup';
import { PracticeDrillBrowser } from '@/components/practice/PracticeDrillBrowser';

const TABS = [
  { id: 'mock', label: 'Mock interview' },
  { id: 'drills', label: 'Drill lab' },
] as const;

export function PracticeLabClient() {
  const searchParams = useSearchParams();
  const initialMode = searchParams.get('mode') === 'drills' || !!searchParams.get('skill') ? 'drills' : 'mock';
  const initialSkill = searchParams.get('skill') || undefined;
  const [activeTab, setActiveTab] = useState<'mock' | 'drills'>(initialMode);

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <p className="kicker">Practice</p>
          <h1 className="mt-1 text-2xl font-bold tracking-tight text-ink">Practice workspace</h1>
          <p className="mt-1 text-sm text-ink-muted">
            Run a timed mock interview or work through short, targeted drills.
          </p>
        </div>
        <Link
          href="/candidate/reports?tab=practice"
          className="inline-flex items-center gap-1.5 text-xs font-semibold text-accent-blue hover:underline"
        >
          <FileText className="w-3.5 h-3.5" />
          <span>Past practice reports</span>
        </Link>
      </div>

      <div className="border-b border-line">
        <nav className="-mb-px flex gap-6" role="tablist" aria-label="Practice modes">
          {TABS.map((tab, index) => {
            const isActive = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                id={`practice-tab-${tab.id}`}
                aria-selected={isActive}
                aria-controls={`practice-panel-${tab.id}`}
                tabIndex={isActive ? 0 : -1}
                onClick={() => setActiveTab(tab.id)}
                onKeyDown={(event) => {
                  if (event.key !== 'ArrowRight' && event.key !== 'ArrowLeft') return;
                  event.preventDefault();
                  const step = event.key === 'ArrowRight' ? 1 : TABS.length - 1;
                  const next = TABS[(index + step) % TABS.length];
                  setActiveTab(next.id);
                  document.getElementById(`practice-tab-${next.id}`)?.focus();
                }}
                className={`border-b-2 px-0.5 pb-2.5 text-xs font-semibold transition-colors cursor-pointer ${
                  isActive
                    ? 'border-accent-blue text-ink'
                    : 'border-transparent text-ink-muted hover:text-ink'
                }`}
              >
                {tab.label}
              </button>
            );
          })}
        </nav>
      </div>

      <div role="tabpanel" id={`practice-panel-${activeTab}`} aria-labelledby={`practice-tab-${activeTab}`}>
        {activeTab === 'mock' ? (
          <PracticeInterviewSetup />
        ) : (
          <PracticeDrillBrowser embedded={true} initialSkill={initialSkill} />
        )}
      </div>
    </div>
  );
}
