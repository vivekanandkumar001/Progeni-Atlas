'use client';

import React, { Suspense, useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useSearchParams } from 'next/navigation';
import { Brain, Search, X } from 'lucide-react';
import {
  Card,
  CardHeader,
  EmptyState,
  ErrorBanner,
  PageHeader,
  Pill,
  RefreshButton,
  StatSkeleton,
} from '@/components/super-admin/ui';
import { Skeleton } from '@/components/ui';
import { saFetch } from '@/lib/super-admin';

/* ------------------------------------------------------------------- types */

type AptitudeQuestionItem = {
  id: string;
  source: 'static' | 'generated' | 'family';
  section?: string | null;
  topic?: string | null;
  difficulty?: string | null;
  prompt?: string | null;
  options?: string[];
  correctIndex?: number | null;
  correctAnswer?: string | null;
  shortSolution?: string | null;
  detailedSolution?: string | null;
  explanation?: string | null;
  formula?: string | null;
  timeRecommendedSeconds?: number | null;
  tags?: string[];
  createdAt?: string | null;
  timesServed?: number;
};

type QuestionListResponse = {
  success: boolean;
  counts: { static: number; generated: number; families: number; all: number };
  total: number;
  page: number;
  limit: number;
  items: AptitudeQuestionItem[];
};

type SectionTarget = { section: string; count: number; families: number; target: number };

/* ---------------------------------------------------------------- constants */

const SECTIONS = ['Quantitative', 'Logical', 'Verbal', 'Data Interpretation', 'Abstract'];

const SOURCE_TONE: Record<string, 'cyan' | 'emerald' | 'violet'> = {
  static: 'cyan',
  generated: 'emerald',
  family: 'violet',
};

const PAGE_SIZE = 20;

function difficultyTone(difficulty?: string | null): 'rose' | 'amber' | 'emerald' {
  if (difficulty === 'hard') return 'rose';
  if (difficulty === 'easy') return 'emerald';
  return 'amber';
}

/* ------------------------------------------------------------ detail drawer */

