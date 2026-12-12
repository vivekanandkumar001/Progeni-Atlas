'use client';

import React, { useEffect, useState } from 'react';
import { apiFetch } from '@/lib/api';
import Link from 'next/link';
import { Navbar } from '@/components/Navbar';
import { Footer } from '@/components/Footer';
import {
  Briefcase,
  MapPin,
  Clock,
  Sparkles,
  Heart,
  Globe,
  Zap,
  CheckCircle2,
  X,
  Send } from 'lucide-react';

type CareerJob = {
  id?: string;
  job_id?: string;
  title: string;
  dept: string;
  location?: string;
  type?: string;
  description?: string;
};

const fieldClass =
  'w-full rounded-xl border border-line bg-surface px-3.5 py-2.5 text-sm text-ink transition-colors placeholder:text-ink-faint hover:border-line-strong focus:border-accent-blue focus:outline-none focus:ring-2 focus:ring-blue-500/20';

export default function CareerPage() {
  const [selectedDept, setSelectedDept] = useState('All');
  const [selectedJob, setSelectedJob] = useState<CareerJob | null>(null);
  const [applyModalOpen, setApplyModalOpen] = useState(false);
  const [applicationSubmitted, setApplicationSubmitted] = useState(false);
  const [submittingApply, setSubmittingApply] = useState(false);
  const [applyError, setApplyError] = useState<string | null>(null);

  const [applicantName, setApplicantName] = useState('');
  const [applicantEmail, setApplicantEmail] = useState('');
  const [applicantLinkedIn, setApplicantLinkedIn] = useState('');
  const [applicantNote, setApplicantNote] = useState('');

  const [liveJobs, setLiveJobs] = useState<CareerJob[]>([]);
  const [loadingJobs, setLoadingJobs] = useState(true);

  useEffect(() => {
    let isMounted = true;
    async function loadOpenings() {
      try {
        const res = await apiFetch('/api/careers/openings');
        if (res.ok) {
          const data = (await res.json()) as { success: boolean; jobs?: CareerJob[] };
          if (isMounted && data.success && Array.isArray(data.jobs) && data.jobs.length > 0) {
            setLiveJobs(data.jobs);
          }
        }
      } catch (err) {
        console.warn('Failed to fetch live openings, fallback to static defaults:', err);
      } finally {
        if (isMounted) setLoadingJobs(false);
      }
    }
    loadOpenings();
    return () => { isMounted = false; };
  }, []);

  const perks = [
    {
      icon: Globe,
      title: 'Remote-First Culture',
      desc: 'Work from anywhere in the world. We offer home office stipends and co-working allowances.',
    },
    {
      icon: Zap,
      title: 'High-Impact Ownership',
      desc: 'Flat organization where every engineer and researcher shapes product roadmap directly.',
    },
    {
      icon: Sparkles,
      title: 'Top-Tier Compensation & Equity',
      desc: 'Competitive salary benchmarked against top tech tiers, with meaningful early equity ownership.',
    },
    {
      icon: Heart,
      title: 'Comprehensive Health & Wellness',
      desc: 'Full medical, dental, vision coverage with mental health and gym wellness subsidies.',
    },
  ];

  // Careers are managed exclusively from the /super-admin/careers panel.
  // No hardcoded fallback: the public page renders whatever the admin publishes.

  const jobs = liveJobs;

  const filteredJobs =
    selectedDept === 'All' ? jobs : jobs.filter((j) => j.dept === selectedDept);
  const departmentOptions = ['All', ...Array.from(new Set(jobs.map((j) => j.dept).filter(Boolean)))] as string[];

  const handleOpenApply = (job: CareerJob) => {
    setSelectedJob(job);
    setApplyModalOpen(true);
    setApplicationSubmitted(false);
    setApplyError(null);
  };

  const handleApplySubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmittingApply(true);
    setApplyError(null);
    try {
      const res = await apiFetch('/api/careers/apply', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          jobId: selectedJob?.id || selectedJob?.job_id,
          jobTitle: selectedJob?.title,
          applicantName,
          applicantEmail,
          applicantLinkedIn,
          applicantNote,
        }),
      });
      if (!res.ok) {
        const errData = (await res.json().catch(() => ({}))) as { error?: string };
        throw new Error(errData.error || 'Failed to submit application.');
      }
      setApplicationSubmitted(true);
      setTimeout(() => {
        setApplyModalOpen(false);
        setApplicationSubmitted(false);
        setApplicantName('');
        setApplicantEmail('');
        setApplicantLinkedIn('');
        setApplicantNote('');
      }, 2500);
    } catch (err) {
      setApplyError(err instanceof Error ? err.message : 'Failed to submit application. Please try again.');
    } finally {
      setSubmittingApply(false);
    }
  };

  return (
    <main className="min-h-screen bg-canvas text-ink flex flex-col selection:bg-cyan-500/20">
      <Navbar />

      {/* Hero Section */}
      <section className="border-b border-line bg-surface">
        <div className="mx-auto max-w-6xl px-4 py-14 sm:px-6 lg:px-8 lg:py-20">
          <div className="max-w-3xl">
            <p className="text-[11px] font-bold uppercase tracking-[0.16em] text-accent-cyan">
              Careers at Progeni Atlas
            </p>
            <h1 className="mt-2 text-3xl font-bold tracking-tight text-ink sm:text-4xl lg:text-5xl">
              How we make hiring decisions clearer
            </h1>
            <p className="mt-3 max-w-2xl text-sm text-ink-muted sm:text-base">
              We work on generative audio, real-time code sandboxing, and algorithmic fairness. Explore what we are building and how we approach candidate evaluation.
            </p>
            <div className="mt-6 flex flex-wrap items-center gap-3">
              <a
                href={jobs.length > 0 ? '#openings' : '/about'}
                className="inline-flex items-center gap-2 rounded-xl bg-accent-blue px-5 py-2.5 text-sm font-bold text-white transition-colors hover:bg-accent-blue-hover"
              >
                {loadingJobs
                  ? 'View roles'
                  : jobs.length > 0
                    ? `View open roles (${jobs.length})`
                    : 'Learn about Progeni'}
              </a>
              {!loadingJobs && jobs.length === 0 && (
                <Link
                  href="/contact"
                  className="inline-flex items-center gap-2 rounded-xl border border-line bg-surface-2 px-5 py-2.5 text-sm font-semibold text-ink transition-colors hover:bg-surface-3"
                >
                  Get in touch
                </Link>
              )}
            </div>
          </div>
        </div>
      </section>

      {/* Perks Grid */}
      <section className="py-20 bg-surface border-b border-line">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center max-w-3xl mx-auto mb-16 space-y-3">
            <span className="text-xs font-bold text-accent-cyan uppercase tracking-wider block">
              LIFE AT PROGENI ATLAS
            </span>
            <h2 className="text-3xl font-black text-ink tracking-tight">
              Why You&apos;ll Love Working Here
            </h2>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-6">
            {perks.map((p, i) => {
              const IconComp = p.icon;
              return (
                <div key={i} className="space-y-3 rounded-xl border border-line bg-surface p-5">
                  <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-line bg-surface-2 text-accent-cyan">
                    <IconComp className="h-5 w-5" />
                  </div>
                  <h3 className="text-sm font-bold text-ink">{p.title}</h3>
                  <p className="text-xs leading-relaxed text-ink-muted">{p.desc}</p>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* Open Positions Section (#openings) */}
      <section id="openings" className="py-20 bg-surface-deep scroll-mt-20">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 space-y-10">
          <div className="flex flex-col sm:flex-row items-center justify-between gap-4 border-b border-line pb-6">
            <div>
              <h2 className="text-2xl sm:text-3xl font-black text-ink">Open Positions</h2>
              <p className="text-xs sm:text-sm text-ink-muted mt-1">
                {jobs.length > 0
                  ? `Showing ${filteredJobs.length} of ${jobs.length} active role${jobs.length === 1 ? '' : 's'}`
                  : 'No open roles are listed right now.'}
              </p>
            </div>

            {/* Department Filter Pills — only when there is something to filter */}
            {departmentOptions.length > 1 && (
              <div className="flex items-center gap-2 flex-wrap">
                {departmentOptions.map((dept) => (
                  <button
                    key={dept}
                    type="button"
                    onClick={() => setSelectedDept(dept)}
                    className={`cursor-pointer rounded-full px-3.5 py-1.5 text-xs font-bold transition-colors ${
                      selectedDept === dept
                        ? 'border border-accent-blue/30 bg-accent-blue/10 text-accent-blue'
                        : 'border border-line bg-surface text-ink-muted hover:text-ink'
                    }`}
                  >
                    {dept}
                  </button>
                ))}
              </div>
            )}
          </div>

          {/* Job List Cards */}
          <div className="space-y-4">
            {loadingJobs ? (
              Array.from({ length: 3 }).map((_, i) => (
                <div
                  key={`skeleton-${i}`}
                  className="p-6 sm:p-7 rounded-xl border border-line bg-surface shadow-xs animate-pulse space-y-3"
                >
                  <div className="flex gap-2">
                    <div className="h-4 w-20 rounded-full bg-surface-2" />
                    <div className="h-4 w-32 rounded bg-surface-2" />
                  </div>
                  <div className="h-5 w-2/3 rounded bg-surface-2" />
                  <div className="h-3 w-full rounded bg-surface-2" />
                  <div className="h-3 w-5/6 rounded bg-surface-2" />
                </div>
              ))
            ) : filteredJobs.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-line-strong p-10 text-center sm:p-12">
                <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl border border-line bg-surface-2 text-accent-cyan">
                  <Briefcase className="h-6 w-6" />
                </div>
                <h3 className="mt-4 text-base font-bold text-ink">No open roles right now</h3>
                <p className="mx-auto mt-1 max-w-md text-xs leading-relaxed text-ink-muted sm:text-sm">
                  We publish openings here as soon as a team opens one. You can still express interest or ask us
                  anything - we reply within one business day.
                </p>
                <div className="mt-4 flex flex-wrap items-center justify-center gap-2">
                  <Link
                    href="/contact"
                    className="inline-flex items-center gap-2 rounded-xl bg-accent-blue px-5 py-2.5 text-xs font-bold text-white transition-colors hover:bg-accent-blue-hover"
                  >
                    Contact us
                  </Link>
                  <Link
                    href="/about"
                    className="inline-flex items-center gap-2 rounded-xl border border-line bg-surface-2 px-5 py-2.5 text-xs font-semibold text-ink transition-colors hover:bg-surface-3"
                  >
                    Learn about Progeni
                  </Link>
                </div>
                <p className="mt-4 text-[10px] text-ink-faint">
                  Tip: check back weekly - this list updates automatically when roles are published.
                </p>
              </div>
            ) : (
              <div className="divide-y divide-line overflow-hidden rounded-2xl border border-line bg-surface">
                {filteredJobs.map((job) => (
                  <div
                    key={job.id}
                    className="flex flex-col justify-between gap-6 p-6 transition-colors hover:bg-surface-2/60 sm:flex-row sm:items-center"
                  >
                <div className="space-y-2 max-w-2xl">
                  <div className="flex items-center gap-2.5 flex-wrap">
                    <span className="text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full bg-blue-500/10 text-accent-blue  border border-blue-500/20">
                      {job.dept}
                    </span>
                    <span className="text-[11px] text-ink-muted flex items-center gap-1 font-medium">
                      <MapPin className="w-3.5 h-3.5" />
                      {job.location}
                    </span>
                    <span className="text-[11px] text-ink-muted flex items-center gap-1 font-medium">
                      <Clock className="w-3.5 h-3.5" />
                      {job.type}
                    </span>
                  </div>

                  <h3 className="text-lg font-bold text-ink">{job.title}</h3>
                  <p className="text-xs text-ink-muted leading-relaxed">{job.description}</p>
                </div>

                <div className="shrink-0">
                  <button
                    type="button"
                    onClick={() => handleOpenApply(job)}
                    className="flex w-full cursor-pointer items-center justify-center gap-2 rounded-xl bg-accent-blue px-5 py-2.5 text-xs font-bold text-white transition-colors hover:bg-accent-blue-hover sm:w-auto"
                  >
                    <span>Apply now</span>
                  </button>
                </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </section>

      {/* Interactive Application Modal */}
      {applyModalOpen && selectedJob && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-surface-2/60 backdrop-blur-sm animate-fadeIn">
          <div className="relative w-full max-w-lg rounded-xl bg-surface  border border-line  p-6 sm:p-8 shadow-2xl">
            <button
              type="button"
              aria-label="Close application modal"
              onClick={() => setApplyModalOpen(false)}
              className="absolute top-5 right-5 p-2 rounded-full text-ink-muted hover:text-ink "
            >
              <X className="w-5 h-5" />
            </button>

            <div className="flex items-center gap-3 mb-6">
              <div className="w-10 h-10 rounded-2xl bg-accent-blue text-on-brand flex items-center justify-center shadow-md">
                <Briefcase className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-lg font-bold text-ink ">Apply for Role</h3>
                <p className="text-xs text-ink-faint">{selectedJob.title}</p>
              </div>
            </div>

            {applicationSubmitted ? (
              <div className="py-8 text-center space-y-3">
                <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-emerald-500/10 text-emerald-500">
                  <CheckCircle2 className="h-6 w-6" />
                </div>
                <h4 className="text-lg font-bold text-ink ">Application Received!</h4>
                <p className="text-xs text-ink-faint max-w-xs mx-auto">
                  Thank you for applying to Progeni Atlas. Our talent team reviews applications within 48 hours.
                </p>
              </div>
            ) : (
              <form onSubmit={handleApplySubmit} className="space-y-4">
                <div>
                  <label htmlFor="career-applicant-name" className="block text-xs font-bold text-ink-muted  mb-1">
                    Full Name *
                  </label>
                  <input
                    id="career-applicant-name"
                    type="text"
                    required
                    value={applicantName}
                    onChange={(e) => setApplicantName(e.target.value)}
                    placeholder="Please enter your full name"
                    className={fieldClass}
                  />
                </div>

                <div>
                  <label htmlFor="career-applicant-email" className="block text-xs font-bold text-ink-muted  mb-1">
                    Email Address *
                  </label>
                  <input
                    id="career-applicant-email"
                    type="email"
                    required
                    value={applicantEmail}
                    onChange={(e) => setApplicantEmail(e.target.value)}
                    placeholder="Please enter your email address"
                    className={fieldClass}
                  />
                </div>

                <div>
                  <label htmlFor="career-applicant-linkedin" className="block text-xs font-bold text-ink-muted  mb-1">
                    LinkedIn / GitHub / Portfolio URL
                  </label>
                  <input
                    id="career-applicant-linkedin"
                    type="url"
                    value={applicantLinkedIn}
                    onChange={(e) => setApplicantLinkedIn(e.target.value)}
                    placeholder="Please enter LinkedIn, GitHub, or portfolio URL"
                    className={fieldClass}
                  />
                </div>

                <div>
                  <label htmlFor="career-applicant-note" className="block text-xs font-bold text-ink-muted  mb-1">
                    Resume / Brief Note
                  </label>
                  <textarea
                    id="career-applicant-note"
                    rows={3}
                    value={applicantNote}
                    onChange={(e) => setApplicantNote(e.target.value)}
                    placeholder="Please briefly highlight your relevant experience and projects..."
                    className={fieldClass}
                  />
                </div>

                {applyError && (
                  <p className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3 py-2 text-xs text-accent-rose">
                    {applyError}
                  </p>
                )}

                <button
                  type="submit"
                  disabled={submittingApply}
                  className="mt-2 flex w-full cursor-pointer items-center justify-center gap-2 rounded-xl bg-accent-blue py-3 text-sm font-bold text-white transition-colors hover:bg-accent-blue-hover disabled:cursor-not-allowed disabled:opacity-60"
                >
                  {submittingApply ? (
                    <>
                      <span className="h-4 w-4 animate-spin rounded-full border-2 border-white border-t-transparent" />
                      <span>Submitting…</span>
                    </>
                  ) : (
                    <>
                      <Send className="h-4 w-4" />
                      <span>Submit application</span>
                    </>
                  )}
                </button>
              </form>
            )}
          </div>
        </div>
      )}

      <Footer hasOpenRoles={!loadingJobs && jobs.length > 0} />
    </main>
  );
}
