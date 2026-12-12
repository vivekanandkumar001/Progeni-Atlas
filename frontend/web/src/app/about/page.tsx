'use client';

import Link from 'next/link';
import { Navbar } from '@/components/Navbar';
import { Footer } from '@/components/Footer';
import {
  ShieldCheck,
  BrainCircuit,
  CheckCircle2,
  Sparkles,
  Lock,
  Globe2,
  Terminal,
  Activity,
} from 'lucide-react';

export default function AboutPage() {
  const engineeringPrinciples = [
    {
      title: 'Real-time audio latency',
      role: 'Streaming voice turns',
      description: 'Built on WebRTC and streaming speech recognition for natural, low-latency technical discussions without awkward conversational lag.',
      icon: Activity,
    },
    {
      title: 'Sandboxed code runtimes',
      role: 'In-browser execution',
      description: 'Monaco-powered development environment supporting Python, C++, Java, and TypeScript with automated edge-case test validation.',
      icon: Terminal,
    },
    {
      title: 'Objective mathematical rubrics',
      role: 'Unbiased evaluation',
      description: 'Grading is anchored to demonstrable code execution, algorithmic complexity, and structured communication rubrics.',
      icon: BrainCircuit,
    },
    {
      title: 'Privacy-first architecture',
      role: 'Transient processing',
      description: 'Session audio and code are encrypted in transit (TLS), and candidates see exactly what was captured in their own feedback.',
      icon: Lock,
    },
  ];

  const platformSpecs = [
    { number: 'Real-time', label: 'Two-way voice interviews' },
    { number: 'Monaco', label: 'Integrated code sandbox' },
    { number: 'Evidence', label: 'Linked to every score' },
    { number: 'WebRTC', label: 'Zero-install browser sessions' },
  ];

  return (
    <>
      <Navbar />

      <main className="min-h-screen bg-canvas text-ink selection:bg-accent-blue/20">
        {/* Hero Section */}
        <section className="relative overflow-hidden border-b border-line bg-surface py-12 sm:py-14">
          <div aria-hidden="true" className="pointer-events-none absolute inset-0 bg-grid-pattern opacity-30" />

          <div className="relative mx-auto max-w-5xl px-4 text-center sm:px-6 lg:px-8">
            <div className="mb-6 inline-flex items-center gap-2 rounded-full border border-line bg-surface-2 px-3.5 py-1.5 text-[11px] font-semibold text-ink-muted">
              <Sparkles className="h-3.5 w-3.5 text-accent-blue" aria-hidden="true" />
              Engineering mission
            </div>

            <h1 className="text-balance text-4xl font-black leading-[1.1] tracking-tight text-ink sm:text-5xl">
              We&apos;re building the future of{' '}
              <span className="text-accent-blue">
                technical interview mastery
              </span>
            </h1>

            <p className="mx-auto mt-4 max-w-2xl text-pretty text-sm leading-relaxed text-ink-muted sm:text-base">
              Progeni Atlas was founded with a singular conviction: engineering ability should be practiced and evaluated on real problem solving, logical clarity, and systems reasoning—not high-stress trick questions or scheduling bottlenecks.
            </p>

            <div className="mt-6 flex flex-wrap justify-center gap-3">
              <Link
                href="/candidate/practice"
                prefetch={false}
                className="inline-flex items-center gap-2 rounded-lg bg-accent-blue px-6 py-3 text-sm font-bold text-on-brand transition-colors hover:bg-accent-blue-hover"
              >
                Start free practice
              </Link>
              <Link
                href="#principles"
                className="inline-flex items-center gap-2 rounded-lg border border-line-strong bg-surface px-6 py-3 text-sm font-semibold text-ink transition-colors hover:bg-surface-2"
              >
                Engineering principles
              </Link>
            </div>
          </div>
        </section>

        {/* Platform Capabilities / Metrics */}
        <section className="border-b border-line bg-canvas py-8 sm:py-10">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <div className="grid grid-cols-2 gap-4 text-center sm:gap-8 lg:grid-cols-4">
              {platformSpecs.map((item, idx) => (
                <div key={idx} className="space-y-1">
                  <p className="font-mono text-2xl font-black text-accent-blue sm:text-3xl">
                    {item.number}
                  </p>
                  <p className="text-xs font-medium text-ink-muted sm:text-sm">
                    {item.label}
                  </p>
                </div>
              ))}
            </div>
          </div>
        </section>

        {/* Mission & Philosophy Section (#mission) */}
        <section id="mission" className="scroll-mt-20 border-b border-line bg-surface py-10 sm:py-12">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <div className="grid grid-cols-1 items-center gap-8 lg:grid-cols-2">
              <div className="space-y-4">
                <span className="block text-sm font-semibold text-accent-blue">
                  Mission &amp; philosophy
                </span>
                <h2 className="text-3xl font-black tracking-tight text-ink sm:text-4xl">
                  Eliminating interview anxiety, elevating engineering depth
                </h2>
                <p className="max-w-prose text-sm leading-relaxed text-ink-muted sm:text-base">
                  Traditional interviews are high-friction on both sides: candidates face inconsistent questioning, engineers repeat identical screens.
                </p>
                <p className="max-w-prose text-sm leading-relaxed text-ink-muted sm:text-base">
                  Progeni Atlas gives candidates an adaptive, two-way conversational partner that adjusts questions in real time and compiles rubric reports you can learn from.
                </p>

                <div className="space-y-2.5 pt-1">
                  {[
                    'Objective standards: every candidate is evaluated on clear, transparent criteria.',
                    'On-demand: practice or take screens whenever it suits you.',
                    'Actionable feedback: transcripts plus targeted recommendations.',
                  ].map((point, i) => (
                    <div key={i} className="flex items-start gap-3">
                      <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-accent-emerald" aria-hidden="true" />
                      <span className="text-sm text-ink-muted">{point}</span>
                    </div>
                  ))}
                </div>
              </div>

              <div className="relative">
                <div className="relative overflow-hidden rounded-xl border border-line bg-canvas p-5 sm:p-6">
                  <div className="mb-5 flex items-center gap-3 border-b border-line pb-5">
                    <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-accent-blue font-bold text-on-brand">
                      <BrainCircuit className="h-5 w-5" aria-hidden="true" />
                    </div>
                    <div>
                      <h3 className="text-base font-bold text-ink">Adaptive evaluation engine</h3>
                      <p className="text-xs text-ink-muted">Context-aware question synthesis</p>
                    </div>
                  </div>

                  <div className="space-y-3 text-xs">
                    <div className="rounded-lg bg-surface p-3.5">
                      <p className="mb-1 text-[10px] font-bold uppercase tracking-wider text-accent-cyan">
                        Context ingestion
                      </p>
                      <p className="text-ink">Resume and target-role competencies extracted into structured evaluation rubrics.</p>
                    </div>
                    <div className="rounded-lg bg-surface p-3.5">
                      <p className="mb-1 text-[10px] font-bold uppercase tracking-wider text-accent-indigo">
                        Two-way audio and video dialog
                      </p>
                      <p className="text-ink">Real-time candidate vocal answers trigger intelligent follow-ups on system trade-offs.</p>
                    </div>
                    <div className="rounded-lg bg-surface p-3.5">
                      <p className="mb-1 text-[10px] font-bold uppercase tracking-wider text-accent-emerald">
                        Evidence-linked feedback
                      </p>
                      <p className="text-ink">Granular scoring backed by automated unit test results and audio transcript evidence.</p>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </section>

        {/* Integrity & Anti-Bias Section (#integrity) */}
        <section id="integrity" className="scroll-mt-20 border-b border-line bg-canvas py-10 sm:py-12">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <div className="mx-auto mb-8 max-w-2xl space-y-3 text-center">
              <span className="block text-sm font-semibold text-accent-blue">
                Trust &amp; evaluation integrity
              </span>
              <h2 className="text-balance text-3xl font-black tracking-tight text-ink sm:text-4xl">
                Anti-bias guardrails and fair evaluation
              </h2>
              <p className="text-pretty text-sm text-ink-muted sm:text-base">
                We anchor our evaluation models to demonstrated problem solving and code correctness, reducing human bias.
              </p>
            </div>

            <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
              <div className="space-y-3 rounded-xl border border-line bg-surface p-5">
                <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-accent-blue/10 text-accent-blue">
                  <ShieldCheck className="h-5 w-5" aria-hidden="true" />
                </div>
                <h3 className="text-base font-bold text-ink">Objective rubric evaluation</h3>
                <p className="text-sm leading-relaxed text-ink-muted">
                  Candidate scoring relies strictly on semantic code accuracy, logical problem solving, and architecture reasoning. Personal demographics are never evaluated.
                </p>
              </div>

              <div className="space-y-3 rounded-xl border border-line bg-surface p-5">
                <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-accent-cyan/10 text-accent-cyan">
                  <Lock className="h-5 w-5" aria-hidden="true" />
                </div>
                <h3 className="text-base font-bold text-ink">Disclosed, minimal counters</h3>
                <p className="text-sm leading-relaxed text-ink-muted">
                  We record only what we disclose in the lobby — tab switches, paste events, and fullscreen exits, as counts for human review. We never watch your face, measure your attention, or store biometric profiles.
                </p>
              </div>

              <div className="space-y-3 rounded-xl border border-line bg-surface p-5">
                <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-accent-indigo/10 text-accent-indigo">
                  <Globe2 className="h-5 w-5" aria-hidden="true" />
                </div>
                <h3 className="text-base font-bold text-ink">Transparent candidate feedback</h3>
                <p className="text-sm leading-relaxed text-ink-muted">
                  Candidates receive comprehensive feedback reports highlighting specific areas of strength and concrete code optimizations to accelerate career growth.
                </p>
              </div>
            </div>
          </div>
        </section>

        {/* Engineering Principles Section (#principles) */}
        <section id="principles" className="scroll-mt-20 border-b border-line bg-surface py-10 sm:py-12">
          <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
            <div className="mx-auto mb-8 max-w-2xl space-y-3 text-center">
              <span className="block text-sm font-semibold text-accent-blue">
                Engineering pillars
              </span>
              <h2 className="text-balance text-3xl font-black tracking-tight text-ink sm:text-4xl">
                Designed for engineering excellence
              </h2>
              <p className="text-pretty text-sm text-ink-muted sm:text-base">
                Our platform architecture combines real-time streaming AI, in-browser compilation, and mathematical grading rubrics.
              </p>
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
              {engineeringPrinciples.map((item, i) => {
                const IconComponent = item.icon;
                return (
                  <div key={i} className="space-y-3 rounded-xl border border-line bg-canvas p-5 transition-colors hover:border-accent-blue/40">
                    <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-accent-blue/10 text-accent-blue">
                      <IconComponent className="h-5 w-5" aria-hidden="true" />
                    </div>
                    <div>
                      <h3 className="text-base font-bold text-ink">{item.title}</h3>
                      <p className="mt-0.5 text-xs font-semibold text-accent-blue">{item.role}</p>
                    </div>
                    <p className="text-xs leading-relaxed text-ink-muted">
                      {item.description}
                    </p>
                  </div>
                );
              })}
            </div>
          </div>
        </section>

        {/* CTA Bottom Banner */}
        <section className="border-b border-inverse-line bg-inverse-canvas py-10 text-center text-white sm:py-12">
          <div className="mx-auto max-w-3xl px-4 sm:px-6 lg:px-8">
            <span className="text-sm font-semibold text-inverse-cyan">Get started</span>
            <h2 className="mt-3 text-balance text-3xl font-black sm:text-4xl">Ready for a real technical interview?</h2>
            <p className="mx-auto mt-3 max-w-2xl text-balance text-sm leading-6 text-inverse-ink-muted">
              Practice a simulated drill and get evidence-linked feedback. No card required.
            </p>
            <div className="mt-6 flex flex-col justify-center gap-3 sm:flex-row">
              <Link
                href="/candidate/practice"
                prefetch={false}
                className="rounded-lg border border-transparent bg-accent-blue px-7 py-3.5 text-sm font-bold text-on-brand transition-colors hover:bg-accent-blue-hover"
              >
                Start free practice
              </Link>
              <Link
                href="/pricing"
                className="rounded-lg border border-inverse-line-strong bg-inverse-surface px-7 py-3.5 text-sm font-semibold text-inverse-ink transition-colors hover:bg-inverse-surface-2"
              >
                See pricing
              </Link>
            </div>
          </div>
        </section>
      </main>

      <Footer />
    </>
  );
}
