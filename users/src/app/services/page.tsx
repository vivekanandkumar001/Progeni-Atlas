'use client';

import React, { useEffect, useState } from 'react';
import Link from 'next/link';
import { Navbar } from '@/components/layout/Navbar';
import { Footer } from '@/components/layout/Footer';
import { FaqSection } from '@/components/home/FaqSection';
import {
  ArrowRight,
  ArrowUpRight,
  Brain,
  Building2,
  Check,
  FileSpreadsheet,
  FileText,
  Terminal,
  UserCheck,
  Users,
  Video,
  Webhook,
} from 'lucide-react';
import {
  AptitudeVisual,
  CodingVisual,
  DossierVisual,
  IntegrityVisual,
  InterviewVisual,
  PracticeVisual,
  RubricVisual,
} from '@/components/services/ServiceVisuals';

type Service = {
  id: string;
  short: string;
  title: string;
  description: string;
  features: string[];
  linkText: string;
  linkHref: string;
  externalNote?: string;
  publicLinkText?: string;
  publicLinkHref?: string;
  publicLinkNote?: string;
};

const SERVICES: Service[] = [
  {
    id: 'interviewer',
    short: 'Interview',
    title: 'Two-way AI video interview',
    description:
      'Candidates open a link and talk to an AI interviewer on camera in the browser. It reads the résumé, job description and target level before the session, asks follow-up questions from what the candidate actually says, and keeps a transcript with audio you can replay.',
    features: [
      'Questions follow the candidate’s answers, not a fixed script',
      'Résumé, job description and role level become the interview brief',
      'Transcript and audio replay stored with the session',
      'Interview language configured at the platform level',
    ],
    linkText: 'See the interviewer in action',
    linkHref: '/portfolio#showcase',
  },
  {
    id: 'coding',
    short: 'Coding',
    title: 'Live coding in the browser',
    description:
      'The candidate writes and runs code inside the interview with no local setup. Python 3 and JavaScript execute in a sandbox, unit tests check edge cases, and the scorecard records how the solution performs. An architecture whiteboard covers system design rounds.',
    features: [
      'Python 3 and JavaScript today, with more runtimes in progress',
      'Automated unit tests, including edge cases',
      'Architecture whiteboard for system design rounds',
      'Keystroke history for reviewing debugging and refactoring',
    ],
    linkText: 'Explore coding drills',
    linkHref: '/candidate/practice',
    externalNote: 'Requires candidate sign-in',
  },
  {
    id: 'aptitude',
    short: 'Aptitude',
    title: 'Timed aptitude and reasoning tests',
    description:
      'Quantitative, logical, verbal, data interpretation and abstract reasoning tracks run in fullscreen under one server-authoritative timer. Each attempt produces its own scorecard and stays in the candidate’s attempt history, separate from the interview.',
    features: [
      'Reasoning tracks from quantitative to abstract',
      'One overall timer with server-side expiry',
      'Fullscreen mode with disclosed counters',
      'Per-attempt scorecard and attempt history',
    ],
    linkText: 'Open the aptitude arena',
    linkHref: '/candidate/aptitude',
    externalNote: 'Requires candidate sign-in',
  },
  {
    id: 'practice',
    short: 'Practice',
    title: 'Practice drills for candidates',
    description:
      'Candidates rehearse the same competency structure used in live interviews. Each drill shows the starter question, skills tested, difficulty and duration before it begins, and answers can be spoken or typed.',
    features: [
      'System design, DSA, databases and behavioural drills',
      'Starter question and skills shown up front',
      'Voice or text answers in the browser',
      'Micro-feedback after each answer',
    ],
    linkText: 'Open the practice lab',
    linkHref: '/candidate/practice',
    externalNote: 'Requires candidate sign-in',
  },
  {
    id: 'proctoring',
    short: 'Integrity',
    title: 'Integrity checks with disclosed counters',
    description:
      'Instead of watching the candidate, we count the things a reviewer needs to know about: tab switches, fullscreen exits and paste attempts. Candidates see the same notice in the lobby, and every counter appears in the report for a human to weigh.',
    features: [
      'Tab and window-focus changes counted per session',
      'Pastes into the editor counted, not blocked silently',
      'Fullscreen exits recorded with timestamps',
      'No camera analysis, gaze tracking or biometric storage',
    ],
    linkText: 'What candidates are told',
    linkHref: '/ai-transparency',
  },
  {
    id: 'dossiers',
    short: 'Dossiers',
    title: 'Scorecards and candidate dossiers',
    description:
      'When the interview ends, the report is already being written: scores for technical depth, system design, problem solving and communication, each with notes tied to what the candidate said or wrote. Export it as a PDF or push it to your ATS.',
    features: [
      'Four competency scores instead of one opaque number',
      'Notes linked to transcript turns and code',
      'One-click PDF export for hiring committees',
      'Access limited to recruiters on the hiring team',
    ],
    linkText: 'See a sample dossier',
    linkHref: '/portfolio#showcase',
    publicLinkText: 'Open the dossier console',
    publicLinkHref: '/recruiter/dossiers',
    publicLinkNote: 'Sign-in required',
  },
  {
    id: 'rubrics',
    short: 'Rubrics',
    title: 'Rubrics you can adjust',
    description:
      'Set the bar per role and per level. Each job profile keeps its own competency weights and level anchors, while the organisation sets the pass threshold used by pipeline rules.',
    features: [
      'Junior, mid, senior and lead level anchors',
      'Four competency weights that must total 100',
      'Role blueprints with skills and reviewer instructions',
      'Org-wide pass threshold for automated pipeline rules',
    ],
    linkText: 'Preview the rubric settings',
    linkHref: '/portfolio#showcase',
    publicLinkText: 'Open the rubric configurator',
    publicLinkHref: '/recruiter/rubrics',
    publicLinkNote: 'Sign-in required',
  },
];

