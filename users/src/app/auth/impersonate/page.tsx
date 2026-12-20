'use client';

/**
 * One-time impersonation handoff.
 *
 * A Super Admin mints a short-lived code in the admin console; this page
 * exchanges it for a read-only impersonation session (the backend sets the
 * cookies through the same-origin API proxy) and forwards the operator to the
 * impersonated account's dashboard. A banner then stays visible until exit.
 */

import { useEffect, useRef, useState } from 'react';
import Link from 'next/link';
import { AlertTriangle, Loader2, ShieldCheck } from 'lucide-react';
import { apiFetch } from '@/lib/api';

export default function ImpersonatePage() {
  const [error, setError] = useState<string | null>(null);
  const started = useRef(false);

  useEffect(() => {
    if (started.current) return;
    started.current = true;

    const run = async () => {
      const code = new URLSearchParams(window.location.search).get('code');
      if (!code) {
        setError('Missing impersonation code.');
        return;
      }
      try {
        const res = await apiFetch('/api/auth/impersonate/accept', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ code }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok || !data?.success) {
          setError(data?.error || 'Impersonation code is invalid or expired.');
          return;
        }
        window.location.replace(data.redirectUrl || '/');
      } catch {
        setError('Could not reach the server. Please retry from the admin console.');
      }
    };

    void run();
  }, []);

  return (
    <main className="min-h-screen flex items-center justify-center px-6">
      <div className="max-w-md w-full rounded-2xl border border-line bg-surface p-8 text-center space-y-4">
        {error ? (
          <>
            <AlertTriangle className="mx-auto h-8 w-8 text-accent-amber" />
            <h1 className="text-lg font-bold text-ink">Impersonation failed</h1>
            <p className="text-sm text-ink-muted">{error}</p>
            <Link href="/login" className="inline-block text-sm underline text-accent-cyan">
              Go to sign in
            </Link>
          </>
        ) : (
          <>
            <ShieldCheck className="mx-auto h-8 w-8 text-accent-cyan" />
            <h1 className="text-lg font-bold text-ink">Opening support view…</h1>
            <p className="flex items-center justify-center gap-2 text-sm text-ink-muted">
              <Loader2 className="h-4 w-4 animate-spin" />
              Exchanging the one-time code
            </p>
          </>
        )}
      </div>
    </main>
  );
}
