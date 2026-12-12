'use client';

import React, { useEffect, useState } from 'react';
import Link from 'next/link';
import { CheckCircle2 } from 'lucide-react';

type Plan = {
  name: string;
  price: string;
  credits: string;
  note: string;
  items: string[];
  popular: boolean;
  cta: string;
  href: string;
  periodLabel: string;
};

const FALLBACK_PLANS: Plan[] = [
  {
    name: 'Free Starter',
    price: '₹0',
    credits: '10 Credits',
    note: 'Free full technical screening round (20 mins)',
    items: [
      '1 Full AI Technical Mock Round (20 mins)',
      'Live Coding & Spoken Voice Analysis',
      'Instant Scorecard & Feedback',
      'No Credit Card Required',
    ],
    popular: false,
    cta: 'Start Free Trial',
    href: '/register',
    periodLabel: '',
  },
  {
    name: 'Warm-up Pack',
    price: '₹49',
    credits: '50 Credits',
    note: 'Quick practice before a real interview',
    items: [
      '50 AI Credits (100 mins practice)',
      '3 Full DSA or Behavioral Rounds',
      'Turn-by-Turn Audio & Transcripts',
      'Target Role & Topic Tailoring',
    ],
    popular: false,
    cta: 'Get 50 Credits',
    href: '/candidate/wallet?pack=pkg-candidate-warmup',
    periodLabel: 'one-time',
  },
  {
    name: 'Placement Ready',
    price: '₹99',
    credits: '100 Credits',
    note: 'Most chosen for campus & job prep',
    items: [
      '100 AI Credits (200 mins practice)',
      '6-7 Full Technical & Design Rounds',
      'Resume Defense + Custom JD Parsing',
      'Role & Custom JD Rubric Scoring',
    ],
    popular: true,
    cta: 'Get 100 Credits',
    href: '/candidate/wallet?pack=pkg-candidate-placement',
    periodLabel: 'one-time',
  },
  {
    name: 'Pro Mastery',
    price: '₹199',
    credits: '200 Credits',
    note: 'Best value for placements',
    items: [
      '200 AI Credits (400 mins practice)',
      '13+ Full Technical, DSA & HR Rounds',
      'Role-Specific Question Sets',
      'Priority AI Speech & Audio Latency',
    ],
    popular: false,
    cta: 'Get 200 Credits',
    href: '/candidate/wallet?pack=pkg-candidate-pro',
    periodLabel: 'one-time',
  },
];

/**
 * Pricing is managed in Super Admin, so the marketing page reads the same
 * package API instead of keeping a second editable copy. The static table is
 * only a deterministic fallback when the API is unreachable.
 */
