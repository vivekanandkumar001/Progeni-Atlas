'use client';

import React, { useMemo, useState } from 'react';
import Link from 'next/link';
import { ChevronDown, Search, X, MessageCircle, ArrowRight } from 'lucide-react';
import { FAQ_DATA, FAQ_CATEGORIES, type FaqCategory } from '@/lib/faq-data';

const CATEGORY_LABELS: Record<FaqCategory, string> = {
  Platform: 'Platform',
  Pricing: 'Pricing',
  Proctoring: 'Proctoring',
  Recruiters: 'For recruiters',
  Security: 'Security',
  Candidates: 'For candidates',
};

export const FaqSection: React.FC<{ compact?: boolean }> = ({ compact = false }) => {
  const [query, setQuery] = useState('');
  const [activeCategory, setActiveCategory] = useState<FaqCategory | 'All'>('All');
  const [showAll, setShowAll] = useState(false);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return FAQ_DATA.filter((item) => {
      if (activeCategory !== 'All' && item.category !== activeCategory) return false;
      if (!q) return true;
      return (
        item.question.toLowerCase().includes(q) ||
        item.answer.toLowerCase().includes(q) ||
        item.category.toLowerCase().includes(q)
      );
    });
  }, [query, activeCategory]);

  const visible = compact && !showAll ? filtered.slice(0, 6) : filtered;

  const counts = useMemo(() => {
    const map = new Map<FaqCategory, number>(FAQ_CATEGORIES.map((c) => [c, 0]));
    for (const item of FAQ_DATA) map.set(item.category, (map.get(item.category) ?? 0) + 1);
    return map;
  }, []);

  const clearFilters = () => {
    setQuery('');
    setActiveCategory('All');
  };

  return (
    <section
      id="faq"
      className="w-full scroll-mt-20 border-b border-line bg-surface-deep py-10 sm:py-12"
    >
      <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
        <div className={compact ? 'space-y-6' : 'grid gap-8 lg:grid-cols-12 lg:gap-10'}>
          {/* ─── Left rail — sticky context + contact ─── */}
          <div className={compact ? '' : 'lg:col-span-4'}>
            <div className={compact ? '' : 'lg:sticky lg:top-28 space-y-5'}>
              {compact ? (
                <div className="flex flex-col gap-3 md:flex-row md:items-end md:justify-between md:gap-8">
                  <div>
                    <span className="kicker">FAQ</span>
                    <h2 className="mt-2 text-3xl font-black tracking-tight text-ink sm:text-4xl">
                      Frequently asked questions
                    </h2>
                  </div>
                  <p className="max-w-md text-sm leading-relaxed text-ink-muted">
                    Answers on the platform, pricing, proctoring and data security. If your question isn’t here, talk
                    to us.
                  </p>
                </div>
              ) : (
                <>
                  <span className="kicker">FAQ</span>
                  <h2 className="text-3xl sm:text-4xl font-black text-ink tracking-tight leading-[1.1]">
                    Questions from hiring teams
                  </h2>
                  <p className="max-w-2xl text-sm text-ink-muted leading-relaxed">
                    Answers on the platform, pricing, proctoring, integrations and data security, written for hiring
                    teams. If your question isn’t here, talk to us.
                  </p>
                </>
              )}

              {/* Contact card */}
              {!compact && (
                <>
                  <div className="rounded-2xl border border-line bg-surface p-4 shadow-[0_1px_2px_rgba(15,23,42,0.05)]">
                    <div className="flex items-center gap-3">
                      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-accent-blue/10 text-accent-blue border border-accent-blue/30">
                        <MessageCircle className="h-5 w-5" />
                      </div>
                      <div className="min-w-0">
                        <p className="text-sm font-bold text-ink leading-tight">Still have questions?</p>
                        <p className="text-[11px] text-ink-faint font-mono mt-0.5">Solutions team</p>
                      </div>
                    </div>
                    <p className="mt-3 text-[11px] text-ink-muted leading-relaxed">
                      Custom rubrics, ATS webhooks, procurement and security reviews: we will walk you through it.
                    </p>
                    <Link
                      href="/contact"
                      className="mt-4 inline-flex w-full items-center justify-center gap-2 rounded-xl border border-line bg-surface px-4 py-2.5 text-xs font-bold text-ink hover:border-accent-blue/50 hover:text-accent-blue transition-all"
                    >
                      Talk to our solutions team
                      <ArrowRight className="h-3.5 w-3.5" />
                    </Link>
                  </div>

                  <p className="text-[10px] text-ink-faint font-mono leading-relaxed">
                    Questions last reviewed December 2026
                  </p>
                </>
              )}
            </div>
          </div>

          {/* ─── Right rail — search + categorized accordion ─── */}
          <div className={compact ? 'space-y-3' : 'lg:col-span-8 space-y-3'}>
            {!compact && (
              <>
                {/* Search */}
                <div className="group relative">
                  <Search className="pointer-events-none absolute left-4 top-1/2 h-4 w-4 -translate-y-1/2 text-ink-faint transition-colors group-focus-within:text-accent-blue" aria-hidden />
                  <input
                    type="text"
                    role="searchbox"
                    aria-label="Search frequently asked questions"
                    placeholder="Search answers, e.g. pricing, ATS, proctoring, GDPR"
                    value={query}
                    onChange={(e) => setQuery(e.target.value)}
                    className="h-12 w-full rounded-xl border border-line bg-surface pl-11 pr-12 text-sm text-ink placeholder:text-ink-faint outline-none transition-colors hover:border-line-strong focus:border-accent-blue"
                  />
                  {query && (
                    <button
                      type="button"
                      onClick={() => setQuery('')}
                      aria-label="Clear search"
                      className="absolute right-4 top-1/2 -translate-y-1/2 rounded-lg p-1 text-ink-faint hover:bg-surface-2 hover:text-ink transition-colors"
                    >
                      <X className="h-4 w-4" />
                    </button>
                  )}
                </div>

                {/* Category pills */}
                <div className="flex flex-wrap gap-2" role="group" aria-label="FAQ categories">
                  <button
                    type="button"
                    onClick={() => setActiveCategory('All')}
                    aria-pressed={activeCategory === 'All'}
                    className={`inline-flex min-h-11 items-center rounded-full border px-3.5 py-1 text-[11px] font-semibold transition-all cursor-pointer sm:min-h-8 ${
                      activeCategory === 'All'
                        ? 'border-accent-blue/50 bg-accent-blue/10 text-accent-blue'
                        : 'border-line bg-surface text-ink-muted hover:border-line-strong hover:text-ink'
                    }`}
                  >
                    All · {FAQ_DATA.length}
                  </button>
                  {FAQ_CATEGORIES.map((cat) => (
                    <button
                      key={cat}
                      type="button"
                      onClick={() => setActiveCategory(cat)}
                      aria-pressed={activeCategory === cat}
                      className={`inline-flex min-h-11 items-center rounded-full border px-3.5 py-1 text-[11px] font-semibold transition-all cursor-pointer sm:min-h-8 ${
                        activeCategory === cat
                          ? 'border-accent-blue/50 bg-accent-blue/10 text-accent-blue'
                          : 'border-line bg-surface text-ink-muted hover:border-line-strong hover:text-ink'
                      }`}
                    >
                      {CATEGORY_LABELS[cat]} · {counts.get(cat)}
                    </button>
                  ))}
                </div>
              </>
            )}

            {/* Answers */}
            <div className="space-y-3">
              {visible.map((item) => (
                <details
                  key={item.question}
                  className="group rounded-xl border border-line bg-surface overflow-hidden transition-all hover:border-line-strong open:border-accent-blue/40 open:shadow-[0_10px_28px_-12px_rgba(15,23,42,0.14)]"
                >
                  <summary className="flex cursor-pointer list-none items-start justify-between gap-5 px-4 py-3.5 sm:px-5 [&::-webkit-details-marker]:hidden">
                    <span className="min-w-0">
                      <span className="text-[11px] font-semibold text-accent-cyan">
                        {CATEGORY_LABELS[item.category]}
                      </span>
                      <span className="mt-1 block text-sm font-bold leading-snug text-ink">
                        {item.question}
                      </span>
                    </span>
                    <ChevronDown
                      className="mt-0.5 h-5 w-5 shrink-0 text-ink-faint transition-transform duration-300 group-open:rotate-180"
                      aria-hidden
                    />
                  </summary>
                  <div className="border-t border-line/50 px-4 pb-4 pt-3.5 text-sm leading-relaxed text-ink-muted sm:px-5">
                    {item.answer}
                  </div>
                </details>
              ))}

              {compact && filtered.length > 6 && (
                <button
                  type="button"
                  onClick={() => setShowAll((value) => !value)}
                  aria-expanded={showAll}
                  className="inline-flex min-h-11 w-full items-center justify-center gap-2 rounded-xl border border-line bg-surface px-4 py-2.5 text-xs font-bold text-ink transition-colors hover:border-line-strong hover:text-accent-blue"
                >
                  {showAll ? 'Show fewer questions' : `View all ${filtered.length} questions`}
                  <ChevronDown
                    className={`h-4 w-4 transition-transform ${showAll ? 'rotate-180' : ''}`}
                    aria-hidden
                  />
                </button>
              )}

              {/* Empty state */}
              {filtered.length === 0 && (
                <div className="rounded-2xl border border-dashed border-line-strong bg-surface p-10 text-center">
                  <Search className="mx-auto h-7 w-7 text-ink-faint" />
                  <p className="mt-3 text-sm font-bold text-ink">No answers match &ldquo;{query}&rdquo;</p>
                  <p className="mt-1 text-xs text-ink-muted">
                    Try a broader term, or ask our team directly.
                  </p>
                  <div className="mt-4 flex items-center justify-center gap-2">
                    <button
                      type="button"
                      onClick={clearFilters}
                      className="rounded-xl border border-line bg-surface px-4 py-2 text-xs font-bold text-ink hover:bg-inset transition-all"
                    >
                      Clear filters
                    </button>
                    <Link
                      href="/contact"
                      className="inline-flex items-center gap-1.5 rounded-xl bg-accent-blue px-4 py-2 text-xs font-bold text-on-brand hover:brightness-110 transition-all"
                    >
                      Ask us
                      <ArrowRight className="h-3.5 w-3.5" />
                    </Link>
                  </div>
                </div>
              )}
            </div>

            {/* Result counter */}
            {!compact && (
              <p className="text-[11px] font-mono text-ink-faint">
                Showing {filtered.length} of {FAQ_DATA.length} questions{activeCategory !== 'All' ? ` in ${CATEGORY_LABELS[activeCategory as FaqCategory]}` : ''}
                {query.trim() ? ` for “${query.trim()}”` : ''}
              </p>
            )}

            {compact && (
              <p className="text-xs text-ink-muted">
                Still have questions?{' '}
                <Link href="/contact" className="font-semibold text-accent-blue underline underline-offset-2">
                  Talk to our team
                </Link>.
              </p>
            )}
          </div>
        </div>
      </div>
    </section>
  );
};
