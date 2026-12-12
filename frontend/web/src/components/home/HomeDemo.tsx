'use client';

import React, { useState } from 'react';
import Image from 'next/image';
import { Terminal } from 'lucide-react';

type CodeTab = 'python' | 'cpp' | 'ts';

const CODE_SNIPPETS: Record<
  CodeTab,
  {
    filename: string;
    runtime: string;
    lines: React.ReactNode[];
  }
> = {
  python: {
    filename: 'Solution.py',
    runtime: 'Python 3.12',
    lines: [
      <span key="py-1">
        <span className="text-inverse-violet">class</span> <span className="text-yellow-300">Solution</span>:
      </span>,
      <div key="py-2" className="pl-4">
        <span className="text-inverse-violet">def</span>{' '}
        <span className="text-inverse-cyan">maxSlidingWindow</span>(self, nums:{' '}
        <span className="text-inverse-cyan">list[int]</span>, k:{' '}
        <span className="text-inverse-cyan">int</span>) -&gt;{' '}
        <span className="text-inverse-cyan">list[int]</span>:
      </div>,
      <div key="py-3" className="pl-4">
        dq = collections.<span className="text-inverse-cyan">deque</span>(){' '}
        <span className="text-inverse-ink-faint"># monotonic queue</span>
      </div>,
      <div key="py-4" className="pl-4">res = []</div>,
    ],
  },
  cpp: {
    filename: 'Solution.cpp',
    runtime: 'C++20 (GCC)',
    lines: [
      <span key="cpp-1">
        <span className="text-inverse-violet">class</span> <span className="text-yellow-300">Solution</span> {'{'}
      </span>,
      <div key="cpp-2" className="pl-4">
        <span className="text-inverse-violet">public</span>:{' '}
        <span className="text-inverse-cyan">vector&lt;int&gt;</span>{' '}
        <span className="text-inverse-cyan">maxSlidingWindow</span>(vector&lt;int&gt;&amp; nums,{' '}
        <span className="text-inverse-violet">int</span> k) {'{'}
      </div>,
      <div key="cpp-3" className="pl-4">
        deque&lt;<span className="text-inverse-violet">int</span>&gt; dq;{' '}
        <span className="text-inverse-ink-faint">{'// monotonic queue'}</span>
      </div>,
      <div key="cpp-4" className="pl-4">
        vector&lt;<span className="text-inverse-violet">int</span>&gt; res;
      </div>,
    ],
  },
  ts: {
    filename: 'Solution.ts',
    runtime: 'TypeScript 5.x',
    lines: [
      <span key="ts-1">
        <span className="text-inverse-violet">export function</span>{' '}
        <span className="text-inverse-cyan">maxSlidingWindow</span>(nums:{' '}
        <span className="text-yellow-300">number[]</span>, k: <span className="text-yellow-300">number</span>):{' '}
        <span className="text-yellow-300">number[]</span> {'{'}
      </span>,
      <div key="ts-2" className="pl-4">
        <span className="text-inverse-violet">const</span> dq: <span className="text-yellow-300">number[]</span> = [];
      </div>,
      <div key="ts-3" className="pl-4">
        <span className="text-inverse-violet">const</span> res: <span className="text-yellow-300">number[]</span> = [];{' '}
        <span className="text-inverse-ink-faint">{'// monotonic queue'}</span>
      </div>,
      <div key="ts-4" className="pl-4">
        <span className="text-inverse-violet">return</span> res;
      </div>,
    ],
  },
};

const TABS: { id: CodeTab; label: string }[] = [
  { id: 'python', label: 'Python' },
  { id: 'cpp', label: 'C++' },
  { id: 'ts', label: 'TypeScript' },
];

/**
 * Static interface preview of the interview room. Deliberately labelled as a
 * preview — the production page must never pretend a marketing mock is a live
 * call (no ticking timer, no invented pass counts, no fake candidate names).
 */
