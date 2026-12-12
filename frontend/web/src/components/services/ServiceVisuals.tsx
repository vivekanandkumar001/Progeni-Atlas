'use client';

import React from 'react';
import { Activity, Check, CheckCircle2, Clock, FileText, Mic, Play, ShieldCheck, Terminal, Webhook } from 'lucide-react';

type PanelProps = {
  label: string;
  meta?: string;
  footer?: React.ReactNode;
  children: React.ReactNode;
};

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

/** A single illustrative window used beside the hero copy. No photography. */
export function HeroPreview() {
  return (
    <figure className="relative">
      <div
        aria-hidden="true"
        className="overflow-hidden rounded-xl border border-inverse-line bg-inverse-canvas text-white shadow-xl"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-inverse-line bg-inverse-surface px-4 py-2.5">
          <div className="flex items-center gap-2.5">
            <div className="flex items-center gap-1.5">
              <span className="inline-block h-2.5 w-2.5 rounded-full bg-rose-500/70" />
              <span className="inline-block h-2.5 w-2.5 rounded-full bg-amber-500/70" />
              <span className="inline-block h-2.5 w-2.5 rounded-full bg-emerald-500/70" />
            </div>
            <span className="rounded-md border border-inverse-line px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-inverse-ink-muted">
              Video interview · preview
            </span>
          </div>
          <span className="font-mono text-[10px] text-inverse-ink-faint">Backend Engineer · sample</span>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-inverse-line bg-inverse-surface px-4 py-2">
          <span className="inline-flex items-center gap-2 text-[10px] font-semibold text-inverse-ink">
            <span className="flex h-5 w-5 items-center justify-center rounded-full bg-inverse-cyan/15 font-mono text-[8px] font-bold text-inverse-cyan">
              AI
            </span>
            AI interviewer · speaking
            <Waveform className="text-inverse-cyan" />
          </span>
          <span className="inline-flex items-center gap-1.5 text-[10px] text-inverse-ink-muted">
            <Mic className="h-3 w-3 text-inverse-emerald" aria-hidden="true" />
            Candidate · answering
          </span>
        </div>

        <div className="space-y-3 p-4">
          <div className="flex items-start gap-2.5 rounded-lg border border-inverse-line bg-inverse-surface px-3 py-2.5">
            <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-inverse-cyan/15 font-mono text-[9px] font-bold text-inverse-cyan">
              AI
            </span>
            <div className="min-w-0">
              <p className="text-[9px] font-semibold uppercase tracking-wider text-inverse-cyan">Live caption</p>
              <p className="mt-1 text-[11px] leading-relaxed text-white/90">
                You mentioned Redis. Where would you put the cache boundary?
              </p>
            </div>
            <span className="ml-auto font-mono text-[9px] text-inverse-ink-faint">12:04</span>
          </div>

          <div className="flex items-start gap-2.5 rounded-lg border border-inverse-line bg-inverse-surface/60 px-3 py-2.5">
            <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-inverse-line bg-inverse-canvas font-mono text-[9px] font-bold text-inverse-ink-muted">
              You
            </span>
            <div className="min-w-0">
              <p className="text-[9px] font-semibold uppercase tracking-wider text-inverse-ink-muted">Candidate</p>
              <p className="mt-1 text-[11px] leading-relaxed text-white/85">
                At the service layer, before the database call. I would add a short lock for the hot key.
              </p>
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2.5 border-y border-inverse-line bg-inverse-surface px-4 py-2.5">
          <Play className="h-3 w-3 shrink-0 text-inverse-cyan" aria-hidden="true" />
          <Waveform className="text-white/55" />
          <span className="ml-auto font-mono text-[9px] text-inverse-ink-faint">Audio replay · transcript saved</span>
        </div>

        <div className="flex items-center justify-between gap-2 bg-inverse-canvas px-3.5 py-2">
          <span className="flex items-center gap-1.5 font-mono text-[10px] text-inverse-ink-faint">
            <Terminal className="h-3 w-3 text-inverse-cyan" aria-hidden="true" />
            solution.py
          </span>
          <span className="rounded border border-inverse-line px-1.5 py-0.5 font-mono text-[9px] text-inverse-ink-faint">
            Python 3 · live coding
          </span>
        </div>

        <div className="grid grid-cols-3 divide-x divide-inverse-line border-t border-inverse-line bg-inverse-surface text-center">
          {['Transcript saved', 'Counters disclosed', 'Report builder'].map((item) => (
            <span key={item} className="px-2 py-2.5 text-[10px] font-medium text-inverse-ink-muted">
              {item}
            </span>
          ))}
        </div>
      </div>

      <figcaption className="mt-2.5 text-center text-[11px] text-ink-faint">
        Illustrative interface preview. Live sessions are created after sign-up.
      </figcaption>
    </figure>
  );
}

