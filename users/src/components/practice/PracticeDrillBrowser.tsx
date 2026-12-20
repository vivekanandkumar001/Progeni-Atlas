'use client';

import React, { useCallback, useEffect, useMemo, useState } from 'react';
import Link from 'next/link';
import { useRouter } from 'next/navigation';
import { AlertTriangle } from 'lucide-react';
import { Skeleton } from '@/components/ui';

import {
  CandidatePracticeStats,
  DrillTurnEvaluation,
  PracticeCategory,
  PracticeDrillItem,
} from '@/types/practice';
import { apiFetch } from '@/lib/api';
import { PracticeHeroBanner } from '@/components/practice/PracticeHeroBanner';
import { PracticeFilterBar } from '@/components/practice/PracticeFilterBar';
import { PracticeDrillCard } from '@/components/practice/PracticeDrillCard';
import { PracticeHeaderStats } from '@/components/practice/PracticeHeaderStats';
import { LiveDrillSessionModal } from '@/components/practice/LiveDrillSessionModal';
import { BrandLogo } from '@/components/common/BrandLogo';

interface PracticeDrillsResponse {
  success: boolean;
  drills: PracticeDrillItem[];
  stats: CandidatePracticeStats;
  error?: string;
}

interface PracticeDrillBrowserProps {
  /** Drill id from `?drill=`, used to deep-link straight into a session. */
  initialDrillId?: string;
  /** Skill keyword from `?skill=`, pre-fills search and auto-launches best matching drill. */
  initialSkill?: string;
  /** When true, omits the duplicate standalone header */
  embedded?: boolean;
}