function QuestionDetailDrawer({
  item,
  loading,
  message,
  onClose,
}: {
  item: AptitudeQuestionItem;
  loading?: boolean;
  message?: string | null;
  onClose: () => void;
}) {
  return (
    <div className="fixed inset-0 z-50 flex">
      <button
        type="button"
        aria-label="Close question details"
        onClick={onClose}
        className="flex-1 cursor-pointer bg-black/50"
      />
      <aside className="h-full w-full max-w-xl overflow-y-auto border-l border-line bg-surface p-6 shadow-2xl">
        <div className="flex items-start justify-between gap-3 border-b border-line pb-4">
          <div className="flex flex-wrap items-center gap-1.5">
            <Pill tone={SOURCE_TONE[item.source] ?? 'neutral'}>{item.source}</Pill>
            <Pill tone="neutral">{item.section ?? 'General'}</Pill>
            <Pill tone={difficultyTone(item.difficulty)}>{item.difficulty ?? 'medium'}</Pill>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close question details"
            className="cursor-pointer rounded-lg border border-line bg-surface-2 p-1.5 text-ink-muted transition-colors hover:text-ink"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="mt-4 space-y-4">
          {loading && <Skeleton className="h-20 w-full rounded-xl" />}
          {message && (
            <div className="rounded-xl border border-accent-amber/30 bg-accent-amber/10 p-3 text-xs text-accent-amber">
              {message}
            </div>
          )}

          {item.prompt ? (
            <div>
              <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Question</p>
              <p className="mt-1 whitespace-pre-line text-sm leading-relaxed text-ink">{item.prompt}</p>
            </div>
          ) : !loading ? (
            <div className="rounded-xl border border-line bg-inset p-3 text-xs text-ink-muted">
              {item.source === 'family'
                ? 'Parameterized family: a fresh question is generated at runtime from randomized parameters.'
                : 'Question text is unavailable for this item.'}
            </div>
          ) : null}

          {item.options && item.options.length > 0 ? (
            <div>
              <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Options</p>
              <div className="mt-1.5 space-y-1.5">
                {item.options.map((option, idx) => {
                  const isCorrect = idx === item.correctIndex;
                  return (
                    <div
                      key={idx}
                      className={`flex items-start gap-2 rounded-xl border px-3 py-2 text-xs ${
                        isCorrect
                          ? 'border-emerald-500/40 bg-emerald-500/10 text-ink'
                          : 'border-line bg-inset text-ink-muted'
                      }`}
                    >
                      <span className={`font-mono font-bold ${isCorrect ? 'text-accent-emerald' : 'text-ink-faint'}`}>
                        {String.fromCharCode(65 + idx)}.
                      </span>
                      <span className="flex-1">{option}</span>
                      {isCorrect && <span className="text-[10px] font-bold uppercase text-accent-emerald">correct</span>}
                    </div>
                  );
                })}
              </div>
            </div>
          ) : !loading ? (
            <div className="rounded-xl border border-line bg-inset p-3 text-xs text-ink-muted">
              Options are generated at runtime from this family&apos;s parameters.
            </div>
          ) : null}

          {item.correctAnswer && (
            <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/5 p-3">
              <p className="text-[10px] font-bold uppercase tracking-wider text-accent-emerald">Correct Answer</p>
              <p className="mt-1 text-sm font-semibold text-ink">{item.correctAnswer}</p>
            </div>
          )}

          {item.shortSolution && (
            <div className="rounded-xl border border-line bg-inset p-3">
              <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Short Solution</p>
              <p className="mt-1 whitespace-pre-line text-xs leading-relaxed text-ink-muted">{item.shortSolution}</p>
            </div>
          )}

          {(item.detailedSolution || item.explanation) && (
            <div className="rounded-xl border border-line bg-inset p-3">
              <p className="text-[10px] font-bold uppercase tracking-wider text-ink-faint">Detailed Solution</p>
              <p className="mt-1 whitespace-pre-line text-xs leading-relaxed text-ink-muted">
                {item.detailedSolution || item.explanation}
              </p>
            </div>
          )}

          {item.formula && (
            <div className="rounded-xl border border-accent-cyan/30 bg-accent-cyan/5 p-3">
              <p className="text-[10px] font-bold uppercase tracking-wider text-accent-cyan">Formula / Rule</p>
              <p className="mt-1 font-mono text-xs text-ink">{item.formula}</p>
            </div>
          )}

          <div className="grid grid-cols-2 gap-2 text-[11px]">
            <div className="rounded-lg bg-inset p-2.5">
              <p className="text-[9px] uppercase text-ink-faint">Item ID</p>
              <p className="mt-0.5 truncate font-mono text-ink" title={item.id}>{item.id}</p>
            </div>
            <div className="rounded-lg bg-inset p-2.5">
              <p className="text-[9px] uppercase text-ink-faint">Topic</p>
              <p className="mt-0.5 truncate text-ink" title={item.topic ?? ''}>{item.topic ?? '—'}</p>
            </div>
            <div className="rounded-lg bg-inset p-2.5">
              <p className="text-[9px] uppercase text-ink-faint">Recommended Time</p>
              <p className="mt-0.5 tabular-nums text-ink">{item.timeRecommendedSeconds ? `${item.timeRecommendedSeconds}s` : '—'}</p>
            </div>
            <div className="rounded-lg bg-inset p-2.5">
              <p className="text-[9px] uppercase text-ink-faint">Times Served</p>
              <p className="mt-0.5 tabular-nums text-ink">{item.timesServed ?? 0}×</p>
            </div>
          </div>
        </div>
      </aside>
    </div>
  );
}

/* ------------------------------------------------------------------ browser */

