'use client';

import React, { useCallback, useEffect, useState } from 'react';
import Link from 'next/link';
import { useParams, useRouter } from 'next/navigation';
import { CameraMicPreview } from '@/components/interview/CameraMicPreview';
import { NetworkJitterGauge } from '@/components/interview/NetworkJitterGauge';
import { InterviewBriefingCard } from '@/components/interview/InterviewBriefingCard';
import { AlertCircle, Lock, LogIn } from 'lucide-react';
import { getInterviewState, isValidSessionId } from '@/lib/api';
import { MediaSourceProvider } from '@/lib/interview/media/MediaSourceProvider';
import { BrandLogo } from '@/components/common/BrandLogo';

type LobbySessionStatus = 'loading' | 'active' | 'terminal' | 'error';

const TERMINAL_SESSION_STATES = new Set([
  'COMPLETED',
  'EXPIRED',
  'CANCELLED',
  'FAILED',
  'TERMINATED',
]);

const sanitizeDeviceName = (name: string) => name.replace(/\s*\([^)]*\)\s*$/g, '');

function LobbyChrome({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-screen bg-canvas text-ink flex flex-col font-sans">
      <header className="sticky top-0 z-50 w-full backdrop-blur-md bg-header border-b border-line">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between">
          <BrandLogo href="/candidate/dashboard" />
          <Link
            href="/candidate/dashboard"
            className="inline-flex items-center px-3 py-1.5 rounded-lg bg-surface hover:bg-surface-2 border border-line text-ink text-xs font-medium transition-colors"
          >
            Dashboard
          </Link>
        </div>
      </header>
      <main className="flex-grow w-full max-w-3xl mx-auto px-4 py-16 flex flex-col items-center justify-center text-center">
        {children}
      </main>
    </div>
  );
}