export function PracticeDrillBrowser({ initialDrillId, initialSkill, embedded = false }: PracticeDrillBrowserProps) {
  const router = useRouter();

  const [drills, setDrills] = useState<PracticeDrillItem[]>([]);
  const [stats, setStats] = useState<CandidatePracticeStats | null>(null);
  const [selectedCategory, setSelectedCategory] = useState<PracticeCategory>('ALL');
  const [selectedDifficulty, setSelectedDifficulty] = useState<string>('ALL');
  const [searchQuery, setSearchQuery] = useState<string>(() => initialSkill?.trim() ?? '');
  const [debouncedSearch, setDebouncedSearch] = useState<string>(() => initialSkill?.trim() ?? '');
  const [activeDrill, setActiveDrill] = useState<PracticeDrillItem | null>(null);
  const [isLoading, setIsLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [showEmptyStats, setShowEmptyStats] = useState(false);
  const [deepLinkConsumed, setDeepLinkConsumed] = useState(false);
  const [reloadToken, setReloadToken] = useState(0);
  const [walletBalance, setWalletBalance] = useState<number | null>(null);

  useEffect(() => {
    let isMounted = true;
    async function loadWallet() {
      try {
        const res = await apiFetch('/api/billing/wallet');
        if (res.ok) {
          const data = await res.json();
          if (isMounted && data.success && data.wallet) {
            const storedBalance = Number(data.wallet.availableCredits ?? 0);
            setWalletBalance(storedBalance <= 0 ? 0 : storedBalance);
          }
        }
      } catch (err) {
        console.error('[PracticeDrillBrowser] Wallet API error:', err);
        // Do not fabricate a balance on failure — the server enforces the
        // real balance at drill creation (402 INSUFFICIENT_CREDITS).
        setWalletBalance(null);
      }
    }
    void loadWallet();
    return () => {
      isMounted = false;
    };
  }, [reloadToken]);

  // Debounce so typing in the search box does not fire a request per keystroke.
  useEffect(() => {
    const timer = setTimeout(() => setDebouncedSearch(searchQuery), 250);
    return () => clearTimeout(timer);
  }, [searchQuery]);

  // Fetch. The effect body awaits before touching state, so results land in a
  // promise callback rather than cascading a render out of the effect itself.
  // The loading flag is raised by the event handlers below instead.
  useEffect(() => {
    let cancelled = false;

    const params = new URLSearchParams({
      category: selectedCategory,
      difficulty: selectedDifficulty,
      search: debouncedSearch,
    });

    (async () => {
      try {
        const res = await apiFetch(`/api/v1/practice/drills?${params.toString()}`);
        const data = (await res.json().catch(() => null)) as PracticeDrillsResponse | null;

        if (cancelled) return;

        if (!res.ok) {
          setLoadError(data?.error || `Could not load drills (HTTP ${res.status}).`);
          return;
        }
        if (!data?.drills) {
          setLoadError('The drills service returned an unexpected response.');
          return;
        }

        setDrills(data.drills);
        if (data.stats) {
          setStats(data.stats);
          setShowEmptyStats(data.stats.totalDrillsCompleted === 0);
        }
      } catch (err) {
        console.error('Failed to load practice drills:', err);
        if (!cancelled) {
          setLoadError('Could not reach the drills service. Check your connection and retry.');
        }
      } finally {
        if (!cancelled) setIsLoading(false);
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [selectedCategory, selectedDifficulty, debouncedSearch, reloadToken]);

  // Deep-link: /candidate/practice?drill=<id> opens that drill once the list
  // arrives. Adjusted during render (React's documented pattern for deriving
  // state from a prop) so this does not cost an extra commit.
  if (!deepLinkConsumed && initialDrillId && drills.length > 0) {
    setDeepLinkConsumed(true);
    const match = drills.find((d) => d.id === initialDrillId);
    if (match) {
      setActiveDrill(match);
    } else {
      console.warn(`Deep-linked drill "${initialDrillId}" is not in the current result set.`);
    }
  }

  // Deep-link: /candidate/practice?skill=<name> — auto-launch the best-matching
  // drill once the filtered list arrives. Prefer a recommended drill (personalized)
  // and fall back to the first search result. If wallet balance is known to be 0,
  // do not auto-open; the existing zero-balance guard blocks click-to-launch.
  if (!deepLinkConsumed && initialSkill && drills.length > 0) {
    setDeepLinkConsumed(true);
    const normalized = initialSkill.trim().toLowerCase();
    const match =
      drills.find((d) => d.recommendedReason !== undefined) ??
      drills.find((d) =>
        (d.coreSkillsTested ?? []).some((s) => s.toLowerCase().includes(normalized) || normalized.includes(s.toLowerCase()))
      ) ??
      drills[0];
    if (match) {
      if (walletBalance !== 0) {
        setActiveDrill(match);
      }
    }
  }

  // Strip the param once it has been acted on, so a refresh does not re-open it.
  useEffect(() => {
    if (deepLinkConsumed) router.replace('/candidate/practice', { scroll: false });
  }, [deepLinkConsumed, router]);

  const recommendedDrill = useMemo(
    () => drills.find((d) => d.recommendedReason !== undefined),
    [drills]
  );

  /** Re-run the fetch with the current filters (used after finalizing). */
  const refresh = useCallback(() => {
    setIsLoading(true);
    setLoadError(null);
    setReloadToken((n) => n + 1);
  }, []);

  const handleCategoryChange = useCallback((category: PracticeCategory) => {
    setIsLoading(true);
    setLoadError(null);
    setSelectedCategory(category);
  }, []);

  const handleDifficultyChange = useCallback((difficulty: string) => {
    setIsLoading(true);
    setLoadError(null);
    setSelectedDifficulty(difficulty);
  }, []);

  const handleSearchChange = useCallback((query: string) => {
    setIsLoading(true);
    setLoadError(null);
    setSearchQuery(query);
  }, []);

  const handleFinalizeSession = useCallback(
    async (drillId: string, turns: DrillTurnEvaluation[], durationSeconds: number) => {
      try {
        await apiFetch('/api/v1/practice/sessions/finalize', {
          method: 'POST',
          body: JSON.stringify({ drillId, turns, durationSeconds }),
        });
      } catch (err) {
        console.error('Failed to finalize practice session:', err);
      }
      // Best scores and aggregate stats changed; pull fresh numbers.
      refresh();
    },
    [refresh]
  );

  const isZeroBalance = walletBalance !== null && walletBalance <= 0;

  const handleStartDrillWithCheck = (drill: PracticeDrillItem) => {
    if (isZeroBalance) {
      setLoadError('Your wallet balance is 0 credits. You cannot launch a practice drill with zero balance. Please recharge your wallet.');
      return;
    }
    setActiveDrill(drill);
  };

  return (
    <div className={embedded ? 'text-ink font-sans pb-16' : 'min-h-screen bg-canvas text-ink font-sans pb-16'}>
      {!embedded && (
        <header className="sticky top-0 z-50 h-16 shrink-0 bg-header border-b border-line px-4 sm:px-8 flex items-center justify-between backdrop-blur-md">
          <div className="flex items-center gap-3">
            <BrandLogo href="/candidate/dashboard" />
            <span className="text-ink-faint hidden sm:inline">|</span>
            <span className="hidden sm:inline text-xs font-mono text-ink-muted">
              Practice
            </span>
          </div>

          <Link
            href="/candidate/dashboard"
            className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-surface hover:bg-surface-2 border border-line text-ink text-xs font-medium transition-colors"
          >
            <span>Dashboard</span>
          </Link>
        </header>
      )}

      <main className={embedded ? 'space-y-5' : 'max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6 space-y-5'}>
        {/* Zero Wallet Balance Alert */}
        {isZeroBalance && (
          <div className="flex items-start gap-3 rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-xs">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-accent-amber" />
            <div className="min-w-0 flex-1 space-y-1">
              <p className="text-sm font-semibold text-ink">Wallet balance is zero</p>
              <p className="text-ink-muted leading-relaxed">
                Recharge to start paid drills. Free demo interviews do not need credits.
              </p>
              <Link
                href="/candidate/wallet"
                className="inline-flex pt-1 font-semibold text-accent-blue hover:underline"
              >
                Recharge wallet
              </Link>
            </div>
          </div>
        )}

        {stats && !showEmptyStats && <PracticeHeaderStats stats={stats} />}

        {stats && showEmptyStats && (
          <p className="rounded-xl border border-line bg-surface p-4 text-xs text-ink-muted">
            No drills completed yet. Your scores, practice time and readiness will appear here after the first one.
          </p>
        )}

        <PracticeHeroBanner
          recommendedDrill={recommendedDrill}
          onLaunchWarmup={handleStartDrillWithCheck}
        />

        <PracticeFilterBar
          selectedCategory={selectedCategory}
          onSelectCategory={handleCategoryChange}
          selectedDifficulty={selectedDifficulty}
          onSelectDifficulty={handleDifficultyChange}
          searchQuery={searchQuery}
          onSearchChange={handleSearchChange}
          totalFilteredCount={drills.length}
        />

        <section className="space-y-3">
          <div className="flex items-baseline justify-between gap-3">
            <h2 className="kicker">Available drills</h2>
            <span className="text-xs text-ink-muted">Self-paced · instant feedback</span>
          </div>

          {loadError && (
            <div className="flex flex-col gap-3 rounded-xl border border-line bg-surface p-4 sm:flex-row sm:items-center sm:justify-between">
              <div className="flex items-start gap-3">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-accent-amber" />
                <div>
                  <p className="text-sm font-semibold text-ink">Could not load practice drills</p>
                  <p className="text-xs text-ink-muted">{loadError}</p>
                </div>
              </div>
              <button
                type="button"
                onClick={refresh}
                className="inline-flex shrink-0 items-center justify-center rounded-lg border border-line bg-surface px-3.5 py-2 text-xs font-medium text-ink transition-colors hover:bg-surface-2 cursor-pointer"
              >
                Retry
              </button>
            </div>
          )}

          {isLoading && drills.length === 0 && (
            <div
              className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3"
              role="status"
              aria-busy="true"
              aria-label="Loading practice drills"
            >
              {Array.from({ length: 6 }).map((_, i) => (
                <div key={i} className="space-y-3 rounded-xl border border-line bg-surface p-5">
                  <div className="flex items-center justify-between">
                    <Skeleton className="h-3 w-20" />
                    <Skeleton className="h-3 w-14" />
                  </div>
                  <Skeleton className="h-4 w-3/4" />
                  <Skeleton className="h-3 w-full" />
                  <Skeleton className="h-3 w-2/3" />
                  <div className="flex items-center justify-between border-t border-line pt-3">
                    <Skeleton className="h-3 w-20" />
                    <Skeleton className="h-7 w-16" />
                  </div>
                </div>
              ))}
            </div>
          )}

          {!loadError && !isLoading && drills.length === 0 && (
            <div className="rounded-xl border border-line bg-surface p-10 text-center">
              <p className="text-sm text-ink">No drills match these filters.</p>
              <p className="mt-1 text-xs text-ink-muted">Try another topic, level or search term.</p>
            </div>
          )}

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
            {drills.map((drill, idx) => (
              <PracticeDrillCard
                key={`${drill.id}-${idx}`}
                drill={drill}
                onStartDrill={handleStartDrillWithCheck}
              />
            ))}
          </div>
        </section>
      </main>

      {activeDrill && (
        <LiveDrillSessionModal
          key={activeDrill.id}
          drill={activeDrill}
          onClose={() => setActiveDrill(null)}
          onFinalizeSession={handleFinalizeSession}
        />
      )}
    </div>
  );
}