function QuestionsBrowser() {
  const searchParams = useSearchParams();
  const initialSection = searchParams.get('section') || 'all';

  const [section, setSection] = useState(SECTIONS.includes(initialSection) ? initialSection : 'all');
  const [source, setSource] = useState('all');
  const [difficulty, setDifficulty] = useState('all');
  const [search, setSearch] = useState('');
  const [appliedSearch, setAppliedSearch] = useState('');
  const [page, setPage] = useState(1);

  const [items, setItems] = useState<AptitudeQuestionItem[]>([]);
  const [counts, setCounts] = useState<QuestionListResponse['counts'] | null>(null);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [sectionTargets, setSectionTargets] = useState<SectionTarget[]>([]);
  const [selected, setSelected] = useState<AptitudeQuestionItem | null>(null);
  const [detailLoading, setDetailLoading] = useState(false);
  const [detailMessage, setDetailMessage] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const params = new URLSearchParams();
      params.set('page', String(page));
      params.set('limit', String(PAGE_SIZE));
      if (section !== 'all') params.set('section', section);
      if (source !== 'all') params.set('source', source);
      if (difficulty !== 'all') params.set('difficulty', difficulty);
      if (appliedSearch.trim()) params.set('q', appliedSearch.trim());
      const body = await saFetch<QuestionListResponse>(
        `/api/super-admin/aptitude/questions?${params.toString()}`
      );
      setItems(body.items ?? []);
      setCounts(body.counts ?? null);
      setTotal(body.total ?? 0);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Unable to load questions.');
    } finally {
      setLoading(false);
    }
  }, [page, section, source, difficulty, appliedSearch]);

  const loadTargets = useCallback(async () => {
    try {
      const body = await saFetch<{ success: boolean; bank?: { sectionTargets?: SectionTarget[] } }>(
        '/api/super-admin/aptitude/bank-stats'
      );
      setSectionTargets(body.bank?.sectionTargets ?? []);
    } catch {
      setSectionTargets([]);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  useEffect(() => {
    void loadTargets();
  }, [loadTargets]);

  const openDetail = useCallback(async (item: AptitudeQuestionItem) => {
    setSelected(item);
    setDetailLoading(true);
    setDetailMessage(null);
    try {
      const body = await saFetch<{ success: boolean; item: AptitudeQuestionItem }>(
        `/api/super-admin/aptitude/questions/${encodeURIComponent(item.id)}`
      );
      if (body.item) setSelected({ ...body.item, timesServed: item.timesServed });
    } catch {
      setDetailMessage(
        'Question text is not available for this item (runtime-generated family variant or retired item).'
      );
    } finally {
      setDetailLoading(false);
    }
  }, []);

  const activeTarget = useMemo(
    () => sectionTargets.find((target) => target.section === section) ?? null,
    [sectionTargets, section]
  );
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));

  const selectClass =
    'cursor-pointer rounded-xl border border-line bg-inset px-3 py-2 text-xs font-semibold text-ink outline-none transition-colors hover:border-line-strong';

  return (
    <div className="space-y-6">
      <PageHeader
        title="Aptitude Question Library"
        description="Browse every question by section: options, correct answer, short solution and detailed solution."
        actions={
          <div className="flex items-center gap-2">
            <Link
              href="/super-admin/aptitude"
              className="inline-flex items-center gap-1.5 rounded-xl border border-line bg-surface-2 px-3 py-2 text-xs font-semibold text-ink transition-colors hover:bg-surface-3"
            >
              ← Overview
            </Link>
            <RefreshButton onClick={load} loading={loading} label="Refresh questions" />
          </div>
        }
      />

      {error && <ErrorBanner message={error} />}

      {/* Section tabs */}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => { setSection('all'); setPage(1); }}
          className={`cursor-pointer rounded-xl border px-3 py-1.5 text-xs font-semibold transition-colors ${
            section === 'all'
              ? 'border-cyan-500/40 bg-cyan-500/10 text-accent-cyan'
              : 'border-line bg-surface-2 text-ink-muted hover:text-ink'
          }`}
        >
          All sections {counts ? <span className="tabular-nums text-ink-faint">· {counts.all}</span> : null}
        </button>
        {SECTIONS.map((name) => {
          const target = sectionTargets.find((row) => row.section === name);
          return (
            <button
              key={name}
              type="button"
              onClick={() => { setSection(name); setPage(1); }}
              className={`cursor-pointer rounded-xl border px-3 py-1.5 text-xs font-semibold transition-colors ${
                section === name
                  ? 'border-cyan-500/40 bg-cyan-500/10 text-accent-cyan'
                  : 'border-line bg-surface-2 text-ink-muted hover:text-ink'
              }`}
            >
              {name} {target ? <span className="tabular-nums text-ink-faint">· {target.count}</span> : null}
            </button>
          );
        })}
      </div>

      {/* Section coverage */}
      {activeTarget && (
        <Card className="p-5">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <p className="font-bold text-ink">{activeTarget.section} coverage</p>
            <p className="tabular-nums text-ink-muted">
              {activeTarget.count}/{activeTarget.target} items · {activeTarget.families} parameterized families
            </p>
          </div>
          <div className="mt-2 h-2 overflow-hidden rounded-full bg-inset">
            <div
              className={`h-full rounded-full transition-all duration-500 ${
                activeTarget.count >= activeTarget.target
                  ? 'bg-accent-emerald'
                  : 'bg-gradient-to-r from-cyan-500 to-indigo-500'
              }`}
              style={{ width: `${Math.min(100, (activeTarget.count / Math.max(1, activeTarget.target)) * 100)}%` }}
            />
          </div>
        </Card>
      )}

      {/* Summary + filters */}
      <Card className="p-6">
        <CardHeader
          title="Questions"
          subtitle="Filter, search and open any item for its full solution"
          icon={Brain}
          action={
            counts ? (
              <div className="flex flex-wrap gap-1.5">
                <Pill tone="neutral">{counts.all} total</Pill>
                <Pill tone="cyan">{counts.static} static</Pill>
                <Pill tone="emerald">{counts.generated} LLM</Pill>
                <Pill tone="violet">{counts.families} families</Pill>
              </div>
            ) : null
          }
        />

        <div className="mt-4 flex flex-wrap items-center gap-2">
          <select value={source} onChange={(e) => { setSource(e.target.value); setPage(1); }} aria-label="Filter by source" className={selectClass}>
            <option value="all">All sources</option>
            <option value="generated">LLM bank</option>
            <option value="static">Static seed</option>
            <option value="families">Families</option>
          </select>
          <select value={difficulty} onChange={(e) => { setDifficulty(e.target.value); setPage(1); }} aria-label="Filter by difficulty" className={selectClass}>
            <option value="all">All difficulties</option>
            <option value="easy">Easy</option>
            <option value="medium">Medium</option>
            <option value="hard">Hard</option>
          </select>
          <div className="flex min-w-[220px] flex-1 items-center gap-2 rounded-xl border border-line bg-inset px-3 py-1.5">
            <Search className="h-3.5 w-3.5 shrink-0 text-ink-faint" />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') { setAppliedSearch(search); setPage(1); }
              }}
              placeholder="Search prompt, topic or answer… (Enter)"
              aria-label="Search questions"
              className="w-full bg-transparent text-xs text-ink outline-none placeholder:text-ink-faint"
            />
            {search && (
              <button
                type="button"
                onClick={() => { setSearch(''); setAppliedSearch(''); setPage(1); }}
                aria-label="Clear search"
                className="cursor-pointer text-ink-faint hover:text-ink"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            )}
          </div>
        </div>

        <div className="mt-4 divide-y divide-line/60">
          {loading && items.length === 0 ? (
            <div className="space-y-2 py-4">
              <Skeleton className="h-16 w-full rounded-xl" />
              <Skeleton className="h-16 w-full rounded-xl" />
              <Skeleton className="h-16 w-full rounded-xl" />
            </div>
          ) : items.length === 0 ? (
            <EmptyState
              title="No questions match these filters"
              hint="Try a different section, difficulty, source or search term."
              icon={Brain}
            />
          ) : (
            items.map((item) => (
              <button
                key={`${item.source}-${item.id}`}
                type="button"
                onClick={() => openDetail(item)}
                className="flex w-full cursor-pointer items-start gap-3 py-3 text-left transition-colors hover:bg-surface-2/60"
              >
                <div className="flex flex-1 flex-col gap-1.5">
                  <div className="flex flex-wrap items-center gap-1.5">
                    <Pill tone={SOURCE_TONE[item.source] ?? 'neutral'}>{item.source}</Pill>
                    <Pill tone="neutral">{item.section ?? 'General'}</Pill>
                    <Pill tone={difficultyTone(item.difficulty)}>{item.difficulty ?? 'medium'}</Pill>
                    <span className="font-mono text-[10px] text-ink-faint">{item.id}</span>
                  </div>
                  <p className="line-clamp-2 text-xs text-ink-muted">
                    {item.prompt || `${item.topic} — parameterized family (item generated at runtime)`}
                  </p>
                </div>
                <div className="shrink-0 text-right">
                  <p className="text-[10px] font-mono uppercase text-ink-faint">served</p>
                  <p className="text-sm font-black tabular-nums text-ink">{item.timesServed ?? 0}×</p>
                </div>
              </button>
            ))
          )}
        </div>

        <div className="mt-4 flex items-center justify-between border-t border-line pt-4">
          <p className="text-[11px] text-ink-muted">{total} matching · page {page} of {totalPages}</p>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              disabled={page <= 1 || loading}
              aria-label="Previous page"
              className="cursor-pointer rounded-lg border border-line bg-surface-2 px-2.5 py-1.5 text-[11px] font-semibold text-ink transition-colors hover:bg-surface-3 disabled:cursor-not-allowed disabled:opacity-40"
            >
              Prev
            </button>
            <button
              type="button"
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              disabled={page >= totalPages || loading}
              aria-label="Next page"
              className="cursor-pointer rounded-lg border border-line bg-surface-2 px-2.5 py-1.5 text-[11px] font-semibold text-ink transition-colors hover:bg-surface-3 disabled:cursor-not-allowed disabled:opacity-40"
            >
              Next
            </button>
          </div>
        </div>
      </Card>

      {selected && (
        <QuestionDetailDrawer
          item={selected}
          loading={detailLoading}
          message={detailMessage}
          onClose={() => setSelected(null)}
        />
      )}
    </div>
  );
}

export default function AptitudeQuestionsPage() {
  return (
    <Suspense
      fallback={
        <div className="space-y-4">
          <StatSkeleton />
          <Skeleton className="h-64 w-full rounded-2xl" />
        </div>
      }
    >
      <QuestionsBrowser />
    </Suspense>
  );
}