export default function CandidateLobbyPage() {
  const params = useParams();
  const router = useRouter();
  const rawId = params?.id as string;
  const isValid = isValidSessionId(rawId);
  const sessionId = isValid ? rawId : '';

  // A direct/deep link can leave the public site behind this lobby in browser
  // history. Back should return candidates to their dashboard, not the landing
  // page or login hand-off that originally opened the interview.
  useEffect(() => {
    if (!sessionId) return;

    window.history.pushState({ page: 'candidate-interview-lobby', sessionId }, '', window.location.href);
    const handlePopState = () => router.replace('/candidate/dashboard');
    window.addEventListener('popstate', handlePopState);
    return () => window.removeEventListener('popstate', handlePopState);
  }, [router, sessionId]);

  // State tracked across hardware subcomponents
  const [isCameraPassed, setIsCameraPassed] = useState<boolean>(false);
  const [isMicPassed, setIsMicPassed] = useState<boolean>(false);
  const [isSpeakerPassed, setIsSpeakerPassed] = useState<boolean>(false);
  const [speakerStatus, setSpeakerStatus] = useState<'PENDING' | 'RUNNING' | 'PASSED' | 'NEEDS_CHANGE'>('PENDING');

  const [isNetworkPassed, setIsNetworkPassed] = useState<boolean>(false);
  const [networkStatus, setNetworkStatus] = useState<'PENDING' | 'RUNNING' | 'PASSED' | 'FAILED' | 'ERROR'>('PENDING');
  const [networkMessage, setNetworkMessage] = useState<string>('');

  const [selectedVideoDevice, setSelectedVideoDevice] = useState<string>('Integrated Webcam');
  const [selectedAudioDevice, setSelectedAudioDevice] = useState<string>('Microphone');

  // Unknown until the network probe actually measures them.
  const [latencyMs, setLatencyMs] = useState<number | null>(null);
  const [jitterMs, setJitterMs] = useState<number | null>(null);

  // Server-authoritative interview mode. Defaults to 'real' (the strictest
  // gates) until the contract confirms otherwise, so a failed fetch never
  // weakens the lobby requirements.
  const [sessionMode, setSessionMode] = useState<string>('real');
  const [isSessionExpired, setIsSessionExpired] = useState<boolean>(false);
  const [sessionStatus, setSessionStatus] = useState<LobbySessionStatus>('loading');

  useEffect(() => {
    if (!sessionId) return;
    let cancelled = false;
    void (async () => {
      try {
        const state = await getInterviewState(sessionId);
        if (cancelled) return;
        if (state && typeof state.mode === 'string' && state.mode) {
          setSessionMode(state.mode);
        }

        const stateName = typeof state?.state === 'string' ? state.state.toUpperCase() : '';
        const statusName = typeof state?.status === 'string' ? state.status.toLowerCase() : '';
        const isTerminal =
          TERMINAL_SESSION_STATES.has(stateName) ||
          ['completed', 'expired', 'cancelled', 'failed', 'terminated'].includes(statusName) ||
          state?.finished === true;
        setSessionStatus(isTerminal ? 'terminal' : 'active');
      } catch (err: unknown) {
        if (cancelled) return;
        const errorObj = err as Error & { status_code?: number };
        const msg = errorObj?.message || '';
        const status = errorObj?.status_code;

        if (
          status === 401 ||
          msg.includes('Session expired') ||
          msg.includes('log in') ||
          msg.includes('Authentication required') ||
          msg.includes('credentials')
        ) {
          setIsSessionExpired(true);
        } else {
          console.warn('[CandidateLobbyPage] Failed to fetch interview state:', err);
          setSessionStatus('error');
        }
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [sessionId]);

  // A completed/expired session must never keep a media pre-flight alive.
  useEffect(() => {
    if (sessionStatus !== 'terminal' || !sessionId) return;
    router.replace(`/candidate/interview/${encodeURIComponent(sessionId)}/report`);
  }, [router, sessionId, sessionStatus]);

  const handleCameraStateChange = useCallback((passed: boolean, dev: string) => {
    setIsCameraPassed(passed);
    if (dev) setSelectedVideoDevice(sanitizeDeviceName(dev));
  }, []);

  const handleMicStateChange = useCallback((passed: boolean, dev: string) => {
    setIsMicPassed(passed);
    if (dev) setSelectedAudioDevice(sanitizeDeviceName(dev));
  }, []);

  const handleSpeakerStateChange = useCallback((passed: boolean) => {
    setIsSpeakerPassed(passed);
    setSpeakerStatus(passed ? 'PASSED' : 'NEEDS_CHANGE');
  }, []);

  if (isSessionExpired) {
    const returnUrl = `/candidate/interview/${encodeURIComponent(sessionId)}/lobby`;
    return (
      <LobbyChrome>
        <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 text-accent-amber mb-6">
          <Lock className="w-8 h-8 mx-auto" />
        </div>
        <h1 className="text-2xl font-bold text-ink mb-2">Session expired</h1>
        <p className="text-ink-muted text-sm max-w-md mb-8">
          Your login session has expired or requires authentication. Log in again to enter the interview pre-flight lobby.
        </p>
        <div className="flex flex-col sm:flex-row items-center justify-center gap-3 w-full max-w-xs sm:max-w-none">
          <Link
            href={`/login?redirect=${encodeURIComponent(returnUrl)}`}
            className="w-full sm:w-auto px-5 py-2.5 rounded-lg bg-accent-blue hover:bg-accent-blue-hover text-white font-semibold text-sm transition-colors inline-flex items-center justify-center gap-2"
          >
            <LogIn className="w-4 h-4" />
            <span>Log in to continue</span>
          </Link>
          <Link
            href="/candidate/dashboard"
            className="w-full sm:w-auto px-5 py-2.5 rounded-lg bg-surface hover:bg-surface-2 border border-line text-ink font-semibold text-sm transition-colors inline-flex items-center justify-center"
          >
            Return to dashboard
          </Link>
        </div>
      </LobbyChrome>
    );
  }

  if (!isValid) {
    return (
      <LobbyChrome>
        <div className="p-4 rounded-xl bg-amber-500/10 border border-amber-500/30 text-accent-amber mb-6">
          <AlertCircle className="w-8 h-8 mx-auto" />
        </div>
        <h1 className="text-2xl font-bold text-ink mb-2">Invalid interview session</h1>
        <p className="text-ink-muted text-sm max-w-md mb-8">
          This interview link is invalid or missing a session ID. Return to your dashboard to pick an active interview.
        </p>
        <Link
          href="/candidate/dashboard"
          className="px-5 py-2.5 rounded-lg bg-accent-blue hover:bg-accent-blue-hover text-white font-semibold text-sm transition-colors"
        >
          Return to dashboard
        </Link>
      </LobbyChrome>
    );
  }

  if (sessionStatus !== 'active') {
    const isTerminal = sessionStatus === 'terminal';
    const isError = sessionStatus === 'error';
    const heading = isTerminal
      ? 'Interview complete'
      : isError
        ? 'Interview status unavailable'
        : 'Preparing interview lobby';
    const message = isTerminal
      ? 'This interview has ended. Opening your report…'
      : isError
        ? 'We could not confirm the interview status. Reload to try again.'
        : 'Checking your session before the camera and microphone pre-flight…';

    return (
      <LobbyChrome>
        <h1 className="text-2xl font-bold text-ink mb-2">{heading}</h1>
        <p className="text-ink-muted text-sm max-w-md">{message}</p>
        {!isTerminal && !isError && (
          <div className="mt-6 w-full max-w-sm space-y-2" role="status" aria-label="Loading lobby">
            <div className="h-2.5 w-full animate-pulse rounded bg-surface-2" />
            <div className="h-2.5 w-4/5 animate-pulse rounded bg-surface-2" />
          </div>
        )}
        {isError && (
          <button
            type="button"
            onClick={() => window.location.reload()}
            className="mt-6 px-5 py-2.5 rounded-lg bg-surface hover:bg-surface-2 border border-line text-ink font-semibold text-sm cursor-pointer"
          >
            Reload lobby
          </button>
        )}
      </LobbyChrome>
    );
  }

  return (
    <MediaSourceProvider sessionId={sessionId}>
      <div className="min-h-screen bg-canvas text-ink flex flex-col font-sans">
        <header className="sticky top-0 z-50 w-full backdrop-blur-md bg-header border-b border-line">
          <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between">
            <div className="flex items-center gap-3">
              <BrandLogo href="/candidate/dashboard" />
              <span className="hidden sm:inline-block text-ink-faint">|</span>
              <span className="hidden sm:inline-block text-xs font-mono text-ink-muted">
                Interview lobby
              </span>
            </div>
          </div>
        </header>

        <main className="flex-grow max-w-7xl w-full mx-auto px-4 py-6 sm:py-8">
          <div className="mb-6">
            <p className="kicker">Pre-flight</p>
            <h1 className="mt-1 text-2xl sm:text-3xl font-bold text-ink">Interview setup</h1>
            <p className="text-sm text-ink-muted mt-1">
              Check your camera, microphone and connection before entering the interview room.
            </p>
          </div>

          <div className="flex flex-col lg:grid lg:grid-cols-12 gap-6">
            {/* COLUMN 1: HARDWARE DIAGNOSTIC VIEWPORT (DESKTOP: COL SPAN 7, MOBILE: ORDER 1) */}
            <div className="lg:col-span-7 order-1">
              <div className="overflow-hidden rounded-xl border border-line bg-surface divide-y divide-line">
              <CameraMicPreview
                onCameraStateChange={handleCameraStateChange}
                onMicStateChange={handleMicStateChange}
                onSpeakerStateChange={handleSpeakerStateChange}
              />

              <NetworkJitterGauge
                autoStart
                onMetricsComplete={(metrics) => {
                  setIsNetworkPassed(metrics.passed);
                  setNetworkStatus(metrics.status);
                  setNetworkMessage(metrics.message);
                  setLatencyMs(metrics.latencyMs);
                  setJitterMs(metrics.jitterMs);
                }}
              />
              </div>
            </div>

            {/* COLUMN 2: BRIEFING & GATED LAUNCH GATE (DESKTOP: COL SPAN 5, MOBILE: ORDER 2) */}
            <div className="lg:col-span-5 order-2">
              <InterviewBriefingCard
                sessionId={sessionId}
                mode={sessionMode}
                isCameraPassed={isCameraPassed}
                isMicPassed={isMicPassed}
                isSpeakerPassed={isSpeakerPassed}
                speakerStatus={speakerStatus}
                isNetworkPassed={isNetworkPassed}
                networkStatus={networkStatus}
                networkMessage={networkMessage}
                selectedAudioDevice={selectedAudioDevice}
                selectedVideoDevice={selectedVideoDevice}
                latencyMs={latencyMs}
                jitterMs={jitterMs}
              />
            </div>
          </div>
        </main>
      </div>
    </MediaSourceProvider>
  );
}
