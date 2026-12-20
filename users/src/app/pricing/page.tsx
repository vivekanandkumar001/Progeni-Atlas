'use client';

import React, { useState, useEffect } from 'react';
import Link from 'next/link';
import { Navbar } from '@/components/layout/Navbar';
import { Footer } from '@/components/layout/Footer';
import { Skeleton } from '@/components/ui';
import { apiJson } from '@/lib/api';
import {
  Check,
  ShieldCheck,
  Sparkles,
  Zap,
  Building2 } from 'lucide-react';

interface PlanCard {
  name: string;
  badge: string;
  price: string;
  priceNum: number;
  credits: string;
  period: string;
  description: string;
  popular: boolean;
  buttonText: string;
  buttonHref: string;
  features: string[];
  notIncluded?: string[];
}

export default function PricingPage() {
  const [audience, setAudience] = useState<'candidate' | 'recruiter'>('candidate');
  // Never seed live pricing UI with invented plans. The API is authoritative.
  const [candidatePlans, setCandidatePlans] = useState<PlanCard[]>([]);
  const [recruiterPlans, setRecruiterPlans] = useState<PlanCard[]>([]);
  const [packagesLoading, setPackagesLoading] = useState(true);
  const [packagesError, setPackagesError] = useState<string | null>(null);

  useEffect(() => {
    let isMounted = true;
    async function loadPackages() {
      setPackagesLoading(true);
      setPackagesError(null);
      try {
        const data = await apiJson<{ success: boolean; packages: Array<Record<string, unknown>> }>('/api/packages');
        if (!isMounted) return;
        if (!data?.success || !Array.isArray(data.packages) || data.packages.length === 0) {
          setPackagesError('Pricing could not be loaded right now. Please try again shortly.');
          return;
        }

        const allPkgs = data.packages;

        // 1. Candidate plans from Super Admin
        const candPkgs = allPkgs.filter(
          (p: any) => p.target_audience === 'individual' || p.target_audience === 'both'
        );
        if (candPkgs.length > 0) {
          const mappedCand: PlanCard[] = candPkgs.map((pkg: any) => {
            const priceNum = Number(pkg.price ?? pkg.monthlyPrice ?? 0);
            const priceStr = priceNum === 0 ? '₹0' : `₹${priceNum.toLocaleString('en-IN')}`;
            const periodStr =
              priceNum === 0
                ? 'Free trial'
                : pkg.billing_period === 'monthly'
                ? 'month'
                : pkg.billing_period === 'yearly'
                ? 'year'
                : 'one-time pack';

            const creditsStr = pkg.credits
              ? `${pkg.credits} Credits`
              : `${pkg.included_interviews || 1} Mock Trial${(pkg.included_interviews || 1) > 1 ? 's' : ''}`;

            const defaultFeats = [
              `${pkg.included_interviews || 1} Full AI Technical Mock Round${(pkg.included_interviews || 1) > 1 ? 's' : ''}`,
              'Live Spoken Dialogue & Adaptive Follow-ups',
              'Browser Code Execution (Python, C++, JS)',
              'Instant Performance Scorecard & Dossier',
            ];

            const isPopular = Boolean(
              pkg.popular ||
              String(pkg.name || '').toLowerCase().includes('popular') ||
              String(pkg.name || '').toLowerCase().includes('placement')
            );

            // Wallet maps package id -> packName and honours ?pack= on open.
            // Keep the CTA honest: it must open checkout with this pack selected.
            const packRef = String(pkg.id || pkg.package_id || `pack_${priceNum}`);

            return {
              name: pkg.name || 'Candidate Plan',
              badge: priceNum === 0 ? 'INSTANT TRIAL' : isPopular ? 'TOP PICK' : 'PRACTICE PACK',
              price: priceStr,
              priceNum,
              credits: creditsStr,
              period: periodStr,
              description: pkg.description || 'Targeted interview practice for engineering roles.',
              popular: isPopular,
              buttonText: priceNum === 0 ? 'Start Free Mock' : `Buy ${pkg.name} (${priceStr})`,
              buttonHref:
                priceNum === 0
                  ? '/register'
                  : `/candidate/wallet?pack=${encodeURIComponent(packRef)}`,
              features: Array.isArray(pkg.features) && pkg.features.length > 0 ? pkg.features : defaultFeats,
              notIncluded: [],
            };
          });
          setCandidatePlans(mappedCand);
        }

        // 2. Recruiter plans from Super Admin
        const recPkgs = allPkgs.filter(
          (p: any) => p.target_audience === 'organization' || p.target_audience === 'both'
        );
        if (recPkgs.length > 0) {
          const mappedRec: PlanCard[] = recPkgs.map((pkg: any) => {
            const priceNum = Number(pkg.price ?? pkg.monthlyPrice ?? 0);
            const priceStr = priceNum === 0 ? '₹0' : `₹${priceNum.toLocaleString('en-IN')}`;
            const periodStr =
              priceNum === 0
                ? 'Free trial'
                : pkg.billing_period === 'monthly'
                ? 'month'
                : pkg.billing_period === 'yearly'
                ? 'year'
                : '₹1.00 = 1 Credit';

            const creditsStr = pkg.credits
              ? `${pkg.credits.toLocaleString('en-IN')} Credits`
              : `${pkg.included_interviews || 20} Candidate Screenings`;

            const defaultFeats = [
              `${creditsStr} (~${Math.round((pkg.credits || 500) / 2)} mins)`,
              `Up to ${pkg.included_interviews || 20} Candidate Interview Sessions`,
              'Automated Candidate Dossiers & PDF Reports',
              'Custom Role Rubric Templates & Weights',
              `${pkg.included_recruiter_seats || 3} Team Member Seats`,
            ];

            const isPopular = Boolean(
              pkg.popular ||
              String(pkg.name || '').toLowerCase().includes('popular') ||
              String(pkg.name || '').toLowerCase().includes('growth')
            );

            const packRef = String(pkg.id || pkg.package_id || `pack_${priceNum}`);

            return {
              name: pkg.name || 'Recruiter Pack',
              badge: priceNum === 0 ? 'FREE TEAM TRIAL' : isPopular ? 'GROWTH SCALE' : (pkg.tier === 'enterprise' ? 'ENTERPRISE' : 'FOR TEAMS'),
              price: priceStr,
              priceNum,
              credits: creditsStr,
              period: periodStr,
              description: pkg.description || 'Automated AI technical screening for hiring teams.',
              popular: isPopular,
              buttonText: priceNum === 0 ? 'Start Free Team Trial' : `Choose Plan (${priceStr})`,
              buttonHref:
                priceNum === 0
                  ? '/register'
                  : `/recruiter/billing?pack=${encodeURIComponent(packRef)}`,
              features: Array.isArray(pkg.features) && pkg.features.length > 0 ? pkg.features : defaultFeats,
              notIncluded: [],
            };
          });
          setRecruiterPlans(mappedRec);
        }
      } catch {
        if (isMounted) {
          setPackagesError('Pricing could not be loaded right now. Please try again shortly.');
        }
      } finally {
        if (isMounted) setPackagesLoading(false);
      }
    }
    void loadPackages();
    return () => {
      isMounted = false;
    };
  }, []);

  const activePlans = audience === 'candidate' ? candidatePlans : recruiterPlans;

  // Cheapest paid candidate pack — keeps the tab label and hero copy in sync
  // with whatever prices are actually set in Super Admin (no hard-coded ₹49).
  const paidPrices = candidatePlans.map((p) => p.priceNum).filter((n) => n > 0);
  const minCandidatePrice = paidPrices.length > 0 ? Math.min(...paidPrices) : null;
  const hasPaidCandidatePack = minCandidatePrice !== null;
  const freePlan = candidatePlans.find((p) => p.priceNum === 0) || null;
  const recruiterPaidPrices = recruiterPlans.map((p) => p.priceNum).filter((n) => n > 0);
  const minRecruiterPrice = recruiterPaidPrices.length > 0 ? Math.min(...recruiterPaidPrices) : null;
  const recruiterFreePlan = recruiterPlans.find((p) => p.priceNum === 0) || null;
  const candidateTabLabel =
    minCandidatePrice !== null
      ? `Candidate Practice Packs · from ₹${minCandidatePrice.toLocaleString('en-IN')}`
      : 'Candidate Practice Packs';

  // Card count decides the grid so 1-2 packs don't stretch full-width and
  // 4 packs always sit in one clean row on desktop.
  const gridClassesFor = (count: number): string => {
    if (count <= 1) return 'grid-cols-1 max-w-md mx-auto';
    if (count === 2) return 'grid-cols-1 sm:grid-cols-2 max-w-3xl mx-auto';
    if (count === 3) return 'grid-cols-1 sm:grid-cols-2 lg:grid-cols-3';
    return 'grid-cols-1 sm:grid-cols-2 lg:grid-cols-4';
  };

  return (
    <main className="min-h-screen bg-canvas text-ink flex flex-col">
      <Navbar />

      {/* Pricing header */}
      <section className="border-b border-line bg-surface">
        <div className="mx-auto max-w-5xl px-4 py-10 text-center sm:px-6 lg:px-8 lg:py-14">
          <p className="text-[11px] font-bold uppercase tracking-[0.16em] text-accent-cyan">Pricing</p>
          <h1 className="mt-2 text-3xl font-bold tracking-tight text-ink sm:text-4xl">
            {audience === 'candidate'
              ? 'Practice packs for every candidate'
              : 'Screening packs for hiring teams'}
          </h1>
          <p className="mx-auto mt-2 max-w-2xl text-sm text-ink-muted">
            {packagesLoading
              ? audience === 'candidate'
                ? 'Loading the latest practice packs…'
                : 'Loading the latest recruiter packs…'
              : packagesError
              ? 'Pricing is temporarily unavailable. Please try again shortly.'
              : audience === 'candidate'
              ? `Start free${freePlan ? ` with ${freePlan.credits.toLowerCase()}` : ''}. When you're ready to level up, choose simple one-time packs${hasPaidCandidatePack ? ` starting at just ₹${minCandidatePrice?.toLocaleString('en-IN')}` : ''}.`
              : `Start with ${recruiterFreePlan ? recruiterFreePlan.credits.toLowerCase() : 'free welcome credits'} on signup. Scale with one-time team credit packs${minRecruiterPrice !== null ? ` starting at ₹${minRecruiterPrice.toLocaleString('en-IN')}` : ''}.`}
          </p>

          {/* Audience switcher */}
          <div className="mt-6 flex justify-center" role="tablist" aria-label="Audience">
            <div className="flex gap-6 border-b border-line">
              <button
                type="button"
                role="tab"
                aria-selected={audience === 'candidate'}
                onClick={() => setAudience('candidate')}
                className={`relative flex cursor-pointer items-center gap-2 px-1 pb-2.5 text-xs font-bold transition-colors sm:text-sm ${
                  audience === 'candidate' ? 'text-accent-cyan' : 'text-ink-muted hover:text-ink'
                }`}
              >
                <Sparkles className="h-3.5 w-3.5" />
                <span>{candidateTabLabel}</span>
                {audience === 'candidate' && <span className="absolute inset-x-0 -bottom-px h-0.5 rounded-full bg-accent-cyan" />}
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={audience === 'recruiter'}
                onClick={() => setAudience('recruiter')}
                className={`relative flex cursor-pointer items-center gap-2 px-1 pb-2.5 text-xs font-bold transition-colors sm:text-sm ${
                  audience === 'recruiter' ? 'text-accent-cyan' : 'text-ink-muted hover:text-ink'
                }`}
              >
                <Building2 className="h-3.5 w-3.5" />
                <span>Recruiter &amp; team packs</span>
                {audience === 'recruiter' && <span className="absolute inset-x-0 -bottom-px h-0.5 rounded-full bg-accent-cyan" />}
              </button>
            </div>
          </div>
        </div>
      </section>

      {/* Plan cards */}
      <section className="bg-canvas py-12 sm:py-16">
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          {packagesLoading ? (
            <div className={`grid gap-5 ${gridClassesFor(3)}`} aria-label="Loading pricing plans">
              {Array.from({ length: 3 }).map((_, idx) => (
                <div key={idx} className="space-y-5 rounded-2xl border border-line bg-surface p-6">
                  <Skeleton className="h-3 w-24" />
                  <Skeleton className="h-6 w-2/3" />
                  <Skeleton className="h-3 w-full" />
                  <Skeleton className="h-10 w-32" />
                  <Skeleton className="h-6 w-28" />
                  <Skeleton className="h-11 w-full" />
                </div>
              ))}
            </div>
          ) : packagesError || activePlans.length === 0 ? (
            <div className="rounded-2xl border border-line bg-surface p-10 text-center text-sm text-ink-muted">
              {packagesError || 'No plans are configured for this audience right now.'}
            </div>
          ) : (
            <div className={`grid gap-5 ${gridClassesFor(activePlans.length)}`}>
              {activePlans.map((plan, i) => (
                <div
                  key={i}
                  className={`relative flex flex-col rounded-2xl border bg-surface p-6 transition-shadow ${
                    plan.popular
                      ? 'border-accent-blue/60 shadow-lg shadow-cyan-500/5'
                      : 'border-line hover:shadow-md'
                  }`}
                >
                  {plan.popular && (
                    <span className="absolute -top-2.5 left-6 rounded-full bg-accent-blue px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-wide text-white">
                      Most popular
                    </span>
                  )}

                  <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">{plan.badge}</p>
                  <h2 className="mt-1 text-lg font-bold text-ink">{plan.name}</h2>
                  <p className="mt-1 min-h-[32px] text-xs leading-relaxed text-ink-muted">{plan.description}</p>

                  <div className="mt-4 flex items-baseline gap-1">
                    <span className="text-3xl font-black tabular-nums tracking-tight text-ink">{plan.price}</span>
                    <span className="text-xs font-medium text-ink-muted">/ {plan.period}</span>
                  </div>
                  <div className="mt-2 inline-flex w-fit items-center gap-1.5 rounded-lg border border-line bg-surface-2 px-2.5 py-1 text-[11px] font-semibold text-ink-muted">
                    <Zap className="h-3 w-3 text-accent-cyan" />
                    <span>{plan.credits}</span>
                  </div>

                  <ul className="mt-5 flex-1 space-y-2.5 border-t border-line pt-5">
                    {plan.features.map((feat, idx) => (
                      <li key={idx} className="flex items-start gap-2 text-xs text-ink-muted">
                        <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-accent-emerald" />
                        <span className="leading-snug">{feat}</span>
                      </li>
                    ))}
                  </ul>

                  <Link
                    href={plan.buttonHref}
                    className={`mt-6 flex w-full cursor-pointer items-center justify-center gap-2 rounded-xl px-4 py-2.5 text-xs font-bold transition-colors sm:text-sm ${
                      plan.popular
                        ? 'bg-accent-blue text-white hover:bg-accent-blue-hover'
                        : 'border border-line bg-surface-2 text-ink hover:bg-surface-3'
                    }`}
                  >
                    <span>{plan.buttonText}</span>
                  </Link>
                </div>
              ))}
            </div>
          )}

          {/* Free trial strip */}
          <div className="mt-10 flex flex-col items-center justify-between gap-4 rounded-2xl border border-line bg-surface p-5 sm:p-6 md:flex-row">
            <div className="flex items-start gap-3 text-center md:text-left">
              <ShieldCheck className="mt-0.5 h-5 w-5 shrink-0 text-accent-emerald" />
              <div>
                {audience === 'candidate' ? (
                  <>
                    <p className="text-sm font-bold text-ink">
                      {packagesLoading
                        ? 'Loading free trial details…'
                        : freePlan
                        ? `Start with ${freePlan.credits} upon signup`
                        : 'Start your free trial upon signup'}
                    </p>
                    <p className="mt-0.5 max-w-xl text-xs leading-relaxed text-ink-muted">
                      {packagesLoading
                        ? 'Checking the current free trial included with registration.'
                        : freePlan
                        ? `New users receive ${freePlan.credits.toLowerCase()} after OTP verification. Practice your first live AI interview without entering any payment card.`
                        : 'Practice your first live AI interview without entering any payment card.'}
                    </p>
                  </>
                ) : (
                  <>
                    <p className="text-sm font-bold text-ink">
                      {packagesLoading
                        ? 'Loading team trial details…'
                        : recruiterFreePlan
                        ? `Start with ${recruiterFreePlan.credits} for your team`
                        : 'Start autonomous screening for your team'}
                    </p>
                    <p className="mt-0.5 max-w-xl text-xs leading-relaxed text-ink-muted">
                      {packagesLoading
                        ? 'Checking the welcome credits included with workspace registration.'
                        : recruiterFreePlan
                        ? `New recruiter organizations receive ${recruiterFreePlan.credits.toLowerCase()} on signup to run a live AI technical screening and review automated dossiers before purchasing a team pack.`
                        : 'Create your organization workspace and test live AI technical screening before purchasing a team pack.'}
                    </p>
                  </>
                )}
                <p className="mt-1 text-[10px] uppercase tracking-wide text-ink-faint">
                  {audience === 'candidate'
                    ? 'No hidden charges · No card required'
                    : 'For hiring teams · 0.5 credits / min · No lock-in'}
                </p>
              </div>
            </div>
            <Link
              href="/register"
              className="shrink-0 whitespace-nowrap rounded-xl bg-accent-blue px-5 py-2.5 text-xs font-bold text-white transition-colors hover:bg-accent-blue-hover"
            >
              {audience === 'candidate' ? 'Claim free trial' : 'Start free team trial'}
            </Link>
          </div>
        </div>
      </section>

      <Footer />
    </main>
  );
}