export function InterviewVisual() {
  return (
    <Panel
      label="Live video interview"
      meta="Illustrative session"
      footer={
        <>
          <Mic className="h-3.5 w-3.5 text-accent-blue" aria-hidden="true" />
          <span>Two-way voice with live captions. Transcript and audio replay stay with the session.</span>
        </>
      }
    >
      <div className="grid gap-3 sm:grid-cols-5">
        <div className="overflow-hidden rounded-lg border border-line sm:col-span-3">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-surface-2 px-3 py-2">
            <span className="inline-flex items-center gap-1.5 text-[10px] font-semibold text-ink">
              <span className="h-1.5 w-1.5 rounded-full bg-accent-emerald" aria-hidden="true" />
              AI interviewer · speaking
            </span>
            <span className="font-mono text-[10px] text-ink-faint">Question 3 of 7</span>
          </div>

          <div className="space-y-3 bg-surface p-3">
            <div className="rounded-lg border border-line bg-surface-2 px-3 py-2.5">
              <p className="text-[9px] font-semibold uppercase tracking-wider text-accent-blue">Live caption</p>
              <p className="mt-1 text-xs leading-relaxed text-ink">
                You mentioned Redis. Where would you put the cache boundary, and what happens if it fails?
              </p>
              <span className="mt-2 inline-flex items-center gap-2 text-[10px] text-ink-faint">
                <Waveform className="text-accent-blue" /> 18:42 elapsed
              </span>
            </div>

            <div className="rounded-lg border border-line bg-surface px-3 py-2.5">
              <p className="text-[9px] font-semibold uppercase tracking-wider text-ink-faint">
                Candidate · answering
              </p>
              <p className="mt-1 text-xs leading-relaxed text-ink-muted">
                At the service layer, with a short lock so only one worker rebuilds an expired key.
              </p>
            </div>

            <div className="flex items-center gap-2.5 rounded-lg border border-line bg-surface-2 px-3 py-2">
              <Play className="h-3 w-3 shrink-0 text-accent-blue" aria-hidden="true" />
              <Waveform className="text-ink-faint" />
              <span className="ml-auto font-mono text-[9px] text-ink-faint">Audio replay</span>
            </div>
          </div>
        </div>

        <div className="grid gap-3 sm:col-span-2">
          <div className="rounded-lg border border-line bg-surface-2 p-3">
            <p className="text-[10px] font-semibold uppercase tracking-wider text-ink-faint">Interview brief</p>
            <div className="mt-1.5 flex flex-wrap gap-1">
              {['Résumé', 'Job description', 'Senior level'].map((chip) => (
                <span
                  key={chip}
                  className="rounded border border-line bg-surface px-1.5 py-0.5 text-[10px] font-medium text-ink-muted"
                >
                  {chip}
                </span>
              ))}
            </div>
          </div>

          <div className="rounded-lg border border-line bg-surface-2 p-3">
            <p className="text-[10px] font-semibold uppercase tracking-wider text-ink-faint">Captured with the session</p>
            <ul className="mt-2 space-y-1.5 text-[11px] text-ink-muted">
              {['Transcript turns', 'Audio replay', 'Integrity counters'].map((item) => (
                <li key={item} className="flex items-center gap-1.5">
                  <Check className="h-3 w-3 text-accent-emerald" aria-hidden="true" />
                  {item}
                </li>
              ))}
            </ul>
          </div>
        </div>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-lg border border-line bg-surface-2 px-3 py-2">
        <span className="inline-flex items-center gap-1.5 text-[11px] font-medium text-ink">
          <span className="h-1.5 w-1.5 rounded-full bg-accent-emerald" aria-hidden="true" />
          Follow-up from the last answer
        </span>
        <span className="text-[11px] text-ink-muted">
          &ldquo;What changes when the same key expires for every worker at once?&rdquo;
        </span>
      </div>
    </Panel>
  );
}

