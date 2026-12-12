'use client';

import React from 'react';
import Link from 'next/link';
import { Navbar } from '@/components/Navbar';
import { Footer } from '@/components/Footer';
import { ArrowRight, ArrowUpRight, Brain, Check, ClipboardList, FileText, Layers, ShieldCheck, Terminal, Video, Webhook } from 'lucide-react';
import {
  CodeTabVisual,
  InterviewTabVisual,
  ReportTabVisual,
  WhiteboardTabVisual,
} from '@/components/portfolio/PortfolioVisuals';

const SPECS = [
  { icon: Video, label: 'Video interview', detail: 'Spoken follow-ups and audio replay' },
  { icon: Terminal, label: 'Python 3 · JavaScript', detail: 'Sandboxed unit tests' },
  { icon: FileText, label: 'PDF dossier', detail: 'Evidence-linked scorecard' },
  { icon: Layers, label: 'ATS and webhooks', detail: 'Greenhouse, Workday, Lever, Ashby' },
];

const SECTION_LINKS = [
  { href: '#platform', label: 'Platform overview', short: 'Platform' },
  { href: '#showcase', label: 'Session artifacts', short: 'Artifacts' },
  { href: '#scoring', label: 'How scoring works', short: 'Scoring' },
  { href: '#tracks', label: 'Engineering tracks', short: 'Tracks' },
];

const SUITE = [
  {
    icon: Video,
    title: 'Video interviews',
    detail: 'Spoken follow-ups built from the résumé, job description and target level.',
  },
  {
    icon: Terminal,
    title: 'Live coding',
    detail: 'Python 3 and JavaScript in the browser, with sandboxed unit tests.',
  },
  {
    icon: Layers,
    title: 'System design',
    detail: 'An architecture whiteboard that saves snapshots with the session.',
  },
  {
    icon: Brain,
    title: 'Aptitude & reasoning',
    detail: 'Timed assessment tracks with their own scorecards.',
  },
  {
    icon: ClipboardList,
    title: 'Practice drills',
    detail: 'Rehearsal across system design, DSA, databases and behavioral rounds.',
  },
  {
    icon: ShieldCheck,
    title: 'Integrity checks',
    detail: 'Tab, fullscreen and paste counters that are disclosed to the candidate.',
  },
  {
    icon: FileText,
    title: 'Scorecards & rubrics',
    detail: 'Evidence-linked dossiers with configurable weights and level anchors.',
  },
  {
    icon: Webhook,
    title: 'ATS & webhooks',
    detail: 'Send invites, status updates and finished reports into the tools you use.',
  },
];


const SESSION_RECORDS = [
  'Transcript and audio replay',
  'Keystroke code timeline',
  'Whiteboard snapshots',
  'Disclosed integrity counters',
];

const EVIDENCE_TRAIL = [
  {
    label: 'Transcript turn',
    text: '“Reads check Redis first, then fall back to Postgres.”',
  },
  {
    label: 'Evidence note',
    text: 'Explains the cache boundary and the fallback path.',
  },
  {
    label: 'Competency score',
    text: 'System architecture · 3.9 / 5',
  },
];

const TRACKS = [
  {
    category: 'System design',
    drill: 'Distributed rate limiting with Redis and a sliding window',
    level: 'Intermediate',
    minutes: 10,
  },
  {
    category: 'Data structures & algorithms',
    drill: 'LRU cache with a doubly linked list and hash map',
    level: 'Intermediate',
    minutes: 10,
  },
  {
    category: 'Distributed systems',
    drill: 'Kafka sticky partitioning and consumer rebalances',
    level: 'Advanced',
    minutes: 10,
  },
  {
    category: 'Database internals',
    drill: 'MongoDB compound indexing and aggregation pipelines',
    level: 'Intermediate',
    minutes: 10,
  },
  {
    category: 'Behavioral & leadership',
    drill: 'Architectural disagreement and stakeholder alignment',
    level: 'Beginner',
    minutes: 5,
  },
];

