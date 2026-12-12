import React from 'react';
import type { Metadata } from 'next';
import Link from 'next/link';
import { Navbar } from '@/components/Navbar';
import { Footer } from '@/components/Footer';
import { FaqSection } from '@/components/FaqSection';
import { HomeDemo } from '@/components/home/HomeDemo';
import { HomePricing } from '@/components/home/HomePricing';
import { Icon, type IconName } from '@/components/home/Icon';

const HOME_TITLE = 'AI technical interviews with live coding and scored reports';
const HOME_DESCRIPTION =
  'Spoken AI interviews with live coding, adaptive follow-ups, and evidence-based scorecards — for serious practice and consistent hiring.';

export const metadata: Metadata = {
  title: HOME_TITLE,
  description: HOME_DESCRIPTION,
  alternates: { canonical: 'https://atlas.progeni.live' },
  openGraph: {
    title: HOME_TITLE,
    description: HOME_DESCRIPTION,
    url: 'https://atlas.progeni.live',
    siteName: 'Progeni Atlas',
    images: [{ url: '/progeni-atlas-logo.png', width: 1200, height: 630, alt: 'Progeni Atlas' }],
  },
  twitter: {
    card: 'summary_large_image',
    title: HOME_TITLE,
    description: HOME_DESCRIPTION,
    images: ['/progeni-atlas-logo.png'],
  },
};

const featureCards: { icon: IconName; title: string; text: string }[] = [
  {
    icon: 'video',
    title: 'Two-way AI video interviews',
    text: 'A natural candidate and AI interviewer conversation with live voice, video, and adaptive follow-up questions.',
  },
  {
    icon: 'brain',
    title: 'Resume, JD and role context',
    text: 'Each interview is built from the candidate resume, job description, target role, and required skills.',
  },
  {
    icon: 'code',
    title: 'Live coding and system design',
    text: 'Assess coding, architecture, and technical reasoning inside a focused interview workspace.',
  },
  {
    icon: 'shield',
    title: 'Session integrity signals',
    text: 'Record disclosed tab-switch, fullscreen, and paste counters. No facial tracking.',
  },
  {
    icon: 'chart',
    title: 'Evidence-based scorecards',
    text: 'Turn answers, coding performance, and competency signals into a structured, reviewable assessment.',
  },
];

const technicalInterviewTracks = [
  {
    title: 'Distributed Systems & Backend Architecture',
    category: 'Backend track',
    level: 'Advanced',
    levelColor: 'text-accent-rose bg-accent-rose/10 border-accent-rose/30',
    desc: 'Distributed concurrency, cache invalidation, locking semantics and high-throughput pipelines.',
  },
  {
    title: 'Frontend Architecture & Modern Web Systems',
    category: 'Frontend track',
    level: 'Core',
    levelColor: 'text-accent-blue bg-accent-blue/10 border-accent-blue/30',
    desc: 'DOM performance, state reactivity, rendering pipelines and accessibility standards.',
  },
  {
    title: 'Algorithms, Data Structures & Complexity',
    category: 'Computer science track',
    level: 'Advanced',
    levelColor: 'text-accent-rose bg-accent-rose/10 border-accent-rose/30',
    desc: 'Dynamic programming, graph invariants, memory bounds and algorithmic optimisation.',
  },
  {
    title: 'Engineering Leadership & Architectural Tradeoffs',
    category: 'System & leadership',
    level: 'Staff / Lead',
    levelColor: 'text-accent-emerald bg-accent-emerald/10 border-accent-emerald/30',
    desc: 'Architecture trade-offs, cross-functional leadership, fault tolerance and incident resolution.',
  },
];

const benefits: { title: string; text: string; icon: IconName }[] = [
  {
    title: 'AI-driven technical assessment',
    text: 'Evaluate demonstrated skills, not just resume keywords.',
    icon: 'brain',
  },
  {
    title: 'Consistent candidate evaluation',
    text: 'Use structured criteria across interviews and roles.',
    icon: 'check',
  },
  {
    title: 'Real-time interviewing',
    text: 'The AI interviewer listens, asks, and adapts naturally.',
    icon: 'mic',
  },
  {
    title: 'Practice with the same rubric',
    text: 'Candidates rehearse against the criteria hiring teams screen with.',
    icon: 'sparkles',
  },
  {
    title: 'Automated scorecards',
    text: 'Generate competency breakdowns and evidence for review.',
    icon: 'file',
  },
  {
    title: 'Enterprise governance',
    text: 'Centralise organisations, users, interviews, and audit visibility.',
    icon: 'building',
  },
];

