'use client';

import React, { useState } from 'react';
import {
  Check,
  FileText,
  Layers,
  Mic,
  Pencil,
  Play,
  ShieldCheck,
  Terminal,
  Webhook,
} from 'lucide-react';

type PanelProps = {
  label: string;
  meta?: string;
  footer?: React.ReactNode;
  children: React.ReactNode;
};

/** Product-window frame shared by the illustrative tour panels. */
function Panel({ label, meta, footer, children }: PanelProps) {
  return (
    <div className="overflow-hidden rounded-xl border border-line bg-surface shadow-sm">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-surface-2 px-4 py-2.5">
        <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-ink-faint">{label}</span>
        {meta && <span className="text-[11px] text-ink-faint">{meta}</span>}
      </div>

      <div className="p-4 sm:p-5">{children}</div>

      {footer && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1.5 border-t border-line bg-surface-2 px-4 py-2.5 text-[11px] text-ink-muted">
          {footer}
        </div>
      )}
    </div>
  );
}

function Waveform({ className = '' }: { className?: string }) {
  return (
    <span className={`flex h-4 items-end gap-[2px] ${className}`} aria-hidden="true">
      {[5, 9, 6, 12, 8, 4, 10, 6, 11, 5].map((height, index) => (
        <span key={index} className="w-[2px] rounded-full bg-current" style={{ height: `${height}px` }} />
      ))}
    </span>
  );
}

const INTERVIEW_TURNS = [
  {
    speaker: 'ai' as const,
    at: '12:04',
    text: 'You said the cache sits at the service layer. What happens when 50,000 requests miss the same key at once?',
  },
  {
    speaker: 'candidate' as const,
    at: '12:31',
    text: 'I would add a short lock so one worker rebuilds the value while the rest wait, then serve stale data briefly.',
  },
  {
    speaker: 'ai' as const,
    at: '12:48',
    text: 'How would you keep that lock from becoming the new bottleneck?',
  },
];

export function InterviewTabVisual() {
  return (
    <Panel
      label="Interview transcript"
      meta="Illustrative session"
      footer={
        <>
          <Mic className="h-3.5 w-3.5 text-accent-blue" aria-hidden="true" />
          <span>Transcript and audio replay stay with the session.</span>
          <span aria-hidden="true" className="text-ink-faint">·</span>
          <ShieldCheck className="h-3.5 w-3.5 text-accent-emerald" aria-hidden="true" />
          <span>Counters disclosed to the candidate</span>
        </>
      }
    >
      <div className="overflow-hidden rounded-lg border border-line">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-surface-2 px-3 py-2">
          <span className="text-[11px] font-semibold text-ink">Question 3 of 7</span>
          <span className="font-mono text-[10px] text-ink-faint">18:42 elapsed</span>
        </div>

        <ol className="divide-y divide-line">
          {INTERVIEW_TURNS.map((turn) => {
            const isAi = turn.speaker === 'ai';
            return (
              <li key={turn.at} className="flex gap-2.5 px-3 py-3">
                <span
                  className={`mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full font-mono text-[9px] font-bold ${
                    isAi
                      ? 'border border-accent-blue/35 bg-accent-blue/10 text-accent-blue'
                      : 'border border-line bg-surface-2 text-ink-muted'
                  }`}
                >
                  {isAi ? 'AI' : 'You'}
                </span>
                <div className="min-w-0">
                  <p className="flex items-center gap-2 text-[9px] font-semibold uppercase tracking-wider">
                    <span className={isAi ? 'text-accent-blue' : 'text-ink-muted'}>
                      {isAi ? 'AI interviewer' : 'Candidate'}
                    </span>
                    <span className="font-mono font-normal tracking-normal text-ink-faint">{turn.at}</span>
                  </p>
                  <p className="mt-1 text-xs leading-relaxed text-ink">{turn.text}</p>
                </div>
              </li>
            );
          })}
        </ol>

        <div className="flex items-center gap-2.5 border-t border-line bg-surface-2 px-3 py-2">
          <Play className="h-3 w-3 shrink-0 text-accent-blue" />
          <Waveform className="text-ink-faint" />
          <span className="ml-auto font-mono text-[9px] text-ink-faint">Audio replay</span>
        </div>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-lg border border-line bg-surface-2 px-3 py-2">
        <span className="inline-flex items-center gap-1.5 text-[11px] font-medium text-ink">
          <span className="h-1.5 w-1.5 rounded-full bg-accent-emerald" aria-hidden="true" />
          Follow-up from the last answer
        </span>
        <span className="text-[11px] text-ink-muted">Platform-level language · camera and microphone checks before the call</span>
      </div>
    </Panel>
  );
}

