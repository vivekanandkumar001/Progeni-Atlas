'use client';

/**
 * Shared OAuth callback page for Google and GitHub sign-in.
 *
 * The provider redirects back here with a one-time authorization code. This
 * page verifies the state we stored before redirecting, exchanges the code
 * through the backend (client secrets never reach the browser) and then sends
 * the candidate to their dashboard.
 */

import { useEffect, useState } from 'react';
import { useRouter } from 'next/navigation';
import Link from 'next/link';
import { Loader2, AlertTriangle } from 'lucide-react';
import { apiFetch, persistSession } from '@/lib/api';

interface PendingOAuth {
  provider: 'google' | 'github';
  state: string;
  redirectUri: string;
  role?: 'candidate' | 'recruiter';
}

const OAUTH_PENDING_KEY = 'tp_oauth_pending';

function readPendingOAuth(): PendingOAuth | null {
  try {
    const raw = window.sessionStorage.getItem(OAUTH_PENDING_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as PendingOAuth;
    return parsed && parsed.provider && parsed.state ? parsed : null;
  } catch {
    return null;
  }
}

function clearPendingOAuth(): void {
  try {
    window.sessionStorage.removeItem(OAUTH_PENDING_KEY);
  } catch {
    /* storage can be disabled */
  }
}

export default function OAuthCallbackPage() {
  const router = useRouter();
  const [message, setMessage] = useState<string>('Completing sign-in…');
  const [failed, setFailed] = useState<boolean>(false);

  useEffect(() => {
    if (typeof window === 'undefined') return;

    const params = new URLSearchParams(window.location.search);
    const code = params.get('code');
    const returnedState = params.get('state');
    const providerError = params.get('error');
    const providerErrorDescription = params.get('error_description');

    // Never leave OAuth parameters (code/state) in the visible URL.
    const stripKeys = ['code', 'state', 'error', 'error_description', 'scope', 'authuser', 'prompt', 'iss'];
    stripKeys.forEach((key) => params.delete(key));
    const cleanSearch = params.toString();
    window.history.replaceState(null, '', window.location.pathname + (cleanSearch ? `?${cleanSearch}` : ''));

    const fail = (text: string) => {
      setFailed(true);
      setMessage(text);
    };

    if (providerError) {
      clearPendingOAuth();
      fail(providerErrorDescription || `Sign-in was cancelled (${providerError}).`);
      return;
    }
    if (!code) {
      fail('No authorization code was returned by the sign-in provider.');
      return;
    }

    const pending = readPendingOAuth();
    if (!pending || !returnedState || pending.state !== returnedState) {
      clearPendingOAuth();
      fail('The sign-in response could not be verified. Please start again.');
      return;
    }
    clearPendingOAuth();

    void (async () => {
      try {
        const res = await apiFetch(`/api/auth/oauth/${pending.provider}`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          credentials: 'include',
          body: JSON.stringify({
            code,
            redirect_uri: pending.redirectUri,
            role: pending.role || 'candidate',
          }),
        });
        const data = await res.json().catch(() => ({} as Record<string, unknown>));
        if (!res.ok) {
          throw new Error(
            (typeof data?.error === 'string' && data.error) ||
              (typeof data?.message === 'string' && data.message) ||
              'Authentication failed'
          );
        }
        persistSession(
          (data?.token as string) || (data?.access_token as string),
          undefined,
          (data?.user as Record<string, unknown>) || {}
        );
        const redirect =
          (typeof data?.redirectUrl === 'string' && data.redirectUrl) ||
          (pending.role === 'recruiter' ? '/recruiter/dashboard' : '/candidate/dashboard');
        router.replace(redirect);
      } catch (err) {
        fail(err instanceof Error ? err.message : 'Authentication failed. Please try again.');
      }
    })();
  }, [router]);

  return (
    <main className="min-h-dvh w-full flex items-center justify-center bg-canvas text-ink p-8">
      <div className="max-w-md w-full text-center p-8 rounded-2xl bg-surface border border-line shadow-2xl space-y-4">
        {failed ? (
          <>
            <div className="w-12 h-12 rounded-full bg-amber-500/10 border border-amber-500/30 text-accent-amber flex items-center justify-center mx-auto">
              <AlertTriangle className="w-6 h-6" />
            </div>
            <h1 className="text-lg font-bold text-ink">Sign-in could not be completed</h1>
            <p className="text-sm text-ink-muted">{message}</p>
            <Link
              href="/login"
              className="inline-flex items-center justify-center px-5 py-2.5 rounded-xl bg-cyan-500 text-slate-950 font-bold text-xs cursor-pointer"
            >
              Back to login
            </Link>
          </>
        ) : (
          <>
            <Loader2 className="w-8 h-8 animate-spin text-accent-cyan mx-auto" />
            <h1 className="text-lg font-bold text-ink">Signing you in…</h1>
            <p className="text-sm text-ink-muted" role="status" aria-live="polite">
              {message}
            </p>
          </>
        )}
      </div>
    </main>
  );
}