export default function PortfolioPage() {
  return (
    <>
      <Navbar />

      <main className="min-h-screen bg-canvas text-ink selection:bg-accent-blue/20">
        {/* =========================================================
            1. HERO
            ========================================================= */}
        <section className="relative overflow-hidden border-b border-line bg-surface py-10 sm:py-14">
          <div aria-hidden="true" className="pointer-events-none absolute inset-0 bg-grid-pattern opacity-30" />

          <div className="relative mx-auto max-w-3xl px-4 text-center sm:px-6 lg:px-8">
            <span className="text-sm font-semibold text-accent-blue">Platform tour</span>

            <h1 className="mx-auto mt-3 max-w-2xl text-balance text-[2rem] font-black leading-[1.08] tracking-tight text-ink sm:text-5xl">
              Inside a Progeni assessment
            </h1>

            <p className="mx-auto mt-4 max-w-2xl text-pretty text-sm leading-relaxed text-ink-muted sm:text-base">
              Run the interview, coding task and system design in one session, then review a scored dossier where every
              rating links back to what the candidate said, wrote or counted. Aptitude tests and practice drills sit on
              the same platform, each with its own scorecard.
            </p>

            <div className="mt-6 flex flex-col items-stretch justify-center gap-3 sm:flex-row sm:items-center">
              <Link
                href="/register"
                className="inline-flex items-center justify-center gap-2 rounded-lg bg-accent-blue px-6 py-3 text-sm font-bold text-on-brand transition-colors hover:bg-accent-blue-hover"
              >
                Start a free assessment
                <ArrowRight className="h-4 w-4" aria-hidden="true" />
              </Link>
              <Link
                href="#platform"
                className="inline-flex items-center justify-center rounded-lg border border-line-strong bg-surface px-6 py-3 text-sm font-semibold text-ink transition-colors hover:bg-surface-2"
              >
                See what the platform covers
              </Link>
            </div>

            <div className="mt-5 flex flex-wrap justify-center gap-x-5 gap-y-2 text-xs text-ink-muted">
              {['Video interviews', 'Live coding', 'Aptitude tests', 'PDF dossier'].map((item) => (
                <span key={item} className="inline-flex items-center gap-1.5 font-medium">
                  <Check className="h-3.5 w-3.5 text-accent-emerald" aria-hidden="true" />
                  {item}
                </span>
              ))}
            </div>
          </div>
        </section>

        {/* =========================================================
            2. FACT STRIP
            ========================================================= */}
        <section className="border-b border-line bg-canvas py-6">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <ul className="grid grid-cols-2 gap-4 lg:grid-cols-4 lg:gap-6">
              {SPECS.map(({ icon: IconComponent, label, detail }) => (
                <li key={label} className="flex items-start gap-3">
                  <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg border border-line bg-surface text-accent-blue">
                    <IconComponent className="h-4 w-4" aria-hidden="true" />
                  </span>
                  <div>
                    <p className="text-xs font-bold text-ink sm:text-sm">{label}</p>
                    <p className="text-[11px] text-ink-muted sm:text-xs">{detail}</p>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        </section>

        {/* =========================================================
            3. STICKY SECTION NAV
            ========================================================= */}
        <div className="sticky top-16 z-40 border-b border-line bg-surface/95 backdrop-blur-md sm:top-[72px]">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <nav
              aria-label="Showcase sections"
              className="grid grid-cols-4 gap-0.5 py-1.5 sm:flex sm:gap-1 sm:py-2"
            >
              {SECTION_LINKS.map((link, index) => (
                <a
                  key={link.href}
                  href={link.href}
                  className="flex min-h-10 flex-col items-center justify-center gap-0.5 rounded-md px-1 py-1.5 text-[11px] font-semibold text-ink-muted transition-colors hover:bg-surface-2 hover:text-ink sm:min-h-0 sm:flex-row sm:gap-2 sm:px-3 sm:py-2 sm:text-xs"
                >
                  <span className="font-mono text-[9px] text-ink-faint sm:text-[10px]">
                    {String(index + 1).padStart(2, '0')}
                  </span>
                  <span className="sm:hidden">{link.short}</span>
                  <span className="hidden sm:inline">{link.label}</span>
                </a>
              ))}
            </nav>
          </div>
        </div>

        {/* =========================================================
            4. PLATFORM COVERAGE (#platform)
            ========================================================= */}
        <section id="platform" className="scroll-mt-32 border-b border-line bg-surface py-10 sm:py-12">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <div className="flex flex-col justify-between gap-4 border-b border-line pb-6 md:flex-row md:items-end">
              <div>
                <span className="text-sm font-semibold text-accent-blue">Platform</span>
                <h2 className="mt-2 max-w-2xl text-3xl font-black tracking-tight text-ink sm:text-4xl">
                  More than an interview
                </h2>
              </div>
              <p className="max-w-md text-sm leading-6 text-ink-muted">
                Interviewing is one part of the platform. Coding, system design, aptitude, practice and reporting all
                run on the same candidate record.
              </p>
            </div>

            <div className="mt-8 grid gap-x-8 gap-y-6 sm:grid-cols-2 lg:grid-cols-4">
              {SUITE.map(({ icon: IconComponent, title, detail }) => (
                <div key={title} className="border-l-2 border-line pl-3.5">
                  <IconComponent className="h-4 w-4 text-accent-blue" aria-hidden="true" />
                  <h3 className="mt-2 text-sm font-bold text-ink">{title}</h3>
                  <p className="mt-1 text-xs leading-relaxed text-ink-muted">{detail}</p>
                </div>
              ))}
            </div>

            <p className="mt-7 border-t border-line pt-4 text-[11px] leading-relaxed text-ink-faint">
              Each module runs on its own, and one interview link can combine conversation, coding and system design inside a
              single session. The artifacts below show that session side.
            </p>
          </div>
        </section>

        {/* =========================================================
            5. ARTIFACT GALLERY (#showcase)
            ========================================================= */}
        <section id="showcase" className="scroll-mt-32 border-b border-line bg-canvas py-10 sm:py-12">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <div className="flex flex-col justify-between gap-4 border-b border-line pb-6 md:flex-row md:items-end">
              <div>
                <span className="text-sm font-semibold text-accent-blue">Session artifacts</span>
                <h2 className="mt-2 max-w-2xl text-3xl font-black tracking-tight text-ink sm:text-4xl">
                  Four artifacts from one session
                </h2>
              </div>
              <p className="max-w-md text-sm leading-6 text-ink-muted">
                The conversation, the code, the architecture sketch and the report all point back to the same session
                record.
              </p>
            </div>

            <div className="mt-8 grid gap-x-8 gap-y-10 lg:grid-cols-12 lg:gap-x-10">
              <article className="lg:col-span-7">
                <div className="mb-3 flex items-baseline justify-between gap-3">
                  <h3 className="text-lg font-bold tracking-tight text-ink">Video interview</h3>
                  <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-ink-faint">Artifact 01</span>
                </div>
                <p className="mb-3 max-w-prose text-xs leading-relaxed text-ink-muted">
                  The interviewer reads the résumé, job description and level before the call, then follows up on what
                  the candidate actually says. Camera and microphone are checked before the room opens.
                </p>
                <div aria-hidden="true">
                  <InterviewTabVisual />
                </div>
              </article>

              <article className="lg:col-span-5">
                <div className="mb-3 flex items-baseline justify-between gap-3">
                  <h3 className="text-lg font-bold tracking-tight text-ink">Coding workspace</h3>
                  <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-ink-faint">Artifact 02</span>
                </div>
                <p className="mb-3 text-xs leading-relaxed text-ink-muted">
                  Python 3 and JavaScript run in the browser sandbox. Unit tests check edge cases, and the editor records
                  a keystroke timeline for review.
                </p>
                <CodeTabVisual />
              </article>

              <article className="lg:col-span-5">
                <div className="mb-3 flex items-baseline justify-between gap-3">
                  <h3 className="text-lg font-bold tracking-tight text-ink">Architecture whiteboard</h3>
                  <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-ink-faint">Artifact 03</span>
                </div>
                <p className="mb-3 text-xs leading-relaxed text-ink-muted">
                  For system design rounds, the candidate connects services, caches and databases, then saves a
                  snapshot with the session.
                </p>
                <div aria-hidden="true">
                  <WhiteboardTabVisual />
                </div>
              </article>

              <article className="lg:col-span-7">
                <div className="mb-3 flex items-baseline justify-between gap-3">
                  <h3 className="text-lg font-bold tracking-tight text-ink">Sample dossier</h3>
                  <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-ink-faint">Artifact 04</span>
                </div>
                <p className="mb-3 max-w-prose text-xs leading-relaxed text-ink-muted">
                  The report arrives with four competency scores, rubric weights, level anchors and the evidence behind
                  each note. Export it as a PDF or sync it to your ATS.
                </p>
                <div aria-hidden="true">
                  <ReportTabVisual />
                </div>
              </article>
            </div>

            <ul className="mt-10 grid gap-3 border-t border-line pt-5 sm:grid-cols-2 lg:grid-cols-4">
              {SESSION_RECORDS.map((record) => (
                <li key={record} className="flex items-start gap-2 text-xs text-ink-muted">
                  <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent-emerald" aria-hidden="true" />
                  {record}
                </li>
              ))}
            </ul>
          </div>
        </section>

        {/* =========================================================
            6. SCORING (#scoring)
            ========================================================= */}
        <section id="scoring" className="scroll-mt-32 border-b border-line bg-surface py-10 sm:py-12">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <div className="grid gap-8 lg:grid-cols-12 lg:items-start lg:gap-12">
              <div className="lg:col-span-5">
                <span className="text-sm font-semibold text-accent-blue">Scoring</span>
                <h2 className="mt-2 text-3xl font-black tracking-tight text-ink sm:text-4xl">
                  Every score points back to evidence
                </h2>
                <p className="mt-3 max-w-prose text-sm leading-relaxed text-ink-muted">
                  The report scores technical depth, system architecture, problem solving and communication. Notes are
                  tied to transcript turns, code or the whiteboard, so a reviewer can check the reasoning instead of
                  trusting a single number.
                </p>

                <dl className="mt-5 space-y-3">
                  <div className="border-l-2 border-line-strong pl-3">
                    <dt className="text-xs font-bold text-ink">Four competencies</dt>
                    <dd className="mt-0.5 text-xs leading-relaxed text-ink-muted">
                      Technical depth, system architecture, problem solving and communication.
                    </dd>
                  </div>
                  <div className="border-l-2 border-line-strong pl-3">
                    <dt className="text-xs font-bold text-ink">Editable weights and levels</dt>
                    <dd className="mt-0.5 text-xs leading-relaxed text-ink-muted">
                      Each job profile sets weights that total 100, with Junior, Mid, Senior and Lead anchors.
                    </dd>
                  </div>
                  <div className="border-l-2 border-line-strong pl-3">
                    <dt className="text-xs font-bold text-ink">One pass threshold</dt>
                    <dd className="mt-0.5 text-xs leading-relaxed text-ink-muted">
                      Pipeline rules apply an org-wide pass threshold, 75% by default, instead of per-job cut-offs.
                    </dd>
                  </div>
                </dl>

                <div className="mt-5 flex flex-wrap items-center gap-x-4 gap-y-1">
                  <Link
                    href="/recruiter/rubrics"
                    className="group inline-flex items-center gap-1.5 text-sm font-semibold text-accent-blue hover:underline"
                  >
                    Open the rubric configurator
                    <ArrowUpRight className="h-4 w-4 transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5" aria-hidden="true" />
                  </Link>
                  <span className="font-mono text-[10px] text-ink-faint">Sign-in required</span>
                </div>
              </div>

              <div className="lg:col-span-7">
                <div className="rounded-xl border border-line bg-canvas p-5 sm:p-6">
                  <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line pb-3">
                    <span className="font-mono text-[10px] font-semibold uppercase tracking-[0.14em] text-ink-faint">
                      Evidence trail
                    </span>
                    <span className="text-[11px] text-ink-faint">Illustrative mapping</span>
                  </div>

                  <ol className="mt-4 space-y-4">
                    {EVIDENCE_TRAIL.map((step, index) => (
                      <li key={step.label} className="flex gap-3">
                        <span className="mt-0.5 flex h-6 w-6 shrink-0 items-center justify-center rounded-full border border-line bg-surface font-mono text-[10px] font-bold text-ink-muted">
                          {index + 1}
                        </span>
                        <div className="min-w-0">
                          <p className="text-[10px] font-semibold uppercase tracking-[0.12em] text-ink-faint">
                            {step.label}
                          </p>
                          <p className="mt-1 text-sm leading-relaxed text-ink">{step.text}</p>
                        </div>
                      </li>
                    ))}
                  </ol>

                  <p className="mt-4 border-t border-line pt-3 text-[11px] leading-relaxed text-ink-muted">
                    The same chain is used for the candidate&apos;s feedback and the recruiter dossier. Weights and
                    thresholds are configurable; values shown are the defaults.
                  </p>
                </div>

                <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 text-[11px] text-ink-muted">
                  <span className="inline-flex items-center gap-1.5">
                    <FileText className="h-3.5 w-3.5 text-accent-blue" aria-hidden="true" />
                    PDF export
                  </span>
                  <span aria-hidden="true" className="text-ink-faint">·</span>
                  <span className="inline-flex items-center gap-1.5">
                    <Layers className="h-3.5 w-3.5 text-accent-blue" aria-hidden="true" />
                    ATS sync
                  </span>
                  <span aria-hidden="true" className="text-ink-faint">·</span>
                  <span>Scorecard access limited to the hiring team</span>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* =========================================================
            7. ENGINEERING TRACKS (#tracks)
            ========================================================= */}
        <section id="tracks" className="scroll-mt-32 border-b border-line bg-canvas py-10 sm:py-12">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <div className="flex flex-col justify-between gap-4 border-b border-line pb-6 md:flex-row md:items-end">
              <div>
                <span className="text-sm font-semibold text-accent-blue">Engineering tracks</span>
                <h2 className="mt-2 max-w-2xl text-3xl font-black tracking-tight text-ink sm:text-4xl">
                  Practice the drills that feed the rubric
                </h2>
              </div>
              <p className="max-w-md text-sm leading-6 text-ink-muted">
                The practice lab mirrors the competency structure used in live interviews, so rehearsal and assessment
                speak the same language.
              </p>
            </div>

            <div className="mt-8 grid gap-8 lg:grid-cols-12 lg:gap-12">
              <div className="lg:col-span-4">
                <p className="max-w-prose text-sm leading-relaxed text-ink-muted">
                  Each drill opens with a starter question and lists the skills it tests. Results feed the same 0–5
                  skill scores that live interviews use.
                </p>

                <ul className="mt-4 space-y-2">
                  {[
                    'Starter question and skills tested shown up front',
                    'Difficulty and duration set per drill',
                    'Practice runs in the browser with your microphone',
                  ].map((item) => (
                    <li key={item} className="flex items-start gap-2 text-xs leading-relaxed text-ink-muted">
                      <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent-emerald" aria-hidden="true" />
                      {item}
                    </li>
                  ))}
                </ul>

                <div className="mt-5">
                  <Link
                    href="/candidate/practice"
                    prefetch={false}
                    className="group inline-flex items-center gap-1.5 text-sm font-semibold text-accent-blue hover:underline"
                  >
                    Open the practice lab
                    <ArrowRight className="h-4 w-4 transition-transform group-hover:translate-x-0.5" aria-hidden="true" />
                  </Link>
                  <p className="mt-1 font-mono text-[10px] text-ink-faint">Candidate sign-in required</p>
                </div>
              </div>

              <dl className="lg:col-span-8">
                {TRACKS.map((track) => (
                  <div
                    key={track.drill}
                    className="grid gap-1 border-b border-line py-4 first:border-t first:border-line sm:grid-cols-[minmax(0,1fr)_auto] sm:items-baseline sm:gap-6"
                  >
                    <dt>
                      <span className="block font-mono text-[10px] font-semibold uppercase tracking-[0.12em] text-ink-faint">
                        {track.category}
                      </span>
                      <span className="mt-1 block text-sm font-medium leading-snug text-ink">{track.drill}</span>
                    </dt>
                    <dd className="font-mono text-[11px] text-ink-muted">
                      {track.level} · {track.minutes} min
                    </dd>
                  </div>
                ))}
              </dl>
            </div>

            <p className="mt-4 text-[11px] text-ink-faint">Example drills from the practice catalogue.</p>
          </div>
        </section>

        {/* =========================================================
            8. FINAL CTA
            ========================================================= */}
        <section className="border-b border-inverse-line bg-inverse-canvas py-10 text-center text-white sm:py-12">
          <div className="mx-auto max-w-3xl px-4 sm:px-6 lg:px-8">
            <h2 className="text-balance text-3xl font-black sm:text-4xl">Assess your next candidate end to end</h2>
            <p className="mx-auto mt-3 max-w-2xl text-balance text-sm leading-6 text-inverse-ink-muted">
              Create a workspace, send one link and review the same artifacts shown here. Interview, coding, system
              design and aptitude all feed one candidate record. No card required to start.
            </p>
            <div className="mt-6 flex flex-col justify-center gap-3 sm:flex-row">
              <Link
                href="/register"
                className="rounded-lg border border-transparent bg-accent-blue px-7 py-3.5 text-sm font-bold text-on-brand transition-colors hover:bg-accent-blue-hover"
              >
                Create a workspace
              </Link>
              <Link
                href="/contact"
                className="rounded-lg border border-inverse-line-strong bg-inverse-surface px-7 py-3.5 text-sm font-semibold text-inverse-ink transition-colors hover:bg-inverse-surface-2"
              >
                Talk to sales
              </Link>
            </div>
            <div className="mt-5 flex flex-wrap justify-center gap-x-5 gap-y-2 text-[11px] text-inverse-ink-faint">
              {['Free to start', 'Browser only', 'PDF and ATS export'].map((item) => (
                <span key={item} className="inline-flex items-center gap-1.5">
                  <Check className="h-3.5 w-3.5 text-inverse-emerald" aria-hidden="true" />
                  {item}
                </span>
              ))}
            </div>
          </div>
        </section>
      </main>

      <Footer />
    </>
  );
}