const workflow = [
  ['01', 'Resume', 'Candidate experience, skills and background parsed into structured context.'],
  ['02', 'JD + role', 'Hiring requirements and the competencies the role actually needs.'],
  ['03', 'Question engine', 'Builds and adapts the interview dialogue against a live rubric.'],
  ['04', 'Candidate and AI', 'Spoken voice, live code, and disclosed integrity counters.'],
  ['05', 'Scorecard', 'Evidence-based report with competency scores and transcript excerpts.'],
];

const sampleScores = [
  ['Technical depth', '94%'],
  ['System design', '88%'],
  ['Live coding execution', '92%'],
  ['Communication and articulation', '85%'],
];

export default function Home() {
  return (
    <main className="min-h-screen overflow-x-clip bg-canvas text-ink selection:bg-cyan-500/20">
      <Navbar />

      {/* =====================================================================
          HERO — one primary action, one secondary link, static product preview.
          ===================================================================== */}
      <section id="hero" className="relative overflow-hidden border-b border-line bg-canvas pb-10 pt-8 lg:pb-16 lg:pt-14">
        <div className="pointer-events-none absolute inset-0 bg-grid-pattern opacity-30" />

        <div className="relative mx-auto grid max-w-7xl items-center gap-10 px-4 sm:px-6 lg:px-8 xl:grid-cols-[0.95fr_1.05fr]">
          <div>
            <div className="mb-6 inline-flex items-center gap-2 rounded-full border border-line bg-surface px-3.5 py-1.5 text-[11px] font-semibold text-ink-muted">
              <span className="h-2 w-2 rounded-full bg-accent-emerald" aria-hidden="true" />
              AI technical interviews
              <span className="hidden sm:inline">· Live coding · Structured reports</span>
            </div>

            <h1 className="max-w-2xl text-[2rem] font-black leading-[1.1] tracking-tight text-ink sm:text-5xl sm:leading-[1.08]">
              Interviews that test
              <br />
              <span className="text-accent-blue">real engineering skill.</span>
            </h1>

            <p className="mt-5 max-w-xl text-base leading-7 text-ink-muted sm:text-lg">
              Spoken AI interviews with live coding, adaptive follow-ups, and an evidence-based scorecard. Built for
              candidates who want serious practice and teams that need consistent screening.
            </p>

            <div className="mt-6 flex flex-col items-stretch gap-3 sm:flex-row sm:items-center">
              <Link
                href="/register"
                className="inline-flex items-center justify-center gap-2 rounded-lg bg-accent-blue px-7 py-3.5 text-sm font-bold text-on-brand transition-colors hover:bg-accent-blue-hover"
              >
                Start a free interview
                <Icon name="arrow-right" className="h-4 w-4" />
              </Link>

              <a
                href="#scorecard"
                className="inline-flex items-center justify-center gap-2 rounded-lg border border-line-strong bg-surface px-6 py-3.5 text-sm font-semibold text-ink transition-colors hover:bg-surface-2"
              >
                See a sample report
              </a>
            </div>

            <div className="mt-6 flex flex-wrap gap-x-5 gap-y-2.5 text-xs text-ink-muted">
              {['Live DSA coding', 'Spoken follow-ups', 'Evidence-based report'].map((item) => (
                <span key={item} className="inline-flex items-center gap-1.5 font-medium">
                  <Icon name="check" className="h-4 w-4 text-accent-emerald" />
                  {item}
                </span>
              ))}
            </div>
          </div>

          <div className="relative">
            <HomeDemo />
            <p className="mt-3 text-center text-[11px] text-ink-faint">
              A static preview of the interview room. Live sessions are created after sign-up.
            </p>
          </div>
        </div>
      </section>

      {/* =====================================================================
          INTERVIEW TRACKS — static grid; no auto-scrolling marquee.
          ===================================================================== */}
      <section id="tracks" className="border-b border-line bg-surface py-10 sm:py-12">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div className="mb-6 flex flex-col justify-between gap-4 md:flex-row md:items-end">
            <div>
              <div className="inline-flex items-center gap-2 text-sm font-semibold text-accent-blue">
                <Icon name="sparkles" className="h-3.5 w-3.5" />
                Interview tracks
              </div>
              <h2 className="mt-2 text-2xl font-extrabold text-ink sm:text-3xl">
                Tracks that mirror real engineering work
              </h2>
            </div>
            <p className="max-w-md text-xs text-ink-faint sm:text-sm">
              Each session targets the competencies the role actually needs, not generic trivia.
            </p>
          </div>

          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
            {technicalInterviewTracks.map((track) => (
              <div
                key={track.title}
                className="flex flex-col justify-between rounded-xl border border-line bg-surface p-4 transition-colors hover:border-line-strong"
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-mono text-[11px] font-medium text-accent-blue">
                      {track.category}
                    </span>
                    <span className={`rounded-md border px-2 py-0.5 text-[10px] font-bold ${track.levelColor}`}>
                      {track.level}
                    </span>
                  </div>
                  <h3 className="mt-2 text-sm font-bold text-ink">{track.title}</h3>
                  <p className="mt-1.5 text-xs leading-relaxed text-ink-muted">{track.desc}</p>
                </div>
                <div className="mt-4 flex items-center justify-between border-t border-line pt-3 text-[11px] text-ink-muted">
                  <span>Adaptive questions</span>
                  <span className="font-medium text-accent-blue">Live workspace</span>
                </div>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* =====================================================================
          CAPABILITIES
          ===================================================================== */}
      <section id="features" className="border-b border-line bg-canvas py-10 sm:py-12">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div className="mb-6 flex flex-col justify-between gap-4 md:flex-row md:items-end">
            <div>
              <span className="text-sm font-semibold text-accent-blue">Capabilities</span>
              <h2 className="mt-2 text-3xl font-black text-ink">What the platform actually does</h2>
            </div>
            <p className="max-w-md text-sm text-ink-muted">
              Five working parts of every interview, from context building to the final report.
            </p>
          </div>

          <ol className="border-t border-line">
            {featureCards.map(({ icon, title, text }, index) => (
              <li
                key={title}
                className="grid gap-2 border-b border-line py-3.5 sm:grid-cols-[minmax(0,3rem)_minmax(0,17rem)_1fr] sm:items-baseline sm:gap-6"
              >
                <span className="flex items-center gap-2 font-mono text-[11px] text-ink-faint">
                  <Icon name={icon} className="h-4 w-4 text-accent-blue" />
                  0{index + 1}
                </span>
                <h3 className="text-sm font-bold text-ink">{title}</h3>
                <p className="text-sm leading-6 text-ink-muted">{text}</p>
              </li>
            ))}
          </ol>
        </div>
      </section>

      {/* =====================================================================
          HOW IT WORKS
          ===================================================================== */}
      <section id="how-it-works" className="border-b border-line bg-surface-deep py-10 sm:py-12">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div className="flex flex-col justify-between gap-4 md:flex-row md:items-end">
            <div>
              <span className="text-sm font-semibold text-accent-blue">How it works</span>
              <h2 className="mt-2 text-3xl font-black text-ink sm:text-4xl">From your resume to a scored interview</h2>
            </div>
            <p className="max-w-md text-sm leading-6 text-ink-muted">
              The interview is personalised before it starts and adapts while the candidate is speaking.
            </p>
          </div>

          <ol className="mt-8 border-l border-line-strong lg:grid lg:grid-cols-5 lg:gap-5 lg:border-l-0">
            {workflow.map(([number, title, text]) => (
              <li
                key={number}
                className="relative pb-6 pl-10 last:pb-0 lg:border-t lg:border-line-strong lg:pb-0 lg:pl-0 lg:pt-4"
              >
                <span className="absolute -left-4 top-0 flex h-8 w-8 items-center justify-center rounded-full border border-line bg-surface font-mono text-[11px] font-bold text-accent-blue lg:static lg:mb-3">
                  {number}
                </span>
                <h3 className="text-base font-bold text-ink">{title}</h3>
                <p className="mt-1 text-sm leading-6 text-ink-muted">{text}</p>
              </li>
            ))}
          </ol>

          <div className="mt-6 grid gap-4 rounded-xl border border-line bg-surface p-5 md:grid-cols-2">
            <div>
              <p className="text-sm font-semibold text-accent-blue">Adaptive dialogue example</p>
              <p className="mt-2 text-sm leading-relaxed text-ink">
                The candidate explains API scaling, the interviewer checks foundational clarity, then probes
                distributed cache eviction and failure scenarios.
              </p>
            </div>
            <div className="rounded-lg border border-line bg-inset p-4 font-mono text-xs text-ink">
              <span className="font-bold text-accent-blue">AI:</span> &quot;How would you handle a cache stampede if
              10k workers query the same key?&quot;
              <br />
              <br />
              <span className="font-bold text-accent-violet">Evaluation:</span> Foundation verified. Testing mutex
              locking and probabilistic early expiration.
            </div>
          </div>
        </div>
      </section>

      {/* =====================================================================
          WHO IT IS FOR
          ===================================================================== */}
      <section id="benefits" className="border-b border-line bg-canvas py-10 sm:py-12">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div className="flex flex-col justify-between gap-4 md:flex-row md:items-end">
            <div>
              <span className="text-sm font-semibold text-accent-blue">Who it is for</span>
              <h2 className="mt-2 max-w-2xl text-3xl font-black text-ink sm:text-4xl">
                Built for candidates and the teams that hire them
              </h2>
            </div>
            <p className="max-w-md text-sm leading-6 text-ink-muted">
              One platform for practice and screening, with the same rubric and evidence trail.
            </p>
          </div>

          <div className="mt-8 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {benefits.map(({ title, text, icon }) => (
              <div key={title} className="rounded-xl border border-line bg-surface p-4">
                <Icon name={icon} className="h-5 w-5 text-accent-blue" />
                <h3 className="mt-3 text-sm font-bold text-ink">{title}</h3>
                <p className="mt-1.5 text-xs leading-5 text-ink-muted">{text}</p>
              </div>
            ))}
          </div>

          <div className="mt-6 grid gap-4 lg:grid-cols-2">
            <Link
              href="/candidate/dashboard"
              className="group rounded-xl border border-line bg-surface p-5 transition-colors hover:border-accent-blue"
            >
              <span className="text-xs font-semibold text-accent-blue">For candidates</span>
              <h3 className="mt-2 text-xl font-black text-ink">Practice. Prepare. Perform.</h3>
              <p className="mt-2 text-sm text-ink-muted">
                Practice interviews, full-length mock exams, live coding, and turn-by-turn feedback.
              </p>
              <span className="mt-4 inline-flex items-center gap-2 text-sm font-bold text-accent-blue">
                Candidate portal
                <Icon name="arrow-right" className="h-4 w-4 transition-transform group-hover:translate-x-0.5" />
              </span>
            </Link>

            <Link
              href="/recruiter/dashboard"
              className="group rounded-xl border border-line bg-surface p-5 transition-colors hover:border-accent-blue"
            >
              <span className="text-xs font-semibold text-accent-blue">For recruiters and teams</span>
              <h3 className="mt-2 text-xl font-black text-ink">Interview at scale.</h3>
              <p className="mt-2 text-sm text-ink-muted">
                Create job campaigns, invite candidates, review integrity counters, and open verified dossiers.
              </p>
              <span className="mt-4 inline-flex items-center gap-2 text-sm font-bold text-accent-blue">
                Recruiter portal
                <Icon name="arrow-right" className="h-4 w-4 transition-transform group-hover:translate-x-0.5" />
              </span>
            </Link>
          </div>
        </div>
      </section>

      {/* =====================================================================
          SAMPLE SCORECARD
          ===================================================================== */}
      <section id="scorecard" className="border-b border-line bg-surface-deep py-10 sm:py-12">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div className="flex flex-col justify-between gap-4 md:flex-row md:items-end">
            <div>
              <span className="text-sm font-semibold text-accent-blue">Sample report</span>
              <h2 className="mt-2 text-3xl font-black text-ink sm:text-4xl">Evidence behind every score</h2>
            </div>
            <p className="max-w-md text-sm leading-6 text-ink-muted">
              Every session ends with a report you can read in minutes: scores, transcript excerpts, and the reasoning
              behind each rating.
            </p>
          </div>

          <div className="mt-8 rounded-xl border border-line bg-surface p-5 shadow-sm sm:p-6">
            <div className="flex flex-col justify-between gap-4 border-b border-line pb-5 sm:flex-row sm:items-center">
              <div>
                <p className="font-mono text-xs font-semibold text-accent-blue">Sample report template</p>
                <h3 className="mt-1 text-xl font-black text-ink">Evidence-linked competency breakdown</h3>
                <p className="text-xs text-ink-muted">
                  The report below is an illustrative sample, not a real candidate.
                </p>
              </div>
              <div className="rounded-lg border border-line bg-surface-2 px-4 py-2.5">
                <span className="text-xs font-bold text-ink-muted">Illustrative sample</span>
              </div>
            </div>

            <div className="mt-5 grid gap-5 lg:grid-cols-[1.2fr_.8fr]">
              <div className="rounded-lg border border-line bg-inset p-5">
                <p className="text-xs font-semibold text-accent-blue">Sample feedback extract</p>
                <p className="mt-3 text-sm italic leading-6 text-ink">
                  &quot;Candidate articulated the difference between pessimistic and optimistic locking with distributed
                  Redis leases, and accounted for clock skew via the Redlock algorithm.&quot;
                </p>
                <div className="mt-4 flex flex-wrap gap-2 text-[11px] text-accent-emerald">
                  <span className="rounded-full border border-emerald-400/30 bg-emerald-400/5 px-2.5 py-1">
                    ✓ Full audio turn transcript
                  </span>
                  <span className="rounded-full border border-emerald-400/30 bg-emerald-400/5 px-2.5 py-1">
                    ✓ Objective rubric grading
                  </span>
                </div>
              </div>

              <div className="space-y-4">
                {sampleScores.map(([name, score]) => (
                  <div key={name}>
                    <div className="flex justify-between text-xs font-semibold">
                      <span className="text-ink">{name}</span>
                      <span className="font-bold text-accent-blue">{score}</span>
                    </div>
                    <div className="mt-1.5 h-2 overflow-hidden rounded-full border border-line bg-surface-2">
                      <div className="h-full rounded-full bg-accent-blue" style={{ width: score }} />
                    </div>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      </section>

      <HomePricing />

      <FaqSection compact />

      {/* =====================================================================
          FINAL CTA
          ===================================================================== */}
      <section className="border-b border-inverse-line bg-inverse-canvas py-10 text-center text-white sm:py-12">
        <div className="mx-auto max-w-3xl px-4 sm:px-6 lg:px-8">
          <span className="text-sm font-semibold text-inverse-cyan">Get started</span>
          <h2 className="mt-3 text-3xl font-black sm:text-4xl">Ready to try a real AI interview?</h2>
          <p className="mx-auto mt-3 max-w-2xl text-sm leading-6 text-balance text-inverse-ink-muted">
            Start free, then keep practising or invite your first candidate. No card required.
          </p>
          <div className="mt-6 flex flex-col justify-center gap-3.5 sm:flex-row">
            <Link
              href="/register"
              className="rounded-lg border border-transparent bg-accent-blue px-7 py-3.5 text-sm font-bold text-on-brand transition-colors hover:bg-accent-blue-hover"
            >
              Start a free interview
            </Link>
            <Link
              href="/contact"
              className="rounded-lg border border-inverse-line-strong bg-inverse-surface px-7 py-3.5 text-sm font-semibold text-inverse-ink transition-colors hover:bg-inverse-surface-2"
            >
              Talk to us
            </Link>
          </div>
        </div>
      </section>

      <Footer />
    </main>
  );
}