type Language = 'python' | 'javascript';

const CODE: Record<Language, { file: string; tests: string[] }> = {
  python: {
    file: 'solution.py',
    tests: ['basic pair', 'duplicate values', 'no pair'],
  },
  javascript: {
    file: 'solution.js',
    tests: ['basic pair', 'duplicate values', 'no pair'],
  },
};

const PYTHON_LINES: React.ReactNode[] = [
  <>
    <span className="text-inverse-violet">def</span>{' '}
    <span className="text-inverse-cyan">two_sum</span>(nums, target):
  </>,
  <>    seen = {'{}'}</>,
  <>
    {'    '}
    <span className="text-inverse-violet">for</span> i, n{' '}
    <span className="text-inverse-violet">in</span>{' '}
    <span className="text-inverse-cyan">enumerate</span>(nums):
  </>,
  <>        need = target - n</>,
  <>
    {'        '}
    <span className="text-inverse-violet">if</span> need{' '}
    <span className="text-inverse-violet">in</span> seen:
  </>,
  <>
    {'            '}
    <span className="text-inverse-violet">return</span> [seen[need], i]
  </>,
  <>        seen[n] = i</>,
  <>
    {'    '}
    <span className="text-inverse-violet">return</span> []
  </>,
];

const JAVASCRIPT_LINES: React.ReactNode[] = [
  <>
    <span className="text-inverse-violet">function</span>{' '}
    <span className="text-inverse-cyan">twoSum</span>(nums, target) {'{'}
  </>,
  <>  <span className="text-inverse-violet">const</span> seen = <span className="text-inverse-violet">new</span> <span className="text-inverse-cyan">Map</span>();</>,
  <>  <span className="text-inverse-violet">for</span> (<span className="text-inverse-violet">let</span> i = <span className="text-inverse-amber">0</span>; i &lt; nums.length; i++) {'{'}</>,
  <>    <span className="text-inverse-violet">const</span> need = target - nums[i];</>,
  <>    <span className="text-inverse-violet">if</span> (seen.<span className="text-inverse-cyan">has</span>(need)) {'{'}</>,
  <>      <span className="text-inverse-violet">return</span> [seen.<span className="text-inverse-cyan">get</span>(need), i];</>,
  <>    {'}'}</>,
  <>    seen.<span className="text-inverse-cyan">set</span>(nums[i], i);</>,
  <>  {'}'}</>,
  <>  <span className="text-inverse-violet">return</span> [];</>,
  <> {'}'}</>,
];