export function CodingVisual() {
  return (
    <Panel
      label="Coding workspace"
      meta="Illustrative problem"
      footer={
        <>
          <CheckCircle2 className="h-3.5 w-3.5 text-accent-emerald" aria-hidden="true" />
          <span>Unit tests run inside the sandbox before the scorecard is written.</span>
        </>
      }
    >
      <div className="overflow-hidden rounded-lg border border-inverse-line bg-inverse-canvas">
        <div className="flex items-center justify-between gap-2 border-b border-inverse-line bg-inverse-surface px-3 py-2">
          <div className="flex items-center gap-2">
            <Terminal className="h-3.5 w-3.5 text-inverse-cyan" aria-hidden="true" />
            <span className="font-mono text-[10px] font-semibold text-inverse-ink">solution.py</span>
          </div>
          <div className="flex items-center gap-1 font-mono text-[9px]">
            <span className="rounded border border-cyan-500/40 bg-cyan-500/15 px-1.5 py-0.5 text-inverse-cyan">
              Python 3
            </span>
            <span className="rounded px-1.5 py-0.5 text-inverse-ink-faint">JavaScript</span>
          </div>
        </div>

        <div className="space-y-1 p-3 font-mono text-[10px] leading-relaxed text-inverse-ink-muted">
          {[
            <>
              <span className="text-inverse-violet">def</span>{' '}
              <span className="text-inverse-cyan">max_window</span>(nums, k):
            </>,
            <span key="2" className="block pl-4">
              dq, out = deque(), []
            </span>,
            <span key="3" className="block pl-4">
              <span className="text-inverse-violet">for</span> i, n <span className="text-inverse-violet">in</span>{' '}
              <span className="text-inverse-cyan">enumerate</span>(nums):
            </span>,
            <span key="4" className="block pl-8">
              <span className="text-inverse-violet">while</span> dq <span className="text-inverse-violet">and</span>{' '}
              nums[dq[-<span className="text-inverse-amber">1</span>]] &lt;= n:
            </span>,
            <span key="5" className="block pl-12">
              dq.<span className="text-inverse-cyan">pop</span>()
            </span>,
            <span key="6" className="block pl-8">
              dq.<span className="text-inverse-cyan">append</span>(i)
            </span>,
            <span key="7" className="block pl-4">
              <span className="text-inverse-violet">return</span> out
            </span>,
          ].map((line, index) => (
            <div key={index} className="flex gap-3">
              <span className="w-3 select-none text-inverse-ink-faint">{index + 1}</span>
              <span className="min-w-0 flex-1 overflow-x-auto">{line}</span>
            </div>
          ))}
        </div>

        <div className="border-t border-inverse-line bg-inverse-surface px-3 py-2.5">
          <div className="flex items-center justify-between gap-2">
            <span className="font-mono text-[9px] uppercase tracking-wider text-inverse-ink-faint">Sample tests</span>
            <span className="font-mono text-[9px] text-inverse-emerald">3 passed</span>
          </div>
          <div className="mt-1.5 grid gap-1 sm:grid-cols-3">
            {['empty input', 'single window', 'duplicate values'].map((test) => (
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

export function AptitudeVisual() {
  const options = ['6 days', '8 days', '10 days', '15 days'];

  return (
    <Panel
      label="Aptitude assessment"
      meta="Illustrative test"
      footer={
        <>
          <Clock className="h-3.5 w-3.5 text-accent-blue" aria-hidden="true" />
          <span>One overall timer, server-authoritative.</span>
          <span aria-hidden="true" className="text-ink-faint">·</span>
          <ShieldCheck className="h-3.5 w-3.5 text-accent-emerald" aria-hidden="true" />
          <span>Fullscreen with disclosed counters</span>
        </>
      }
    >
      <div className="overflow-hidden rounded-lg border border-line">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-surface-2 px-3 py-2">
          <div>
            <p className="text-[11px] font-semibold text-ink">Quantitative Speed &amp; Accuracy</p>
            <p className="text-[10px] text-ink-faint">Sample track · 20 minutes</p>
          </div>
          <span className="inline-flex items-center gap-1.5 rounded-md border border-line bg-surface px-2 py-1 font-mono text-[10px] text-ink">
            <Clock className="h-3 w-3 text-accent-blue" aria-hidden="true" />
            14:52 left
          </span>
        </div>

        <div className="p-3">
          <div className="flex items-center justify-between gap-2 text-[10px] text-ink-faint">
            <span>Question 9 of 20</span>
            <span>1 mark</span>
          </div>
          <div className="mt-2 h-1 overflow-hidden rounded-full bg-surface-3">
            <div className="h-full rounded-full bg-accent-blue" style={{ width: '45%' }} />
          </div>

          <p className="mt-3 text-xs font-medium leading-relaxed text-ink">
            A team completes three-fifths of a project in 12 days. At the same rate, how long will the remaining work
            take?
          </p>

          <div className="mt-2.5 grid gap-1.5 sm:grid-cols-2" role="group" aria-label="Sample answer options">
            {options.map((option, index) => (
              <span
                key={option}
                className={`flex items-center gap-2 rounded-md border px-2.5 py-1.5 text-[11px] ${
                  index === 1
                    ? 'border-accent-blue/50 bg-accent-blue/10 font-semibold text-accent-blue'
                    : 'border-line bg-surface text-ink-muted'
                }`}
              >
                <span
                  className={`flex h-4 w-4 items-center justify-center rounded-full border font-mono text-[8px] ${
                    index === 1 ? 'border-accent-blue bg-accent-blue/10 text-accent-blue' : 'border-line-strong text-ink-faint'
                  }`}
                >
                  {String.fromCharCode(65 + index)}
                </span>
                {option}
              </span>
            ))}
          </div>
        </div>
      </div>

      <div className="mt-3 grid gap-2 sm:grid-cols-3">
        {['Quantitative', 'Logical', 'Verbal'].map((track) => (
          <span
            key={track}
            className="rounded-lg border border-line bg-surface-2 px-2.5 py-1.5 text-center text-[10px] font-medium text-ink-muted"
          >
            {track}
          </span>
        ))}
      </div>
    </Panel>
  );
}

export function PracticeVisual() {
  return (
    <Panel
      label="Practice drill"
      meta="Illustrative drill"
      footer={
        <>
          <Mic className="h-3.5 w-3.5 text-accent-blue" aria-hidden="true" />
          <span>Answer by voice or text in the browser.</span>
          <span aria-hidden="true" className="text-ink-faint">·</span>
          <span>Micro-feedback after each answer</span>
        </>
      }
    >
      <div className="rounded-lg border border-line">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-surface-2 px-3 py-2">
          <span className="text-[10px] font-semibold text-ink">System design · Intermediate</span>
          <span className="font-mono text-[10px] text-ink-faint">10 min</span>
        </div>

        <div className="p-3">
          <p className="text-xs font-semibold leading-relaxed text-ink">
            Design a rate limiter for a public API. Walk through the storage, the window and the failure modes.
          </p>

          <div className="mt-2 flex flex-wrap gap-1">
            {['Requirements', 'Trade-offs', 'Failure modes'].map((skill) => (
              <span
                key={skill}
                className="rounded border border-line bg-surface-2 px-1.5 py-0.5 text-[10px] text-ink-muted"
              >
                {skill}
              </span>
            ))}
          </div>

          <div className="mt-3 flex items-center gap-2.5 rounded-lg border border-line bg-surface-2 px-3 py-2.5">
            <span className="flex h-7 w-7 items-center justify-center rounded-full bg-accent-blue text-white">
              <Mic className="h-3.5 w-3.5" aria-hidden="true" />
            </span>
            <Waveform className="text-ink-faint" />
            <span className="ml-auto font-mono text-[10px] text-ink-faint">Record answer</span>
          </div>
        </div>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1.5 rounded-lg border border-line bg-surface-2 px-3 py-2 text-[11px] text-ink-muted">
        <span className="inline-flex items-center gap-1.5 font-medium text-ink">
          <Play className="h-3 w-3 text-accent-blue" aria-hidden="true" />
          Starter question shown before you begin
        </span>
        <span aria-hidden="true" className="text-ink-faint">·</span>
        <span>Difficulty and duration set per drill</span>
      </div>
    </Panel>
  );
}

export function IntegrityVisual() {
  const counters = [
    { label: 'Tab switches', detail: 'Counted per session', icon: Activity },
    { label: 'Paste attempts', detail: 'Counted, not blocked', icon: Terminal },
    { label: 'Fullscreen exits', detail: 'Recorded with timestamps', icon: ShieldCheck },
  ];

  return (
    <Panel
      label="Integrity counters"
      meta="Visible to candidate and reviewer"
      footer={
        <>
          <ShieldCheck className="h-3.5 w-3.5 text-accent-emerald" aria-hidden="true" />
          <span>No camera analysis, gaze tracking or biometric storage.</span>
        </>
      }
    >
      <div className="divide-y divide-line rounded-lg border border-line">
        {counters.map(({ label, detail, icon: IconComponent }) => (
          <div key={label} className="flex items-center gap-3 px-3 py-3">
            <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-line bg-surface-2 text-accent-blue">
              <IconComponent className="h-4 w-4" aria-hidden="true" />
            </span>
            <div className="min-w-0">
              <p className="text-xs font-semibold text-ink">{label}</p>
              <p className="text-[11px] text-ink-muted">{detail}</p>
            </div>
            <span className="ml-auto font-mono text-[10px] text-ink-faint">per session</span>
          </div>
        ))}
      </div>

      <div className="mt-3 rounded-lg border border-line bg-surface-2 p-3">
        <p className="text-[10px] font-semibold uppercase tracking-wider text-ink-faint">Candidate notice</p>
        <p className="mt-1 text-[11px] leading-relaxed text-ink-muted">
          This session records tab switches, paste attempts and fullscreen exits. Nothing is hidden from you.
        </p>
      </div>
    </Panel>
  );
}

export function DossierVisual() {
  const scores = [
    { label: 'Technical depth', value: '4.2', width: '84%' },
    { label: 'System design', value: '3.9', width: '78%' },
    { label: 'Problem solving', value: '4.5', width: '90%' },
    { label: 'Communication', value: '4.0', width: '80%' },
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

      <div className="mt-3 space-y-2.5">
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
      </div>

      <div className="mt-3 border-l-2 border-accent-blue/50 bg-surface-2 px-3 py-2">
        <p className="text-[10px] font-semibold uppercase tracking-wider text-ink-faint">Evidence from the transcript</p>
        <p className="mt-1 text-[11px] leading-relaxed text-ink-muted">
          &ldquo;Reads check Redis first, then fall back to Postgres.&rdquo;
        </p>
      </div>
    </Panel>
  );
}

export function RubricVisual() {
  const weights = [
    { label: 'Technical depth', value: 40 },
    { label: 'System architecture', value: 30 },
    { label: 'Problem solving', value: 15 },
    { label: 'Communication', value: 15 },
  ];

  return (
    <Panel
      label="Rubric configuration"
      meta="Example: senior backend"
      footer={
        <>
          <span>Weights must total 100</span>
          <span aria-hidden="true" className="text-ink-faint">·</span>
          <span>Saved per job profile</span>
        </>
      }
    >
      <div className="space-y-2.5">
        {weights.map((weight) => (
          <div key={weight.label}>
            <div className="flex items-center justify-between gap-2 text-[11px]">
              <span className="font-medium text-ink">{weight.label}</span>
              <span className="font-mono text-ink-muted">{weight.value}%</span>
            </div>
            <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-surface-3">
              <div className="h-full rounded-full bg-accent-blue" style={{ width: `${weight.value}%` }} />
            </div>
          </div>
        ))}
      </div>

      <div className="mt-3 grid gap-2 sm:grid-cols-2">
        <div className="rounded-lg border border-line bg-surface-2 px-3 py-2">
          <p className="text-[10px] font-semibold uppercase tracking-wider text-ink-faint">Pass threshold</p>
          <p className="mt-0.5 font-mono text-sm font-bold text-ink">75%</p>
        </div>
        <div className="rounded-lg border border-line bg-surface-2 px-3 py-2">
          <p className="text-[10px] font-semibold uppercase tracking-wider text-ink-faint">Level anchors</p>
          <p className="mt-0.5 text-[11px] font-medium text-ink-muted">Junior · Mid · Senior · Lead</p>
        </div>
      </div>
    </Panel>
  );
}