export function HomeDemo() {
  const [activeTab, setActiveTab] = useState<CodeTab>('python');
  const snippet = CODE_SNIPPETS[activeTab];

  return (
    <div className="relative overflow-hidden rounded-xl border border-inverse-line bg-inverse-canvas text-white shadow-sm">
      {/* Window titlebar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-inverse-line bg-inverse-surface px-3.5 py-2.5 text-xs">
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-1.5" aria-hidden="true">
            <span className="inline-block h-2.5 w-2.5 rounded-full bg-rose-500/70" />
            <span className="inline-block h-2.5 w-2.5 rounded-full bg-amber-500/70" />
            <span className="inline-block h-2.5 w-2.5 rounded-full bg-emerald-500/70" />
          </div>
          <span className="rounded-md border border-inverse-line px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-inverse-ink-muted">
            Interface preview
          </span>
        </div>
        <span className="font-mono text-[11px] text-inverse-ink-faint">Sample interview room</span>
      </div>

      {/* Video tiles */}
      <div className="grid grid-cols-2 gap-2 bg-inverse-canvas p-2.5 sm:gap-3 sm:p-3">
        <div className="relative overflow-hidden rounded-lg border border-inverse-line bg-inverse-surface-2">
          <div className="relative h-28 w-full sm:h-40">
            <Image
              src="/avatars/interviewer_female.jpg"
              alt="AI interviewer preview"
              fill
              sizes="(max-width: 640px) 100vw, 25vw"
              className="object-cover object-center"
            />
            <div className="absolute inset-x-2.5 bottom-2.5">
              <span className="rounded-md border border-inverse-line bg-inverse-canvas/90 px-2 py-1 text-[11px] font-semibold text-white">
                AI interviewer
              </span>
            </div>
          </div>
        </div>

        <div className="relative overflow-hidden rounded-lg border border-inverse-line bg-inverse-surface-2">
          <div className="relative h-28 w-full sm:h-40">
            <Image
              src="/avatars/candidate_male.jpg"
              alt="Candidate camera preview"
              fill
              sizes="(max-width: 640px) 100vw, 25vw"
              className="object-cover object-center"
            />
            <div className="absolute inset-x-2.5 bottom-2.5">
              <span className="rounded-md border border-inverse-line bg-inverse-canvas/90 px-2 py-1 text-[11px] font-semibold text-white">
                Your camera
              </span>
            </div>
          </div>
        </div>
      </div>

      {/* Code workspace */}
      <div className="border-t border-inverse-line bg-inverse-canvas p-3 font-mono text-xs">
        <div className="mb-2 flex flex-wrap items-center justify-between gap-2 border-b border-inverse-line pb-2">
          <div className="flex items-center gap-2">
            <Terminal className="h-3.5 w-3.5 text-inverse-cyan" aria-hidden="true" />
            <span className="text-[11px] font-bold text-inverse-ink-muted">{snippet.filename}</span>
          </div>
          <div className="flex gap-1 text-[10px]" role="group" aria-label="Preview code language">
            {TABS.map((tab) => (
              <button
                key={tab.id}
                type="button"
                aria-pressed={activeTab === tab.id}
                onClick={() => setActiveTab(tab.id)}
                className={`cursor-pointer rounded px-2.5 py-1 transition-colors ${
                  activeTab === tab.id
                    ? 'border border-cyan-500/40 bg-cyan-500/15 text-inverse-cyan'
                    : 'text-inverse-ink-muted hover:text-white'
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        <div className="space-y-1 leading-relaxed text-inverse-ink-muted">
          {snippet.lines.map((lineNode, idx) => {
            const lineNo = idx + 1;
            const isActiveLine = lineNo === 3;
            return (
              <div
                key={`${activeTab}-${lineNo}`}
                className={
                  isActiveLine
                    ? '-mx-1 flex gap-3 rounded border-l-2 border-cyan-400 bg-cyan-500/10 px-1 py-0.5'
                    : 'flex gap-3'
                }
              >
                <span
                  className={`w-4 select-none ${
                    isActiveLine ? 'font-bold text-inverse-cyan' : 'text-inverse-ink-faint'
                  }`}
                >
                  {lineNo}
                </span>
                <div className="min-w-0 flex-1 overflow-x-auto">{lineNode}</div>
              </div>
            );
          })}
        </div>

        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 rounded-lg border border-inverse-line bg-inverse-surface px-3 py-2 text-[11px] text-inverse-ink-muted">
          <span>{snippet.runtime} · sample problem</span>
          <span className="font-mono">Read-only preview</span>
        </div>
      </div>
    </div>
  );
}