export function CodeTabVisual() {
  const [language, setLanguage] = useState<Language>('python');
  const lines = language === 'python' ? PYTHON_LINES : JAVASCRIPT_LINES;
  const snippet = CODE[language];

  return (
    <Panel
      label="Coding workspace"
      meta="Sample problem"
      footer={
        <>
          <Check className="h-3.5 w-3.5 text-accent-emerald" aria-hidden="true" />
          <span>Unit tests run inside the sandbox.</span>
          <span aria-hidden="true" className="text-ink-faint">·</span>
          <span>More runtimes are marked coming soon in the editor.</span>
        </>
      }
    >
      <div className="overflow-hidden rounded-lg border border-inverse-line bg-inverse-canvas">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-inverse-line bg-inverse-surface px-3 py-2">
          <div className="flex items-center gap-2">
            <Terminal className="h-3.5 w-3.5 text-inverse-cyan" aria-hidden="true" />
            <span className="font-mono text-[10px] font-semibold text-inverse-ink">{snippet.file}</span>
          </div>
          <div className="flex items-center gap-1 font-mono text-[9px]" role="group" aria-label="Sample code language">
            {(['python', 'javascript'] as Language[]).map((option) => (
              <button
                key={option}
                type="button"
                onClick={() => setLanguage(option)}
                aria-pressed={language === option}
                className={`cursor-pointer rounded px-2 py-1 transition-colors ${
                  language === option
                    ? 'border border-cyan-500/40 bg-cyan-500/15 text-inverse-cyan'
                    : 'text-inverse-ink-muted hover:text-white'
                }`}
              >
                {option === 'python' ? 'Python 3' : 'JavaScript'}
              </button>
            ))}
          </div>
        </div>

        <div className="overflow-x-auto p-3">
          <div className="min-w-max space-y-1 font-mono text-[10px] leading-relaxed text-inverse-ink-muted">
            {lines.map((line, index) => (
              <div key={`${language}-${index}`} className="flex gap-3">
                <span className="w-4 select-none text-inverse-ink-faint">{index + 1}</span>
                <span className="whitespace-pre">{line}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="border-t border-inverse-line bg-inverse-surface px-3 py-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="font-mono text-[9px] uppercase tracking-wider text-inverse-ink-faint">Sample test run</span>
            <span className="font-mono text-[9px] text-inverse-emerald">3 of 3 passed</span>
          </div>
          <div className="mt-1.5 grid gap-1 sm:grid-cols-3">
            {snippet.tests.map((test) => (
              <span key={test} className="flex items-center gap-1.5 font-mono text-[9px] text-inverse-ink-muted">
                <Check className="h-3 w-3 text-inverse-emerald" aria-hidden="true" />
                {test}
              </span>
            ))}
          </div>
        </div>
      </div>
    </Panel>
  );
}

export function WhiteboardTabVisual() {
  return (
    <Panel
      label="Architecture whiteboard"
      meta="Illustrative sketch"
      footer={
        <>
          <Pencil className="h-3.5 w-3.5 text-accent-blue" aria-hidden="true" />
          <span>Drag nodes, connect them, and save a snapshot with the session.</span>
          <span aria-hidden="true" className="text-ink-faint">·</span>
          <Layers className="h-3.5 w-3.5 text-accent-cyan" aria-hidden="true" />
          <span>Shown in the recruiter recording</span>
        </>
      }
    >
      <div
        className="relative h-64 overflow-hidden rounded-lg border border-line bg-surface-2 sm:h-72"
        style={{
          backgroundImage: 'radial-gradient(circle, rgba(100, 116, 139, 0.22) 1px, transparent 1px)',
          backgroundSize: '16px 16px',
        }}
      >
        <span className="absolute left-3 top-3 inline-flex items-center gap-1.5 rounded-md border border-line bg-surface/90 px-2 py-1 text-[10px] font-semibold text-ink">
          <span className="h-1.5 w-1.5 rounded-full bg-accent-cyan" aria-hidden="true" />
          Candidate sketch
        </span>

        <svg
          aria-hidden="true"
          className="absolute inset-0 h-full w-full text-ink-faint"
          viewBox="0 0 100 100"
          preserveAspectRatio="none"
        >
          <line x1="12" y1="46" x2="45" y2="46" stroke="currentColor" strokeWidth="1.2" strokeDasharray="3 2" vectorEffect="non-scaling-stroke" />
          <line x1="45" y1="46" x2="80" y2="26" stroke="currentColor" strokeWidth="1.2" strokeDasharray="3 2" vectorEffect="non-scaling-stroke" />
          <line x1="45" y1="46" x2="80" y2="68" stroke="currentColor" strokeWidth="1.2" strokeDasharray="3 2" vectorEffect="non-scaling-stroke" />
        </svg>

        {[
          { label: 'Client', detail: 'Browser', left: '12%', top: '46%' },
          { label: 'Core API', detail: 'Service', left: '45%', top: '46%', accent: true },
          { label: 'Redis', detail: 'Cache', left: '80%', top: '26%' },
          { label: 'MongoDB', detail: 'Database', left: '80%', top: '68%' },
        ].map((node) => (
          <div
            key={node.label}
            className={`absolute w-[22%] -translate-x-1/2 -translate-y-1/2 rounded-md border bg-surface px-1.5 py-2 text-center shadow-sm ${
              node.accent ? 'border-accent-blue/50' : 'border-line'
            }`}
            style={{ left: node.left, top: node.top }}
          >
            <p className={`text-[9px] font-bold sm:text-[10px] ${node.accent ? 'text-accent-blue' : 'text-ink'}`}>
              {node.label}
            </p>
            <p className="mt-0.5 text-[8px] text-ink-faint sm:text-[9px]">{node.detail}</p>
          </div>
        ))}

        <span className="absolute bottom-3 right-3 inline-flex items-center gap-1.5 rounded-md border border-line bg-surface/90 px-2 py-1 font-mono text-[9px] text-ink-muted">
          <Check className="h-3 w-3 text-accent-emerald" aria-hidden="true" />
          Snapshot saved
        </span>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-lg border border-line bg-surface-2 px-3 py-2 text-[11px] text-ink-muted">
        <span className="inline-flex items-center gap-1.5 font-medium text-ink">
          <Layers className="h-3.5 w-3.5 text-accent-blue" aria-hidden="true" />
          Client · gateway · service · cache · database nodes
        </span>
        <span aria-hidden="true" className="text-ink-faint">·</span>
        <span>Connect the flow, then ask for a critique</span>
      </div>
    </Panel>
  );
}

export function ReportTabVisual() {
  const scores = [
    { label: 'Technical depth', value: '4.2', width: '84%' },
    { label: 'System architecture', value: '3.9', width: '78%' },
    { label: 'Problem solving', value: '4.5', width: '90%' },
    { label: 'Communication', value: '4.0', width: '80%' },
  ];

  const weights = [
    { label: 'Technical depth', value: 40 },
    { label: 'System architecture', value: 30 },
    { label: 'Problem solving', value: 15 },
    { label: 'Communication', value: 15 },
  ];

  return (
    <Panel
      label="Sample scorecard"
      meta="Illustrative report"
      footer={
        <>
          <FileText className="h-3.5 w-3.5 text-accent-blue" aria-hidden="true" />
          <span>PDF export</span>
          <span aria-hidden="true" className="text-ink-faint">·</span>
          <Webhook className="h-3.5 w-3.5 text-accent-blue" aria-hidden="true" />
          <span>ATS sync</span>
          <span aria-hidden="true" className="text-ink-faint">·</span>
          <ShieldCheck className="h-3.5 w-3.5 text-accent-emerald" aria-hidden="true" />
          <span>Role-scoped access</span>
        </>
      }
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3">
        <div>
          <p className="text-sm font-bold text-ink">Backend Engineer</p>
          <p className="text-[11px] text-ink-muted">Senior level · completed session</p>
        </div>
        <span className="rounded-md border border-line bg-surface-2 px-2 py-1 font-mono text-[10px] text-ink-faint">
          out of 5
        </span>
      </div>

      <div className="mt-3 grid gap-4 sm:grid-cols-2">
        <div className="space-y-2.5">
          {scores.map((score) => (
            <div key={score.label}>
              <div className="flex items-center justify-between gap-2 text-[11px]">
                <span className="font-medium text-ink">{score.label}</span>
                <span className="font-mono font-semibold text-accent-blue">{score.value}</span>
              </div>
              <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-surface-3">
                <div className="h-full rounded-full bg-accent-blue" style={{ width: score.width }} />
              </div>
            </div>
          ))}

          <div className="border-l-2 border-accent-blue/50 bg-surface-2 px-3 py-2">
            <p className="text-[9px] font-semibold uppercase tracking-wider text-ink-faint">Evidence from the transcript</p>
            <p className="mt-1 text-[11px] leading-relaxed text-ink-muted">
              &ldquo;Reads check Redis first, then fall back to Postgres.&rdquo;
            </p>
          </div>
        </div>

        <div className="rounded-lg border border-line bg-surface-2 p-3">
          <p className="text-[10px] font-semibold uppercase tracking-wider text-ink-faint">Rubric weights</p>
          <div className="mt-2 space-y-1.5">
            {weights.map((weight) => (
              <div key={weight.label} className="flex items-center justify-between gap-2 text-[11px]">
                <span className="text-ink-muted">{weight.label}</span>
                <span className="font-mono text-ink">{weight.value}%</span>
              </div>
            ))}
          </div>

          <div className="mt-3 grid grid-cols-2 gap-2">
            <div className="rounded-md border border-line bg-surface px-2 py-1.5">
              <p className="text-[9px] font-semibold uppercase tracking-wider text-ink-faint">Pass threshold</p>
              <p className="mt-0.5 font-mono text-xs font-bold text-ink">75%</p>
            </div>
            <div className="rounded-md border border-line bg-surface px-2 py-1.5">
              <p className="text-[9px] font-semibold uppercase tracking-wider text-ink-faint">Level anchors</p>
              <p className="mt-0.5 text-[10px] font-medium text-ink-muted">Junior · Mid · Senior · Lead</p>
            </div>
          </div>

          <p className="mt-2 text-[10px] leading-relaxed text-ink-faint">
            Weights and thresholds are configurable; values shown are the defaults.
          </p>
        </div>
      </div>
    </Panel>
  );
}