const VISUALS = [
  InterviewVisual,
  CodingVisual,
  AptitudeVisual,
  PracticeVisual,
  IntegrityVisual,
  DossierVisual,
  RubricVisual,
];

const SPECS = [
  { icon: Video, label: 'AI interviews', detail: 'Spoken follow-ups, no script' },
  { icon: Terminal, label: 'Python 3 + JavaScript', detail: 'Sandboxed test runs' },
  { icon: Brain, label: 'Aptitude + practice', detail: 'Timed tests and drills' },
  { icon: FileText, label: 'PDF + ATS', detail: 'Export and sync' },
];

const INTEGRATIONS = [
  {
    label: 'Applicant tracking',
    icon: Building2,
    items: ['Greenhouse', 'Workday', 'Lever', 'Ashby'],
    note: 'Invites, status updates and finished scorecards.',
  },
  {
    label: 'Import and export',
    icon: FileSpreadsheet,
    items: ['Google Sheets', 'CSV'],
    note: 'Bulk candidate import and report export.',
  },
  {
    label: 'Custom',
    icon: Webhook,
    items: ['REST API', 'Webhooks'],
    note: 'For the parts your stack already owns.',
  },
];

export default function ServicesPage() {
  const [activeService, setActiveService] = useState<string>('');

  // Scroll-spy for the sticky section nav: highlight the section in view.
  useEffect(() => {
    const sections = SERVICES
      .map((service) => document.getElementById(service.id))
      .filter((element): element is HTMLElement => element !== null);
    if (sections.length === 0 || typeof IntersectionObserver === 'undefined') return;

    const observer = new IntersectionObserver(
      (entries) => {
        let best: IntersectionObserverEntry | null = null;
        for (const entry of entries) {
          if (entry.isIntersecting && (!best || entry.intersectionRatio > best.intersectionRatio)) {
            best = entry;
          }
        }
        if (best) setActiveService(best.target.id);
      },
      { rootMargin: '-40% 0px -50% 0px', threshold: [0, 0.25, 0.5, 1] }
    );
    sections.forEach((section) => observer.observe(section));
    return () => observer.disconnect();
  }, []);

  return (
    <>
      <Navbar />

      <main className="min-h-screen bg-canvas text-ink">
        {/* =========================================================
            1. HERO
            ========================================================= */}
        <section className="relative overflow-hidden border-b border-line bg-surface py-10 sm:py-14">
          <div aria-hidden="true" className="pointer-events-none absolute inset-0 bg-grid-pattern opacity-30" />

          <div className="relative mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <div className="mx-auto max-w-3xl text-center">
              <span className="text-sm font-semibold text-accent-blue">Platform overview</span>

              <h1 className="mt-3 text-balance text-[2rem] font-black leading-[1.08] tracking-tight text-ink sm:text-5xl">
                Run engineering assessments from one link
              </h1>

              <p className="mt-4 text-pretty text-sm leading-relaxed text-ink-muted sm:text-base">
                Candidates speak with an AI interviewer, write and run code in the browser and sketch a system design.
                Timed aptitude tests and practice drills sit alongside it, each with its own scorecard.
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
                  href="/portfolio#showcase"
                  className="inline-flex items-center justify-center rounded-lg border border-line-strong bg-surface px-6 py-3 text-sm font-semibold text-ink transition-colors hover:bg-surface-2"
                >
                  See a sample report
                </Link>
              </div>

              <div className="mt-5 flex flex-wrap justify-center gap-x-5 gap-y-2 text-xs text-ink-muted">
                {['AI interviews', 'Live coding', 'Aptitude tests', 'PDF dossier'].map((item) => (
                  <span key={item} className="inline-flex items-center gap-1.5 font-medium">
                    <Check className="h-3.5 w-3.5 text-accent-emerald" aria-hidden="true" />
                    {item}
                  </span>
                ))}
              </div>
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
              aria-label="Services on this page"
              className="flex gap-1 overflow-x-auto py-2 [scrollbar-width:none] [&::-webkit-scrollbar]:hidden"
            >
              {SERVICES.map((service, index) => (
                <a
                  key={service.id}
                  href={`#${service.id}`}
                  aria-current={activeService === service.id ? 'true' : undefined}
                  className={`flex shrink-0 items-center gap-2 rounded-md px-3 py-2 text-xs font-semibold transition-colors ${
                    activeService === service.id
                      ? 'bg-surface-2 text-ink'
                      : 'text-ink-muted hover:bg-surface-2 hover:text-ink'
                  }`}
                >
                  <span className="font-mono text-[10px] text-ink-faint">
                    {String(index + 1).padStart(2, '0')}
                  </span>
                  {service.short}
                </a>
              ))}
            </nav>
          </div>
        </div>

        {/* =========================================================
            4. SERVICE SECTIONS
            ========================================================= */}
        <section className="border-b border-line bg-canvas pb-2 pt-10 sm:pt-12">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <div className="flex flex-col justify-between gap-4 border-b border-line pb-6 md:flex-row md:items-end">
              <div>
                <span className="text-sm font-semibold text-accent-blue">Platform</span>
                <h2 className="mt-2 text-3xl font-black tracking-tight text-ink sm:text-4xl">
                  Seven services on one platform
                </h2>
              </div>
              <p className="max-w-md text-sm leading-6 text-ink-muted">
                Interview, coding, aptitude, practice, integrity, dossiers and rubrics. Each service keeps its own record
                while reading from the same candidate profile.
              </p>
            </div>

            {SERVICES.map((service, index) => {
              const Visual = VISUALS[index];
              const reverse = index % 2 === 1;

              return (
                <article
                  key={service.id}
                  id={service.id}
                  className="scroll-mt-32 grid gap-6 border-b border-line py-9 last:border-b-0 lg:grid-cols-12 lg:items-center lg:gap-12 lg:py-12"
                >
                  <div className={`lg:col-span-5 ${reverse ? 'lg:order-2' : ''}`}>
                    <div className="flex items-center gap-2 font-mono text-[11px] uppercase tracking-[0.14em] text-ink-faint">
                      <span>{String(index + 1).padStart(2, '0')}</span>
                      <span aria-hidden="true" className="h-px w-5 bg-line-strong" />
                      <span>{service.short}</span>
                    </div>

                    <h3 className="mt-3 text-xl font-bold tracking-tight text-ink sm:text-2xl">{service.title}</h3>

                    <p className="mt-2 max-w-prose text-sm leading-relaxed text-ink-muted">{service.description}</p>

                    <ul className="mt-4 grid gap-x-6 gap-y-2 sm:grid-cols-2">
                      {service.features.map((feature) => (
                        <li key={feature} className="flex items-start gap-2 text-xs leading-relaxed text-ink-muted">
                          <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent-emerald" aria-hidden="true" />
                          <span>{feature}</span>
                        </li>
                      ))}
                    </ul>

                    <div className="mt-5 flex flex-wrap items-center gap-x-5 gap-y-2">
                      <Link
                        href={service.linkHref}
                        className="group inline-flex items-center gap-1.5 text-sm font-semibold text-accent-blue underline-offset-4 hover:underline"
                      >
                        {service.linkText}
                        <ArrowRight
                          className="h-4 w-4 transition-transform group-hover:translate-x-0.5"
                          aria-hidden="true"
                        />
                      </Link>
                      {service.externalNote && (
                        <span className="text-[11px] text-ink-faint">{service.externalNote}</span>
                      )}
                    </div>

                    {service.publicLinkHref && service.publicLinkText && (
                      <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 border-t border-line pt-3">
                        <span className="text-[11px] text-ink-faint">For hiring teams</span>
                        <Link
                          href={service.publicLinkHref}
                          className="text-xs font-semibold text-ink-muted underline-offset-4 hover:text-accent-blue hover:underline"
                        >
                          {service.publicLinkText}
                        </Link>
                        {service.publicLinkNote && (
                          <span className="font-mono text-[10px] text-ink-faint">{service.publicLinkNote}</span>
                        )}
                      </div>
                    )}
                  </div>

                  <div
                    className={`lg:col-span-7 ${reverse ? 'lg:order-1' : ''}`}
                    aria-hidden="true"
                  >
                    <Visual />
                  </div>
                </article>
              );
            })}
          </div>
        </section>

        {/* =========================================================
            5. WHO IT IS FOR
            ========================================================= */}
        <section className="border-b border-line bg-surface py-10 sm:py-12">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <div className="flex flex-col justify-between gap-4 md:flex-row md:items-end">
              <div>
                <span className="text-sm font-semibold text-accent-blue">Who it is for</span>
                <h2 className="mt-2 max-w-2xl text-3xl font-black tracking-tight text-ink sm:text-4xl">
                  Built for both sides of the assessment
                </h2>
              </div>
              <p className="max-w-md text-sm leading-6 text-ink-muted">
                The same questions, rubric and evidence trail serve candidates preparing for a loop and teams running
                one.
              </p>
            </div>

            <div className="mt-6 grid gap-4 lg:grid-cols-2">
              <div className="flex flex-col rounded-xl border border-line bg-canvas p-5">
                <div className="flex items-center gap-3">
                  <span className="flex h-10 w-10 items-center justify-center rounded-xl border border-line bg-surface text-accent-blue">
                    <UserCheck className="h-5 w-5" aria-hidden="true" />
                  </span>
                  <div>
                    <p className="text-xs font-semibold text-accent-blue">For candidates</p>
                    <h3 className="text-lg font-bold text-ink">Practise the real format</h3>
                  </div>
                </div>
                <p className="mt-3 text-sm leading-relaxed text-ink-muted">
                  Spoken questions, live coding, timed aptitude tests and a scorecard at the end. Rehearse against the
                  same competency structure hiring teams screen with.
                </p>
                <ul className="mt-4 grid gap-2 sm:grid-cols-2">
                  {['Practice interviews', 'Timed aptitude tests', 'Turn-by-turn feedback', 'Credit-based pricing'].map(
                    (item) => (
                      <li key={item} className="flex items-center gap-2 text-xs text-ink-muted">
                        <Check className="h-3.5 w-3.5 text-accent-emerald" aria-hidden="true" />
                        {item}
                      </li>
                    )
                  )}
                </ul>
                <Link
                  href="/candidate/dashboard"
                  className="group mt-5 inline-flex items-center gap-1.5 text-sm font-semibold text-accent-blue hover:underline"
                >
                  Go to the candidate portal
                  <ArrowUpRight
                    className="h-4 w-4 transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5"
                    aria-hidden="true"
                  />
                </Link>
              </div>

              <div className="flex flex-col rounded-xl border border-line bg-canvas p-5">
                <div className="flex items-center gap-3">
                  <span className="flex h-10 w-10 items-center justify-center rounded-xl border border-line bg-surface text-accent-blue">
                    <Users className="h-5 w-5" aria-hidden="true" />
                  </span>
                  <div>
                    <p className="text-xs font-semibold text-accent-blue">For hiring teams</p>
                    <h3 className="text-lg font-bold text-ink">Run a consistent screen</h3>
                  </div>
                </div>
                <p className="mt-3 text-sm leading-relaxed text-ink-muted">
                  Create a job, invite candidates, set the rubric and review reports with integrity counters attached.
                  Run aptitude tracks alongside the interview. No scheduling hand-offs between interviewers.
                </p>
                <ul className="mt-4 grid gap-2 sm:grid-cols-2">
                  {['Job campaigns', 'Candidate dossiers', 'ATS sync', 'Role permissions'].map((item) => (
                    <li key={item} className="flex items-center gap-2 text-xs text-ink-muted">
                      <Check className="h-3.5 w-3.5 text-accent-emerald" aria-hidden="true" />
                      {item}
                    </li>
                  ))}
                </ul>
                <Link
                  href="/recruiter/dashboard"
                  className="group mt-5 inline-flex items-center gap-1.5 text-sm font-semibold text-accent-blue hover:underline"
                >
                  Go to the recruiter portal
                  <ArrowUpRight
                    className="h-4 w-4 transition-transform group-hover:-translate-y-0.5 group-hover:translate-x-0.5"
                    aria-hidden="true"
                  />
                </Link>
              </div>
            </div>
          </div>
        </section>

        {/* =========================================================
            6. INTEGRATIONS
            ========================================================= */}
        <section className="border-b border-line bg-canvas py-10 sm:py-12">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <div className="grid gap-8 lg:grid-cols-12 lg:gap-12">
              <div className="lg:col-span-5">
                <span className="text-sm font-semibold text-accent-blue">Integrations</span>
                <h2 className="mt-2 text-3xl font-black tracking-tight text-ink sm:text-4xl">
                  Keep the stack you already use
                </h2>
                <p className="mt-3 max-w-md text-sm leading-relaxed text-ink-muted">
                  Invites, status updates and finished scorecards can sync back to your applicant tracking system. If
                  yours is not on the list, CSV import and a webhook cover it.
                </p>
                <Link
                  href="/recruiter/integrations"
                  className="group mt-4 inline-flex items-center gap-1.5 text-sm font-semibold text-accent-blue hover:underline"
                >
                  See integration settings
                  <ArrowRight
                    className="h-4 w-4 transition-transform group-hover:translate-x-0.5"
                    aria-hidden="true"
                  />
                </Link>
                <p className="mt-1 text-[11px] text-ink-faint">Recruiter sign-in required</p>
              </div>

              <dl className="lg:col-span-7">
                {INTEGRATIONS.map(({ label, icon: IconComponent, items, note }) => (
                  <div
                    key={label}
                    className="grid gap-2 border-b border-line py-4 last:border-b-0 sm:grid-cols-[10rem_minmax(0,1fr)] sm:gap-5"
                  >
                    <dt className="flex items-center gap-2 text-xs font-semibold text-ink">
                      <IconComponent className="h-4 w-4 text-accent-blue" aria-hidden="true" />
                      {label}
                    </dt>
                    <dd>
                      <div className="flex flex-wrap gap-1.5">
                        {items.map((item) => (
                          <span
                            key={item}
                            className="rounded-md border border-line bg-surface px-2.5 py-1 text-xs font-medium text-ink"
                          >
                            {item}
                          </span>
                        ))}
                      </div>
                      <p className="mt-2 text-[11px] text-ink-muted">{note}</p>
                    </dd>
                  </div>
                ))}
              </dl>
            </div>
          </div>
        </section>

        {/* Public FAQ anchor: /services stays reachable for signed-out visitors,
            unlike the landing page that signed-in users are redirected away from. */}
        <FaqSection />

        {/* =========================================================
            7. FINAL CTA
            ========================================================= */}
        <section className="border-b border-inverse-line bg-inverse-canvas py-10 text-center text-white sm:py-12">
          <div className="mx-auto max-w-3xl px-4 sm:px-6 lg:px-8">
            <h2 className="text-balance text-3xl font-black sm:text-4xl">Assess your next engineer end to end</h2>
            <p className="mx-auto mt-3 max-w-2xl text-balance text-sm leading-6 text-inverse-ink-muted">
              Interview, coding, system design, aptitude and practice on one platform. No card required to start.
            </p>
            <div className="mt-6 flex flex-col justify-center gap-3 sm:flex-row">
              <Link
                href="/register"
                className="rounded-lg border border-transparent bg-accent-blue px-7 py-3.5 text-sm font-bold text-on-brand transition-colors hover:bg-accent-blue-hover"
              >
                Start a free assessment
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
