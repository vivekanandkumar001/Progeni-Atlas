'use client';

/**
 * Sticky banner for support impersonation sessions.
 *
 * The backend sets a JS-readable `tp_impersonation` marker cookie when an
 * operator opens a read-only support view. The banner makes the session
 * unmistakable and provides the only allowed mutation: exiting.
 */

import { useEffect, useState } from 'react';
import { Eye, LogOut } from 'lucide-react';
import { apiFetch } from '@/lib/api';

type Marker = {
  targetEmail?: string;
  targetName?: string;
  actorEmail?: string;
  expiresAt?: string;
};

const COOKIE = 'tp_impersonation';

function readMarker(): Marker | null {
  try {
    const pair = document.cookie.split('; ').find((c) => c.startsWith(`${COOKIE}=`));
    if (!pair) return null;
    let raw = pair.slice(COOKIE.length + 1);
    if (raw.startsWith('"') && raw.endsWith('"')) raw = raw.slice(1, -1);
    // New format: base64url JSON (cookie-safe). Fall back to the legacy
    // percent-encoded JSON for markers set before that change.
    let text = raw;
    try {
      const padded = raw.replace(/-/g, '+').replace(/_/g, '/') + '='.repeat((4 - (raw.length % 4)) % 4);
      text = atob(padded);
    } catch {
      try {
        text = decodeURIComponent(raw);
      } catch {
        return null;
      }
    }
    const parsed = JSON.parse(text) as Marker;
    return parsed && typeof parsed === 'object' ? parsed : null;
  } catch {
    return null;
  }
}

export function ImpersonationBanner() {
  const [marker, setMarker] = useState<Marker | null>(null);
  const [exiting, setExiting] = useState(false);

  useEffect(() => {
    setMarker(readMarker());
  }, []);

  if (!marker) return null;

  const exit = async () => {
    setExiting(true);
    try {
      await apiFetch('/api/auth/impersonate/stop', { method: 'POST' });
    } catch {
      // Even if the call fails, drop the browser session.
    } finally {
      document.cookie = `${COOKIE}=; Max-Age=0; path=/`;
      window.location.href = '/login';
    }
  };

  return (
    <div className="fixed bottom-4 left-1/2 z-[100] w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 rounded-2xl border border-amber-500/40 bg-amber-950/95 px-4 py-3 text-amber-50 shadow-2xl backdrop-blur">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-start gap-2.5">
          <Eye className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" />
          <div className="text-xs">
            <p className="font-bold">
              Support view: you are impersonating {marker.targetName || marker.targetEmail || 'a user'}
            </p>
            <p className="mt-0.5 text-[11px] text-amber-200/80">
              Read-only session opened by {marker.actorEmail || 'a Super Admin'}. All activity is audited.
            </p>
          </div>
        </div>
        <button
          type="button"
          onClick={() => void exit()}
          disabled={exiting}
          className="inline-flex items-center gap-1.5 rounded-xl border border-amber-400/40 bg-amber-400/10 px-3 py-1.5 text-[11px] font-bold text-amber-100 transition hover:bg-amber-400/20 disabled:opacity-50"
        >
          <LogOut className="h-3.5 w-3.5" />
          {exiting ? 'Exiting…' : 'Exit impersonation'}
        </button>
      </div>
    </div>
  );
}
