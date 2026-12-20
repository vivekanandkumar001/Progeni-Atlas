'use client';

import React, { useState, useEffect, useRef, useCallback } from 'react';
import { useParams, useRouter } from 'next/navigation';
import Link from 'next/link';
import {
  Brain,
  Clock,
  ShieldAlert,
  ShieldCheck,
  CheckCircle2,
  Maximize2,
  Minimize2,
  Bookmark,
  RotateCcw,
  XCircle,
} from 'lucide-react';
import {
  fetchAptitudeSession,
  submitAptitudeAnswer,
  logAptitudeViolation,
  submitAptitudeTest,
  type AptitudeSessionData,
  type AptitudeQuestionPublic,
  type AptitudeAnswerRecord,
} from '@/lib/api';
import { Skeleton } from '@/components/ui';

export default function AptitudeTestArenaPage() {
  const params = useParams();
  const router = useRouter();
  const sessionId = Array.isArray(params.testId) ? params.testId[0] : (params.testId as string);

  const [session, setSession] = useState<AptitudeSessionData | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [terminal, setTerminal] = useState<{ status: 'terminated'; reason?: string } | null>(null);

  // Active question index (0-based)
  const [currentIndex, setCurrentIndex] = useState<number>(0);
  const [answers, setAnswers] = useState<Record<string, AptitudeAnswerRecord>>({});
  const [remainingSeconds, setRemainingSeconds] = useState<number>(1800);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [showSubmitModal, setShowSubmitModal] = useState<boolean>(false);

  // Anti-cheating state
  const [tabSwitchCount, setTabSwitchCount] = useState<number>(0);
  const [showViolationModal, setShowViolationModal] = useState<boolean>(false);
  const [violationMsg, setViolationMsg] = useState<string>('');
  const [isFullscreen, setIsFullscreen] = useState<boolean>(false);

  // Monotonic timer benchmark
  const targetEndTimeRef = useRef<number>(0);
  const questionStartTimeRef = useRef<number>(Date.now());
  const terminalRef = useRef<boolean>(false);
  const autoSubmitInFlightRef = useRef<boolean>(false);
  const lastViolationAtRef = useRef<number>(0);

  /** True once the server (or session fetch) declares this attempt terminated. */
  const markTerminated = useCallback((reason?: string) => {
    if (terminalRef.current) return;
    terminalRef.current = true;
    setTerminal({ status: 'terminated', reason });
    setShowViolationModal(false);
    setShowSubmitModal(false);
    if (typeof document !== 'undefined' && document.fullscreenElement) {
      document.exitFullscreen().catch(() => {});
    }
  }, []);

  // ---------------------------------------------------------------------------
  // 1. INITIAL SESSION DATA FETCH
  // ---------------------------------------------------------------------------
  useEffect(() => {
    if (!sessionId) return;
    async function initSession() {
      try {
        const data = await fetchAptitudeSession(sessionId);
        if (!data) throw new Error('Aptitude session not found or already completed.');
        if (data.status === 'completed') {
          router.replace(`/candidate/aptitude/test/${sessionId}/report`);
          return;
        }
        if (data.status === 'terminated') {
          // Do not start the timer or anti-cheat listeners for a dead attempt.
          markTerminated(data.terminatedReason ?? undefined);
          setLoading(false);
          return;
        }

        setSession(data);
        setAnswers(data.answers || {});

        const rem = data.remainingSeconds !== undefined ? data.remainingSeconds : data.durationSeconds;
        setRemainingSeconds(rem);
        targetEndTimeRef.current = performance.now() + rem * 1000;
        setLoading(false);
      } catch (err) {
        setError(err instanceof Error ? err.message : 'Failed to load test session');
        setLoading(false);
      }
    }
    void initSession();
  }, [sessionId, router, markTerminated]);

  // ---------------------------------------------------------------------------
  // 2. MONOTONIC CLOCK COUNTDOWN TICKER (PREVENTS SYSTEM CLOCK MANIPULATION)
  // ---------------------------------------------------------------------------
  const handleAutoSubmit = useCallback(async () => {
    if (isSubmitting || terminal || terminalRef.current || autoSubmitInFlightRef.current) return;
    autoSubmitInFlightRef.current = true;
    setIsSubmitting(true);
    try {
      await submitAptitudeTest(sessionId);
      router.replace(`/candidate/aptitude/test/${sessionId}/report`);
    } catch {
      router.replace(`/candidate/aptitude/test/${sessionId}/report`);
    }
  }, [isSubmitting, terminal, sessionId, router]);

  useEffect(() => {
    if (loading || !session || terminal) return;

    const timer = setInterval(() => {
      const remainingMs = Math.max(0, targetEndTimeRef.current - performance.now());
      const secs = Math.ceil(remainingMs / 1000);
      setRemainingSeconds(secs);

      if (remainingMs <= 0) {
        clearInterval(timer);
        void handleAutoSubmit();
      }
    }, 1000);

    return () => clearInterval(timer);
  }, [loading, session, terminal, handleAutoSubmit]);

  // ---------------------------------------------------------------------------
  // 2b. LIGHTWEIGHT STATE POLL — server remains the source of truth for status
  // ---------------------------------------------------------------------------
  useEffect(() => {
    if (loading || !session || terminal || !sessionId) return;

    const poll = setInterval(async () => {
      if (terminalRef.current) return;
      const data = await fetchAptitudeSession(sessionId);
      if (!data) return;
      if (data.status === 'completed') {
        router.replace(`/candidate/aptitude/test/${sessionId}/report`);
        return;
      }
      if (data.status === 'terminated') {
        markTerminated(data.terminatedReason ?? undefined);
        return;
      }
      if (typeof data.remainingSeconds === 'number') {
        setRemainingSeconds(data.remainingSeconds);
        targetEndTimeRef.current = performance.now() + data.remainingSeconds * 1000;
      }
    }, 30_000);

    return () => clearInterval(poll);
  }, [loading, session, terminal, sessionId, router, markTerminated]);

  // ---------------------------------------------------------------------------
  // 3. REVERSE-ENGINEERED ANTI-CHEATING LISTENERS
  // ---------------------------------------------------------------------------
  useEffect(() => {
    if (loading || !session || terminal) return;

    const templateLimits = session.template?.violationLimits;

    const warningLabel = (type: 'TAB_SWITCH' | 'FULLSCREEN_EXIT' | 'DEVTOOLS_OPENED') => {
      if (type === 'TAB_SWITCH') return 'Tab switch detected';
      if (type === 'FULLSCREEN_EXIT') return 'Fullscreen exit detected';
      return 'Developer tools detected';
    };

    // Single reporter for every integrity signal. Server response is authoritative
    // for counts, limits and termination; a short debounce stops the browser from
    // double-counting one action (visibilitychange + window blur fire together).
    const reportViolation = async (
      type: 'TAB_SWITCH' | 'FULLSCREEN_EXIT' | 'DEVTOOLS_OPENED' | 'COPY_PASTE',
      details: string
    ) => {
      if (terminalRef.current) return;
      const now = Date.now();
      if (now - lastViolationAtRef.current < 800) return;
      lastViolationAtRef.current = now;

      const result = await logAptitudeViolation(sessionId, type, details);
      if (terminalRef.current) return;

      if (typeof result.totalTabSwitches === 'number') {
        setTabSwitchCount(result.totalTabSwitches);
      }

      if (result.isTerminated || result.status === 'terminated') {
        markTerminated();
        return;
      }

      if (type === 'COPY_PASTE') {
        setViolationMsg('Copy, cut, paste and context-menu actions are not allowed during the assessment.');
        setShowViolationModal(true);
        return;
      }

      const key = type === 'TAB_SWITCH'
        ? 'tabSwitch'
        : type === 'FULLSCREEN_EXIT'
          ? 'fullscreenExit'
          : 'devtools';
      const limit = result.limits?.[key] ?? templateLimits?.[key];
      const remaining = result.remaining?.[key];
      const used = typeof limit === 'number' && typeof remaining === 'number'
        ? Math.max(0, limit - remaining)
        : undefined;

      setViolationMsg(
        used !== undefined && limit !== undefined
          ? `${warningLabel(type)} — ${used} of ${limit} warnings used.`
          : `${warningLabel(type)}.`
      );
      setShowViolationModal(true);
    };

    // A. Page Visibility & Tab Switch detection
    const handleVisibilityChange = () => {
      if (document.hidden) {
        void reportViolation('TAB_SWITCH', 'Switched away from the assessment tab.');
      }
    };

    // B. Window Blur detection (Alt+Tab or external app click)
    const handleWindowBlur = () => {
      void reportViolation('TAB_SWITCH', 'Window lost focus.');
    };

    // C. Fullscreen Exit detection
    const handleFullscreenChange = () => {
      const inFull = Boolean(document.fullscreenElement);
      setIsFullscreen(inFull);
      if (!inFull) {
        void reportViolation('FULLSCREEN_EXIT', 'Exited fullscreen mode.');
      }
    };

    // D. Context Menu & Copy-Paste prevention
    const blockAction = (e: Event) => {
      e.preventDefault();
      void reportViolation('COPY_PASTE', 'Attempted clipboard or context menu action.');
    };

    document.addEventListener('visibilitychange', handleVisibilityChange);
    window.addEventListener('blur', handleWindowBlur);
    document.addEventListener('fullscreenchange', handleFullscreenChange);
    document.addEventListener('contextmenu', blockAction);
    document.addEventListener('copy', blockAction);
    document.addEventListener('cut', blockAction);
    document.addEventListener('paste', blockAction);

    return () => {
      document.removeEventListener('visibilitychange', handleVisibilityChange);
      window.removeEventListener('blur', handleWindowBlur);
      document.removeEventListener('fullscreenchange', handleFullscreenChange);
      document.removeEventListener('contextmenu', blockAction);
      document.removeEventListener('copy', blockAction);
      document.removeEventListener('cut', blockAction);
      document.removeEventListener('paste', blockAction);
    };
  }, [loading, session, terminal, sessionId, markTerminated]);

  const toggleFullscreen = () => {
    if (!document.fullscreenElement) {
      document.documentElement.requestFullscreen().catch(() => {});
    } else {
      document.exitFullscreen().catch(() => {});
    }
  };

  // ---------------------------------------------------------------------------
  // 4. QUESTION NAVIGATION & ANSWER SUBMISSION
  // ---------------------------------------------------------------------------
  const questions = session?.questions || [];
  const currentQuestion: AptitudeQuestionPublic | undefined = questions[currentIndex];
  const currentAnswer = currentQuestion ? answers[currentQuestion.id] : undefined;
  const selectedOptionIndex = currentAnswer?.selectedOptionIndex ?? null;

  const handleSelectOption = (idx: number) => {
    if (terminal || terminalRef.current || !currentQuestion) return;
    const now = Date.now();
    const timeSpent = (now - questionStartTimeRef.current) / 1000;

    const newRecord: AptitudeAnswerRecord = {
      selectedOptionIndex: idx,
      isMarkedForReview: currentAnswer?.isMarkedForReview || false,
      timeSpentSeconds: (currentAnswer?.timeSpentSeconds || 0) + timeSpent,
    };

    setAnswers((prev) => ({ ...prev, [currentQuestion.id]: newRecord }));
    questionStartTimeRef.current = Date.now();

    // Sync answer to server immediately (Zero-Leak)
    void submitAptitudeAnswer(
      sessionId,
      currentQuestion.id,
      idx,
      newRecord.isMarkedForReview,
      newRecord.timeSpentSeconds
    );
  };

  const handleClearResponse = () => {
    if (terminal || terminalRef.current || !currentQuestion) return;
    const newRecord: AptitudeAnswerRecord = {
      selectedOptionIndex: null,
      isMarkedForReview: currentAnswer?.isMarkedForReview || false,
      timeSpentSeconds: currentAnswer?.timeSpentSeconds || 0,
    };
    setAnswers((prev) => ({ ...prev, [currentQuestion.id]: newRecord }));
    void submitAptitudeAnswer(sessionId, currentQuestion.id, null, newRecord.isMarkedForReview, newRecord.timeSpentSeconds);
  };

  const handleToggleMarkReview = () => {
    if (terminal || terminalRef.current || !currentQuestion) return;
    const isMarked = !(currentAnswer?.isMarkedForReview || false);
    const newRecord: AptitudeAnswerRecord = {
      selectedOptionIndex: selectedOptionIndex,
      isMarkedForReview: isMarked,
      timeSpentSeconds: currentAnswer?.timeSpentSeconds || 0,
    };
    setAnswers((prev) => ({ ...prev, [currentQuestion.id]: newRecord }));
    void submitAptitudeAnswer(sessionId, currentQuestion.id, selectedOptionIndex, isMarked, newRecord.timeSpentSeconds);
  };

  const handleNext = () => {
    if (terminal || terminalRef.current) return;
    if (currentIndex < questions.length - 1) {
      setCurrentIndex((prev) => prev + 1);
      questionStartTimeRef.current = Date.now();
    }
  };

  const handlePrev = () => {
    if (terminal || terminalRef.current) return;
    if (currentIndex > 0) {
      setCurrentIndex((prev) => prev - 1);
      questionStartTimeRef.current = Date.now();
    }
  };

  const handleConfirmSubmit = async () => {
    if (terminal || terminalRef.current) return;
    setShowSubmitModal(false);
    setIsSubmitting(true);
    try {
      await submitAptitudeTest(sessionId);
      router.replace(`/candidate/aptitude/test/${sessionId}/report`);
    } catch {
      router.replace(`/candidate/aptitude/test/${sessionId}/report`);
    }
  };

  // Format MM:SS
  const mins = Math.floor(remainingSeconds / 60);
  const secs = remainingSeconds % 60;
  const timeFormatted = `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
  const isTimeCritical = remainingSeconds <= 120; // < 2 mins
  const tabSwitchLimit = session?.template?.violationLimits?.tabSwitch ?? 5;

  // Palette status calculator
  const answeredCount = Object.values(answers).filter((a) => a.selectedOptionIndex !== null && a.selectedOptionIndex !== undefined).length;
  const reviewCount = Object.values(answers).filter((a) => a.isMarkedForReview).length;

  if (loading) {
    return (
      <div className="min-h-screen bg-canvas text-ink" role="status" aria-busy="true" aria-label="Loading assessment arena">
        <div className="h-16 border-b border-line bg-surface px-4 sm:px-6 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <Skeleton className="h-8 w-8 rounded-xl" />
            <Skeleton className="h-4 w-44" />
          </div>
          <div className="flex items-center gap-3">
            <Skeleton className="h-8 w-24 rounded-xl" />
            <Skeleton className="h-8 w-28 rounded-xl" />
          </div>
        </div>
        <div className="max-w-7xl mx-auto px-4 sm:px-6 py-8 grid grid-cols-1 lg:grid-cols-12 gap-6">
          <div className="lg:col-span-8 rounded-2xl border border-line bg-surface p-6 space-y-5">
            <div className="flex items-center justify-between">
              <Skeleton className="h-5 w-32 rounded-full" />
              <Skeleton className="h-5 w-24 rounded-full" />
            </div>
            <div className="space-y-2.5">
              <Skeleton className="h-5 w-full" />
              <Skeleton className="h-5 w-5/6" />
              <Skeleton className="h-5 w-2/3" />
            </div>
            <div className="space-y-3 pt-2">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-14 w-full rounded-xl" />
              ))}
            </div>
          </div>
          <div className="lg:col-span-4 rounded-2xl border border-line bg-surface p-5 space-y-4">
            <Skeleton className="h-4 w-32" />
            <div className="grid grid-cols-5 gap-2">
              {Array.from({ length: 15 }).map((_, i) => (
                <Skeleton key={i} className="h-10 w-full rounded-lg" />
              ))}
            </div>
          </div>
        </div>
      </div>
    );
  }

  if (terminal) {
    return (
      <div className="min-h-screen bg-canvas flex flex-col items-center justify-center p-6 text-ink text-center space-y-5">
        <div className="p-4 rounded-2xl bg-rose-500/10 border border-rose-500/30 text-accent-rose">
          <ShieldAlert className="w-12 h-12 mx-auto" />
        </div>
        <div className="space-y-2 max-w-md">
          <h2 className="text-xl sm:text-2xl font-bold text-ink">Assessment terminated</h2>
          <p className="text-sm text-ink-muted">
            {terminal.reason || 'Repeated integrity violations'}
          </p>
          <p className="text-xs text-ink-faint">
            No scorecard will be issued for this attempt.
          </p>
        </div>
        <Link
          href="/candidate/aptitude"
          className="inline-flex items-center gap-2 px-5 py-2.5 rounded-xl bg-accent-cyan hover:bg-accent-cyan/90 text-white text-sm font-semibold transition"
        >
          Return to Aptitude Hub
        </Link>
      </div>
    );
  }

  if (error || !currentQuestion) {
    return (
      <div className="min-h-screen bg-canvas flex flex-col items-center justify-center p-6 text-ink text-center space-y-4">
        <XCircle className="w-12 h-12 text-accent-rose" />
        <h2 className="text-xl font-bold text-ink">Unable to Load Test Session</h2>
        <p className="text-sm text-ink-muted max-w-md">{error || 'Session is unavailable.'}</p>
        <button
          onClick={() => router.push('/candidate/aptitude')}
          className="px-6 py-2.5 rounded-xl bg-surface border border-line text-sm font-semibold text-ink hover:bg-surface-2 transition-colors cursor-pointer"
        >
          Return to Aptitude Hub
        </button>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-canvas text-ink flex flex-col font-sans select-none">
      {/* -------------------------------------------------------------------- */}
      {/* 1. TOP SECURE EXAM HEADER (FULLSCREEN & MONOTONIC CLOCK BAR)        */}
      {/* -------------------------------------------------------------------- */}
      <header className="h-14 sm:h-16 px-4 sm:px-6 bg-surface/90 border-b border-line flex items-center justify-between shrink-0 sticky top-0 z-40">
        <div className="flex items-center gap-3">
          <div className="p-1.5 rounded-lg bg-accent-cyan/10 border border-accent-cyan/30 text-accent-cyan">
            <Brain className="w-5 h-5" />
          </div>
          <div>
            <h1 className="text-xs sm:text-sm font-bold text-ink tracking-tight truncate max-w-[200px] sm:max-w-xs">
              {session?.template?.title || session?.templateTitle || 'Aptitude Assessment'}
            </h1>
            <p className="text-[10px] text-accent-cyan font-mono">
              Section: {currentQuestion.section} • {currentQuestion.topic}
            </p>
          </div>
        </div>

        {/* Center / Right: Live Countdown Timer & Anti-Cheat Status */}
        <div className="flex items-center gap-2 sm:gap-4">
          <div
            className={`flex items-center gap-1.5 px-3 py-1.5 rounded-xl font-mono font-bold text-xs sm:text-sm tracking-wider border ${
              isTimeCritical
                ? 'bg-accent-rose/10 border-accent-rose/50 text-accent-rose animate-pulse'
                : 'bg-inset border-line text-accent-cyan'
            }`}
          >
            <Clock className="w-4 h-4" />
            <span>{timeFormatted}</span>
          </div>

          <button
            type="button"
            onClick={toggleFullscreen}
            title={isFullscreen ? 'Exit Fullscreen' : 'Enter Fullscreen'}
            className="p-2 rounded-xl bg-surface-2 hover:bg-surface-3 border border-line text-ink-muted hover:text-ink transition-colors cursor-pointer"
          >
            {isFullscreen ? <Minimize2 className="w-4 h-4" /> : <Maximize2 className="w-4 h-4" />}
          </button>

          <button
            type="button"
            onClick={() => setShowSubmitModal(true)}
            className="px-3.5 py-1.5 rounded-xl bg-gradient-to-r from-emerald-500 to-teal-600 hover:from-emerald-400 hover:to-teal-500 text-white font-bold text-xs sm:text-sm transition-all active:scale-95 cursor-pointer"
          >
            Submit Test
          </button>
        </div>
      </header>

      {/* -------------------------------------------------------------------- */}
      {/* 2. MAIN SPLIT ARENA: QUESTION AREA & QUESTION PALETTE               */}
      {/* -------------------------------------------------------------------- */}
      <div className="flex-1 flex flex-col lg:flex-row overflow-hidden">
        {/* LEFT COLUMN: ACTIVE QUESTION CARD & ACTIONS */}
        <main className="flex-1 p-4 sm:p-6 lg:p-8 flex flex-col justify-between overflow-y-auto max-w-4xl mx-auto w-full">
          <div className="space-y-6">
            {/* Question Header Pill Info */}
            <div className="flex items-center justify-between border-b border-line pb-3">
              <div className="flex items-center gap-2">
                <span className="px-3 py-1 rounded-full bg-accent-cyan/10 border border-accent-cyan/30 text-accent-cyan font-bold text-xs">
                  Question {currentIndex + 1} of {questions.length}
                </span>
                <span className="px-2.5 py-0.5 rounded-full bg-surface-2 border border-line text-[11px] font-mono text-ink-muted uppercase">
                  {currentQuestion.difficulty}
                </span>
              </div>
              <div className="text-xs text-ink-muted">
                Recommended: <strong className="text-ink">{currentQuestion.timeRecommendedSeconds}s</strong>
              </div>
            </div>

            {/* Question Prompt */}
            <div className="text-sm sm:text-base font-medium text-ink leading-relaxed whitespace-pre-line bg-surface p-5 rounded-2xl border border-line shadow-xs">
              {currentQuestion.prompt}
            </div>

            {/* 4 Interactive Options */}
            <div className="space-y-3 pt-2">
              {currentQuestion.options.map((opt, oIdx) => {
                const isSelected = selectedOptionIndex === oIdx;
                const letter = String.fromCharCode(65 + oIdx); // A, B, C, D
                return (
                  <div
                    key={oIdx}
                    onClick={() => handleSelectOption(oIdx)}
                    role="radio"
                    aria-checked={isSelected}
                    tabIndex={0}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter' || e.key === ' ') {
                        e.preventDefault();
                        handleSelectOption(oIdx);
                      }
                    }}
                    className={`px-4 py-3 rounded-xl border cursor-pointer transition-all flex items-center gap-3.5 select-none ${
                      isSelected
                        ? 'bg-cyan-500/15 border-cyan-500 ring-1 ring-cyan-500/40'
                        : 'bg-cyan-500/[0.04] border-cyan-500/20 hover:bg-cyan-500/10 hover:border-cyan-500/50'
                    }`}
                  >
                    <div
                      className={`w-6 h-6 rounded-md flex items-center justify-center font-bold text-xs shrink-0 transition-colors ${
                        isSelected
                          ? 'bg-cyan-500 text-white'
                          : 'bg-surface border border-cyan-500/30 text-accent-cyan'
                      }`}
                    >
                      {letter}
                    </div>
                    <div className="min-w-0 flex-1 truncate text-xs sm:text-sm font-medium text-ink" title={opt}>
                      {opt}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Action Navigation Footer */}
          <div className="pt-8 border-t border-line flex flex-wrap items-center justify-between gap-3 mt-6">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={handleToggleMarkReview}
                className={`px-3.5 py-2 rounded-xl text-xs font-semibold flex items-center gap-1.5 border transition-all cursor-pointer ${
                  currentAnswer?.isMarkedForReview
                    ? 'bg-accent-violet/15 border-accent-violet/50 text-accent-violet'
                    : 'bg-surface-2 border-line text-ink-muted hover:text-ink hover:border-line-strong'
                }`}
              >
                <Bookmark className="w-3.5 h-3.5" />
                <span>{currentAnswer?.isMarkedForReview ? 'Marked for Review' : 'Mark for Review'}</span>
              </button>

              {selectedOptionIndex !== null && (
                <button
                  type="button"
                  onClick={handleClearResponse}
                  className="px-3 py-2 rounded-xl text-xs text-ink-faint hover:text-accent-rose bg-surface-2 border border-line hover:border-accent-rose/40 flex items-center gap-1 transition-colors cursor-pointer"
                >
                  <RotateCcw className="w-3.5 h-3.5" />
                  <span>Clear</span>
                </button>
              )}
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={currentIndex === 0}
                onClick={handlePrev}
                className="px-4 py-2 rounded-xl text-xs font-semibold bg-surface-2 border border-line hover:bg-surface text-ink hover:border-line-strong transition-colors disabled:opacity-40 cursor-pointer disabled:cursor-not-allowed"
              >
                <span>Previous</span>
              </button>

              {currentIndex < questions.length - 1 ? (
                <button
                  type="button"
                  onClick={handleNext}
                  className="px-5 py-2 rounded-xl text-xs font-bold bg-accent-cyan hover:bg-accent-cyan/90 text-white transition-all active:scale-95 cursor-pointer"
                >
                  <span>Save & Next</span>
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => setShowSubmitModal(true)}
                  className="px-5 py-2 rounded-xl text-xs font-bold bg-emerald-500 hover:bg-emerald-400 text-white flex items-center gap-1 transition-all active:scale-95 cursor-pointer"
                >
                  <span>Review & Finish</span>
                  <CheckCircle2 className="w-4 h-4" />
                </button>
              )}
            </div>
          </div>
        </main>

        {/* RIGHT COLUMN: QUESTION PALETTE & TEST PROGRESS (DESKTOP) */}
        <aside className="w-full lg:w-80 p-4 sm:p-6 bg-surface-2 border-t lg:border-t-0 lg:border-l border-line flex flex-col justify-between shrink-0">
          <div className="space-y-5">
            <div>
              <h3 className="text-xs font-bold text-ink uppercase tracking-wider flex items-center justify-between">
                <span>Question Palette</span>
                <span className="text-[11px] text-accent-cyan font-mono">
                  {answeredCount}/{questions.length} Answered
                </span>
              </h3>
              <p className="text-[11px] text-ink-muted pt-1">Jump to any question directly</p>
            </div>

            {/* Question Grid Buttons 1 to N */}
            <div className="grid grid-cols-5 gap-2">
              {questions.map((q, idx) => {
                const ans = answers[q.id];
                const isSelected = currentIndex === idx;
                const isAnswered = ans?.selectedOptionIndex !== null && ans?.selectedOptionIndex !== undefined;
                const isMarked = Boolean(ans?.isMarkedForReview);

                let btnClass = 'bg-inset text-ink-faint border-line';
                if (isAnswered && isMarked) {
                  btnClass = 'bg-accent-violet/15 text-accent-violet border-accent-violet/50';
                } else if (isAnswered) {
                  btnClass = 'bg-accent-emerald/15 text-accent-emerald border-accent-emerald/40 font-bold';
                } else if (isMarked) {
                  btnClass = 'bg-accent-violet/10 text-accent-violet border-accent-violet/30';
                }

                if (isSelected) {
                  btnClass += ' ring-2 ring-accent-cyan border-accent-cyan text-ink font-bold scale-105';
                }

                return (
                  <button
                    key={q.id}
                    type="button"
                    onClick={() => {
                      if (terminal || terminalRef.current) return;
                      setCurrentIndex(idx);
                      questionStartTimeRef.current = Date.now();
                    }}
                    aria-label={`Question ${idx + 1}${isAnswered ? ', answered' : ''}${isMarked ? ', marked for review' : ''}`}
                    className={`h-10 rounded-xl border text-xs flex items-center justify-center transition-all cursor-pointer ${btnClass}`}
                  >
                    {idx + 1}
                  </button>
                );
              })}
            </div>

            {/* Legend */}
            <div className="p-3 rounded-xl bg-inset border border-line space-y-2 text-[11px] text-ink-muted">
              <div className="flex items-center gap-2">
                <span className="w-3 h-3 rounded-md bg-accent-emerald/25 border border-accent-emerald" />
                <span>Answered ({answeredCount})</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="w-3 h-3 rounded-md bg-accent-violet/20 border border-accent-violet" />
                <span>Marked for Review ({reviewCount})</span>
              </div>
              <div className="flex items-center gap-2">
                <span className="w-3 h-3 rounded-md bg-inset border border-line" />
                <span>Unanswered ({questions.length - answeredCount})</span>
              </div>
            </div>
          </div>

          {/* Anti-Cheat Integrity Meter */}
          <div className="pt-6 border-t border-line text-xs space-y-2">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-ink-muted font-medium">
                <ShieldCheck className="w-4 h-4 text-accent-emerald" />
                Proctoring Integrity
              </span>
              <span className={tabSwitchCount > 0 ? 'text-accent-amber font-bold' : 'text-accent-emerald font-bold'}>
                {Math.max(0, 100 - tabSwitchCount * 10)}%
              </span>
            </div>
            {tabSwitchCount > 0 && (
              <p className="text-[11px] text-accent-amber font-mono">
                {tabSwitchCount} tab focus switch(es) recorded
              </p>
            )}
          </div>
        </aside>
      </div>

      {/* -------------------------------------------------------------------- */}
      {/* VIOLATION WARNING MODAL                                              */}
      {/* -------------------------------------------------------------------- */}
      {showViolationModal && (
        <div className="fixed inset-0 z-50 bg-canvas/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="w-full max-w-md rounded-2xl bg-surface border border-accent-rose/40 p-6 space-y-4 text-center">
            <ShieldAlert className="w-12 h-12 text-accent-rose mx-auto" />
            <h3 className="text-lg font-bold text-ink tracking-tight">Integrity Violation Detected</h3>
            <p className="text-xs text-accent-rose font-medium leading-relaxed">{violationMsg}</p>
            <p className="text-[11px] text-ink-muted">
              Exam guidelines strictly prohibit switching browser tabs or exiting fullscreen. Exceeding {tabSwitchLimit} tab-switch warnings will terminate the assessment.
            </p>
            <button
              type="button"
              onClick={() => setShowViolationModal(false)}
              className="w-full py-2.5 rounded-xl bg-accent-rose hover:bg-accent-rose/90 text-white font-bold text-xs transition-colors cursor-pointer"
            >
              I Understand & Acknowledge
            </button>
          </div>
        </div>
      )}

      {/* -------------------------------------------------------------------- */}
      {/* CONFIRM SUBMIT MODAL                                                 */}
      {/* -------------------------------------------------------------------- */}
      {showSubmitModal && (
        <div className="fixed inset-0 z-50 bg-canvas/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="w-full max-w-md rounded-2xl bg-surface border border-line p-6 space-y-5 text-center">
            <CheckCircle2 className="w-12 h-12 text-accent-cyan mx-auto" />
            <h3 className="text-lg font-bold text-ink tracking-tight">Confirm Test Submission?</h3>
            <div className="p-4 rounded-xl bg-inset text-xs text-ink-muted space-y-1.5 text-left">
              <div className="flex justify-between">
                <span>Total Questions:</span> <strong className="text-ink">{questions.length}</strong>
              </div>
              <div className="flex justify-between">
                <span>Answered:</span> <strong className="text-accent-emerald">{answeredCount}</strong>
              </div>
              <div className="flex justify-between">
                <span>Marked for Review:</span> <strong className="text-accent-violet">{reviewCount}</strong>
              </div>
              <div className="flex justify-between">
                <span>Unanswered:</span> <strong className="text-accent-amber">{questions.length - answeredCount}</strong>
              </div>
            </div>
            <p className="text-[11px] text-ink-muted">
              Once submitted, your answers will be locked, graded server-side, and comprehensive step-by-step solutions will be generated.
            </p>
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => setShowSubmitModal(false)}
                className="flex-1 py-2.5 rounded-xl bg-surface-2 border border-line text-ink-muted text-xs font-semibold hover:bg-surface transition-colors cursor-pointer"
              >
                Continue Test
              </button>
              <button
                type="button"
                onClick={handleConfirmSubmit}
                className="flex-1 py-2.5 rounded-xl bg-emerald-500 hover:bg-emerald-400 text-white text-xs font-bold transition-all cursor-pointer"
              >
                Finalize & Submit
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