export function HomePricing() {
  const [plans, setPlans] = useState<Plan[]>(FALLBACK_PLANS);

  useEffect(() => {
    let mounted = true;

    (async () => {
      try {
        const res = await fetch('/api/packages');
        if (!res.ok) return;

        const data = await res.json();
        if (!data?.success || !Array.isArray(data.packages) || data.packages.length === 0) return;

        const candidatePackages = data.packages.filter(
          (pkg: { target_audience?: string }) =>
            pkg.target_audience === 'individual' || pkg.target_audience === 'both'
        );
        if (candidatePackages.length === 0) return;

        const mapped: Plan[] = candidatePackages.map((pkg: Record<string, unknown>) => {
          const priceNum = Number(pkg.price ?? pkg.monthlyPrice ?? 0);
          const creditsNum = Number(pkg.credits) || 0;
          const rounds = Number(pkg.included_interviews) || 1;
          const name = String(pkg.name || 'Practice Plan');
          const nameLower = name.toLowerCase();
          const isPopular = Boolean(pkg.popular) || nameLower.includes('popular');
          const packRef = String(pkg.id || pkg.package_id || `pack_${priceNum}`);
          const features = Array.isArray(pkg.features) ? (pkg.features as string[]) : [];

          return {
            name,
            price: priceNum === 0 ? '₹0' : `₹${priceNum.toLocaleString('en-IN')}`,
            credits:
              creditsNum > 0
                ? `${creditsNum.toLocaleString('en-IN')} Credits`
                : `${rounds} Mock Round${rounds > 1 ? 's' : ''}`,
            note:
              String(pkg.description || '') ||
              (priceNum === 0 ? 'Free full technical screening round' : 'AI mock interview practice pack'),
            items:
              features.length > 0
                ? features
                : [
                    `${rounds} Full AI Technical Mock Round${rounds > 1 ? 's' : ''}`,
                    'Live Coding & Spoken Voice Analysis',
                    'Instant Scorecard & Feedback',
                  ],
            popular: isPopular,
            cta:
              priceNum === 0
                ? 'Start Free Trial'
                : creditsNum > 0
                  ? `Get ${creditsNum.toLocaleString('en-IN')} Credits`
                  : `Buy Pack (₹${priceNum.toLocaleString('en-IN')})`,
            href: priceNum === 0 ? '/register' : `/candidate/wallet?pack=${encodeURIComponent(packRef)}`,
            periodLabel:
              priceNum === 0
                ? ''
                : pkg.billing_period === 'monthly'
                  ? '/ month'
                  : pkg.billing_period === 'yearly'
                    ? '/ year'
                    : 'one-time',
          };
        });

        if (mounted) setPlans(mapped);
      } catch {
        // Keep the static fallback above. A pricing fetch failure must not
        // block or break the marketing page.
      }
    })();

    return () => {
      mounted = false;
    };
  }, []);

  return (
    <section id="pricing" className="border-b border-line bg-canvas py-10 sm:py-12">
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <div className="flex flex-col justify-between gap-4 md:flex-row md:items-end">
          <div>
            <span className="text-sm font-semibold text-accent-blue">Pricing</span>
            <h2 className="mt-2 text-3xl font-black text-ink sm:text-4xl">Simple, predictable plans</h2>
          </div>
          <p className="max-w-md text-sm text-ink-muted">
            Buy practice credits once. Starting is free and no card is required.{" "}
            <Link href="/pricing" className="font-semibold text-accent-blue underline underline-offset-2">
              Compare all plans
            </Link>
          </p>
        </div>

        <div className="-mx-4 mt-8 flex snap-x snap-mandatory gap-4 overflow-x-auto px-4 pb-2 sm:mx-0 sm:grid sm:grid-cols-2 sm:gap-5 sm:overflow-visible sm:px-0 sm:pb-0 xl:grid-cols-4">
          {plans.slice(0, 4).map((plan) => (
            <div
              key={plan.name}
              className={`relative flex min-w-[85%] snap-center flex-col justify-between rounded-xl border bg-surface p-5 sm:min-w-0 ${
                plan.popular ? 'border-accent-blue/60' : 'border-line'
              }`}
            >
              {plan.popular && (
                <span className="absolute -top-3 left-6 rounded-full bg-accent-blue px-3 py-1 text-[11px] font-bold text-on-brand">
                  Popular
                </span>
              )}

              <div>
                <div className="flex items-center justify-between gap-2">
                  <h3 className="text-lg font-bold text-ink">{plan.name}</h3>
                  <span className="rounded-md border border-line bg-surface-2 px-2 py-0.5 font-mono text-[11px] font-bold text-ink-muted">
                    {plan.credits}
                  </span>
                </div>
                <p className="mt-1 text-xs text-ink-muted">{plan.note}</p>
                <p className="mt-4 text-3xl font-black text-ink">
                  {plan.price}
                  {plan.price !== '₹0' && plan.periodLabel && (
                    <span className="text-xs font-medium text-ink-muted"> {plan.periodLabel}</span>
                  )}
                </p>

                <ul className="mt-5 space-y-2.5">
                  {plan.items.map((item) => (
                    <li key={item} className="flex items-start gap-2 text-xs text-ink-muted">
                      <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-accent-emerald" aria-hidden="true" />
                      <span>{item}</span>
                    </li>
                  ))}
                </ul>
              </div>

              <Link
                href={plan.href}
                className={`mt-6 block rounded-lg px-4 py-3 text-center text-xs font-bold transition-colors ${
                  plan.popular
                    ? 'bg-accent-blue text-on-brand hover:bg-accent-blue-hover'
                    : 'border border-line-strong bg-surface text-ink hover:bg-surface-2'
                }`}
              >
                {plan.cta}
              </Link>
            </div>
          ))}
        </div>

        {plans.length > 1 && (
          <p className="mt-2 text-center text-[11px] text-ink-faint sm:hidden">Swipe to compare all plans</p>
        )}

        <p className="mt-5 text-center text-xs text-ink-faint">
          Credits are consumed per interview minute. See the{' '}
          <Link href="/refund" className="text-accent-blue underline underline-offset-2 hover:text-accent-blue-hover">
            refund and cancellation policy
          </Link>
          .
        </p>
      </div>
    </section>
  );
}
