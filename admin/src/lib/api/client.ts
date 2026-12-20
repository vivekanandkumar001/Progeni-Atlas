/**
 * Progeni Atlas API Client
 * Connects Next.js Frontend to the FastAPI backend (the only backend serving the
 * real, database-backed candidate API).
 *
 * DATA INTEGRITY RULE FOR THIS FILE:
 * No helper in this module may return a placeholder/fallback business payload.
 * Every helper either returns data that came from the API, or `null` so the
 * caller can render an honest empty state. Inventing a score here is forbidden.
 */

import { FRONTEND_CONFIG } from '../config';

/**
 * Backend origin, resolved on the *server* only. `next.config.ts` rewrites
 * `/api/*` here, so the browser never needs to know this address.
 */
export const API_PROXY_TARGET = FRONTEND_CONFIG.apiUrl.replace(/\/+$/, '');

/**
 * Returns a same-origin, relative path so the request is proxied by Next.js.
 */
export function getApiUrl(path: string): string {
  return path.startsWith('/') ? path : `/${path}`;
}

export const USER_KEY = 'tp_user';

export function getActiveUserScope(): string {
  if (typeof window === 'undefined') return 'anon';
  try {
    const rawUser = window.localStorage.getItem(USER_KEY);
    if (rawUser) {
      const userObj = JSON.parse(rawUser);
      const idOrEmail = userObj?.id || userObj?._id || userObj?.email;
      if (idOrEmail) return String(idOrEmail).trim().toLowerCase();
    }
  } catch { }
  // 'anon' scope is NEVER cached (see apiJson) — a logged-out tab must never share a cache bucket
  return 'anon';
}


export function isValidSessionId(id: string | null | undefined): boolean {
  if (!id) return false;
  const s = String(id).trim().toLowerCase();
  if (s === '' || s === 'undefined' || s === 'null' || s === '[id]') return false;
  return s.length >= 8;
}

/** Clears browser-side profile state and session cookies. */
export function clearSession(): void {
  invalidateApiCache();
  if (typeof window !== 'undefined') {
    try {
      window.localStorage.removeItem(USER_KEY);
      window.localStorage.removeItem('tp_token');
      window.localStorage.removeItem('tp_email');
    } catch { }
    try {
      document.cookie = 'tp_session=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT; SameSite=Lax';
      document.cookie = 'tp_role=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT; SameSite=Lax';
      document.cookie = 'tp_refresh=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT; SameSite=Lax';
      document.cookie = 'tp_email=; path=/; expires=Thu, 01 Jan 1970 00:00:00 GMT; SameSite=Lax';
    } catch { }
    // Privileged support-grant marker must not leak into the next session in this tab
    try {
      window.sessionStorage.removeItem('tp_support_reason');
      const audioKeys: string[] = [];
      for (let i = 0; i < window.sessionStorage.length; i += 1) {
        const k = window.sessionStorage.key(i);
        if (k && (k.startsWith('tp_audio_unlocked_') || k.startsWith('tp_pending_uploads'))) audioKeys.push(k);
      }
      audioKeys.forEach((k) => window.sessionStorage.removeItem(k));
    } catch { }
    try { window.dispatchEvent(new Event('tp_auth_change')); } catch { }
  }
}

/** Resolves the active access token from the HttpOnly session cookie only.
 *  We deliberately do NOT read tokens from localStorage (XSS-exfiltratable)
 *  or embed them in the display-user object — the cookie is the single
 *  source of truth, and it is set HttpOnly by the backend. */
export function getAccessToken(): string | null {
  if (typeof window === 'undefined') return null;
  try {
    const match = document.cookie.match(/(?:^|;\s*)tp_session=([^;]+)/);
    if (match && match[1]) {
      const decoded = decodeURIComponent(match[1]).replace(/^"|"$/g, '');
      if (decoded && decoded !== 'undefined' && decoded !== 'null') return decoded;
    }
    return null;
  } catch {
    return null;
  }
}

export function getRefreshToken(): string | null { return null; }

/**
 * Stores user *display* data. Session cookies are intentionally NOT (re)written from JS —
 * the backend sets tp_session/tp_role as HttpOnly cookies, and re-writing them via
 * document.cookie would strip the HttpOnly protection (XSS → token theft).
 */
export function persistSession(_accessToken?: string, _refreshToken?: string, user?: Record<string, unknown>): void {
  // Purge any stale cache from a previous session to prevent cross-user data leakage
  invalidateApiCache();
  if (typeof window !== 'undefined') {
    if (user) {
      try {
        window.localStorage.setItem(USER_KEY, JSON.stringify(user));
      } catch { }
    }
    try { window.dispatchEvent(new Event('tp_auth_change')); } catch { }
  }
}

export async function logout(clearRefreshTokens: boolean = true): Promise<void> {
  invalidateApiCache();
  if (typeof window !== 'undefined') {
    try {
      await fetch(getApiUrl('/api/auth/logout'), { method: 'POST', credentials: 'include', cache: 'no-store' });
    } catch { }
    clearSession();
  }
}

/**
 * Refreshes the access token using the stored refresh token.
 * Rotates the refresh token (single-use) as the backend expects.
 */
export async function refreshAccessToken(): Promise<string | null> {
  if (typeof window === 'undefined') return null;

  // Refresh tokens are single-use, so N concurrent refreshes with the same token
  // would leave N-1 of them rejected and clear the session out from under the
  // user. Collapse concurrent callers onto one in-flight request instead.
  if (refreshInFlight) return refreshInFlight;

  refreshInFlight = rotateRefreshToken().finally(() => {
    refreshInFlight = null;
  });
  return refreshInFlight;
}

async function rotateRefreshToken(): Promise<string | null> {
  try {
    const res = await fetch(getApiUrl('/api/auth/refresh'), {
      method: 'POST', credentials: 'include', cache: 'no-store',
    });
    if (!res.ok) { clearSession(); return null; }
    return 'cookie';
  } catch { clearSession(); return null; }
}

let refreshInFlight: Promise<string | null> | null = null;

/** Central 401 handling: refresh once, retry, or report session expiration. */
async function retryAfterRefresh(
  path: string,
  init: RequestInit,
  cache: RequestCache | undefined
): Promise<Response | null> {
  const newToken = await refreshAccessToken();
  if (newToken) {
    const retryHeaders = new Headers(init.headers);
    return fetch(getApiUrl(path), { ...init, headers: retryHeaders, credentials: 'include', cache: cache ?? 'no-store' });
  }

  // Session expired: return a clear 401 Response object so callers can display an explicit error banner
  return new Response(
    JSON.stringify({
      error: 'Session expired. Please log in again.',
      error_code: 'session_expired',
      detail: 'Your access token has expired and could not be refreshed.',
    }),
    {
      status: 401,
      headers: { 'Content-Type': 'application/json' },
    }
  );
}

/**
 * `fetch` that attaches credentials and handles 401 with transparent single-attempt token refresh.
 */
export async function apiFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const reqHeaders = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !reqHeaders.has('Content-Type')) {
    reqHeaders.set('Content-Type', 'application/json');
  }
  if (typeof window !== 'undefined' && typeof window.sessionStorage !== 'undefined') {
    const supportReason = window.sessionStorage.getItem('tp_support_reason');
    if (supportReason && !reqHeaders.has('X-Support-Reason')) {
      reqHeaders.set('X-Support-Reason', supportReason);
    }
    const mfaElevation = window.sessionStorage.getItem('tp_mfa_elevation');
    if (mfaElevation && !reqHeaders.has('X-MFA-Elevation')) {
      reqHeaders.set('X-MFA-Elevation', mfaElevation);
    }
  }

  if (!reqHeaders.has('Authorization')) {
    const token = getAccessToken();
    if (token) {
      reqHeaders.set('Authorization', `Bearer ${token}`);
    }
  }

  // Mutations invalidate the shared response cache so the UI never shows stale pre-mutation data
  if (init.method && init.method.toUpperCase() !== 'GET') {
    invalidateApiCache();
  }

  const response = await fetch(getApiUrl(path), {
    credentials: 'include',
    cache: 'no-store',
    ...init,
    headers: reqHeaders,
  });

  const isAuthEntrypoint =
    path.includes('/api/auth/login') ||
    path.includes('/api/auth/register') ||
    path.includes('/api/auth/refresh') ||
    path.includes('/api/auth/logout') ||
    path.includes('/api/auth/verify-otp') ||
    path.includes('/api/auth/forgot-password') ||
    path.includes('/api/auth/reset-password');

  if (response.status === 401 && !isAuthEntrypoint && typeof window !== 'undefined') {
    const retried = await retryAfterRefresh(path, init, undefined);
    if (retried) return retried;
  }

  return response;
}


export interface HealthCheckResponse {
  status: string;
  services: Record<string, { status: string; error?: string }>;
  timestamp: number;
}


/* ------------------------------------------------------------------ client */

interface CacheEntry<T> {
  data: T;
  timestamp: number;
  ttlMs: number;
}

/**
 * Session storage helpers for API response cache.
 * Uses sessionStorage (per-tab lifecycle, cleared on tab close) to prevent
 * leaking candidate PII, resumes, and evaluation dossiers on shared machines.
 * In-flight request deduplication runs in-memory per browser tab.
 */
function loadPersistentCache(): Map<string, CacheEntry<unknown>> {
  if (typeof window === 'undefined') return new Map();

  // Purge any legacy unencrypted localStorage cache
  try { localStorage.removeItem('api_cache'); } catch { }

  try {
    const rawCache = sessionStorage.getItem('api_cache');
    const responseCache = new Map<string, CacheEntry<unknown>>();
    if (rawCache) {
      const parsed = JSON.parse(rawCache);
      parsed.forEach((entry: CacheEntry<unknown>, key: string) => {
        // Only keep entries that haven't expired
        const isValid =
          entry && (entry.timestamp + entry.ttlMs > Date.now() || entry.ttlMs === 0);
        if (isValid) {
          // If cached data contains null items in arrays, skip it to prevent stale poisoned state
          if (
            Array.isArray(entry.data) &&
            entry.data.some(
              (item: any) => item === null || (typeof item === 'object' && item && item.name === null)
            )
          ) {
            return;
          }
          responseCache.set(key, entry);
        }
      });
    }
    return responseCache;
  } catch (e) {
    _loggerException(e);
    return new Map();
  }
}

function savePersistentCache(responseCache: Map<string, CacheEntry<unknown>>) {
  if (typeof window === 'undefined') return;

  try {
    const cacheJson = JSON.stringify(Array.from(responseCache.entries()));
    sessionStorage.setItem('api_cache', cacheJson);
  } catch (e) {
    _loggerException(e);
  }
}

/** Minimal logger that works inside and outside a request context. */
function _loggerException(e: unknown) {
  console.warn('[API Persist] unexpected error:', e);
}

const responseCache = loadPersistentCache();
// In-memory active in-flight GET requests map (deduplicates concurrent requests across components)
const inFlightGetRequests = new Map<string, Promise<unknown>>();
// Bumped by invalidateApiCache(); async completions check it so they never resurrect
// entries that were purged while their fetch was in flight.
let cacheGeneration = 0;

function getTtlForPath(path: string): number {
  // Active interview / real-time endpoints -> NEVER CACHE (0 TTL)
  if (
    path.includes('/interview/') ||
    path.includes('/media-state') ||
    path.includes('/preflight') ||
    path.includes('/answer') ||
    path.includes('/speak') ||
    path.includes('/transcribe') ||
    path.includes('/code-run') ||
    path.includes('/lobby-checkin') ||
    path.includes('/retry') ||
    path.includes('/start') ||
    path.includes('/finish')
  ) {
    return 0;
  }

  // Wallet summary -> 60s (it's polled by the header; must not bypass the cache)
  if (path.includes('/billing/wallet') && !path.includes('/transactions')) {
    return 60_000;
  }

  // Profile & stable reference data -> 60s
  if (path.includes('/candidate/profile') || path.includes('/candidate/resume')) {
    return 60_000;
  }

  // Dashboard summaries, interview lists, skills, invitations, notifications, scorecards, drills -> 30s
  if (
    path.includes('/candidate/dashboard') ||
    path.includes('/candidate/interviews') ||
    path.includes('/candidate/invitations') ||
    path.includes('/candidate/skills') ||
    path.includes('/candidate/skill-insights') ||
    path.includes('/candidate/notifications') ||
    path.includes('/candidate/aptitude/history') ||
    path.includes('/candidate/practice/history') ||
    path.includes('/aptitude/templates') ||
    path.includes('/aptitude/sessions/') ||
    path.includes('/practice/drills') ||
    path.includes('/recruiter/dashboard') ||
    path.includes('/recruiter/dossiers') ||
    path.includes('/packages') ||
    path.includes('/recruiter/rubrics') ||
    path.includes('/recruiter/integrations') ||
    path.includes('/recruiter/profile') ||
    path.includes('/scorecard') ||
    path.includes('/questions')
  ) {
    return 30_000;
  }

  return 10_000;
}

export function invalidateApiCache(prefixOrPattern?: string): void {
  cacheGeneration += 1;
  if (!prefixOrPattern) {
    responseCache.clear();
    try { sessionStorage.removeItem('api_cache'); } catch { }
    try { localStorage.removeItem('api_cache'); } catch { }
    return;
  }
  for (const key of responseCache.keys()) {
    if (key.includes(prefixOrPattern)) {
      responseCache.delete(key);
    }
  }
  // Also remove matching entries from sessionStorage
  try {
    const existingCache = sessionStorage.getItem('api_cache');
    if (existingCache) {
      const parsed = JSON.parse(existingCache);
      const filtered = parsed.filter((entry: [string, CacheEntry<unknown>]) => {
        return !entry[0].includes(prefixOrPattern);
      });
      sessionStorage.setItem('api_cache', JSON.stringify(filtered));
    }
  } catch {
    // ignore storage errors
  }
}

/**
 * Authenticated JSON request against the FastAPI backend.
 *
 * Resolves to `null` on any non-2xx response or transport failure. Callers MUST
 * treat `null` as "no data available" and render an empty state – never as a
 * reason to substitute invented values.
 */
export async function apiJson<T>(
  path: string,
  init: RequestInit = {},
  options: { skipCache?: boolean } = {}
): Promise<T | null> {
  const method = (init.method || 'GET').toUpperCase();
  const isGet = method === 'GET';

  // Invalidate relevant cache entries on state-mutating requests
  if (!isGet) {
    if (path.includes('/profile') || path.includes('/resume')) {
      invalidateApiCache('/candidate/profile');
      invalidateApiCache('/candidate/resume');
      invalidateApiCache('/candidate/dashboard');
      invalidateApiCache('/recruiter/profile');
    } else if (path.includes('/practice') || path.includes('/interview') || path.includes('/invitations')) {
      invalidateApiCache('/candidate/dashboard');
      invalidateApiCache('/candidate/interviews');
      invalidateApiCache('/candidate/skills');
      invalidateApiCache('/candidate/invitations');
      invalidateApiCache('/scorecard');
      invalidateApiCache('/recruiter/dashboard');
      invalidateApiCache('/recruiter/dossiers');
    } else if (path.includes('/aptitude')) {
      invalidateApiCache('/candidate/aptitude/history');
      invalidateApiCache('/candidate/dashboard');
      invalidateApiCache('/aptitude');
    } else if (path.includes('/recruiter')) {
      invalidateApiCache('/recruiter/');
    }
  }

  const userScope = getActiveUserScope();
  // Logged-out tabs share no cache bucket — 'anon' responses are never reused across callers
  const cacheable = userScope !== 'anon';
  const cacheKey = `${userScope}::${path}`;

  // 1. FAST-PATH FOR GET: Check in-memory / persistent cache FIRST before dispatching any fetch
  if (isGet && !init.body && !options.skipCache && cacheable) {
    const ttlMs = getTtlForPath(path);
    if (ttlMs > 0) {
      const cached = responseCache.get(cacheKey);
      if (cached && Date.now() - cached.timestamp < cached.ttlMs) {
        return cached.data as T;
      }
    }

    // 2. IN-FLIGHT DEDUPLICATION: If identical request is currently active, reuse its promise
    const existingPromise = inFlightGetRequests.get(cacheKey);
    if (existingPromise) {
      return existingPromise as Promise<T | null>;
    }
  }

  // 3. Initiate network fetch only when cache misses and no request is in-flight
  const generationAtFetch = cacheGeneration;
  const fetchPromise = (async (): Promise<T | null> => {
    const headers = new Headers(init.headers);
    if (init.body && !(init.body instanceof FormData) && !headers.has('Content-Type')) {
      headers.set('Content-Type', 'application/json');
    }
    if (!headers.has('Authorization')) {
      const token = getAccessToken();
      if (token) {
        headers.set('Authorization', `Bearer ${token}`);
      }
    }
    // Identity is resolved server-side from the verified JWT — no client-supplied identity headers

    try {
      const res = await fetch(getApiUrl(path), { ...init, headers, credentials: 'include', cache: 'no-store' });
      if (res.status === 401 && typeof window !== 'undefined') {
        const retried = await retryAfterRefresh(path, init, 'no-store');
        if (retried) {
          if (retried.ok && (retried.headers.get('content-type') || '').includes('application/json')) {
            const data = (await retried.json()) as T;
            return data;
          }
          return null;
        }
        return null;
      }
      if (!res.ok) {
        console.warn(`[API] ${method} ${path} returned HTTP ${res.status}`);
        return null;
      }
      if (res.status === 204) return null;
      const contentType = res.headers.get('content-type') || '';
      if (!contentType.includes('application/json')) return null;
      const data = (await res.json()) as T;

      // Cache successful GET responses strictly bound to the active user scope,
      // and only if the cache was not invalidated while this request was in flight.
      if (isGet && !init.body && data !== null && !options.skipCache && cacheable && generationAtFetch === cacheGeneration) {
        const ttlMs = getTtlForPath(path);
        if (ttlMs > 0) {
          responseCache.set(cacheKey, {
            data,
            timestamp: Date.now(),
            ttlMs,
          });
          savePersistentCache(responseCache);
        }
      }

      return data;
    } catch (error) {
      if (error instanceof Error && error.name === 'AbortError') {
        return null;
      }
      console.warn(`[API] ${method} ${path} could not reach the backend:`, error);
      return null;
    } finally {
      if (isGet) {
        inFlightGetRequests.delete(cacheKey);
      }
    }
  })();

  if (isGet && !init.body && !options.skipCache && cacheable) {
    inFlightGetRequests.set(cacheKey, fetchPromise as Promise<unknown>);
  }

  return fetchPromise;
}

export function fetchHealthCheck(): Promise<HealthCheckResponse | null> {
  return apiJson<HealthCheckResponse>('/api/health');
}

/* -------------------------------------------------------------- helpers */

export function formatBytes(bytes: number | null | undefined): string | null {
  if (typeof bytes !== 'number' || !Number.isFinite(bytes) || bytes < 0) return null;
  if (bytes >= 1024 * 1024) return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  if (bytes >= 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${bytes} B`;
}

export function initialsOf(name: string | null | undefined): string {
  if (!name) return '?';
  const parts = name.trim().split(/\s+/).filter(Boolean);
  if (parts.length === 0) return '?';
  if (parts.length === 1) return parts[0].slice(0, 2).toUpperCase();
  return (parts[0][0] + parts[parts.length - 1][0]).toUpperCase();
}
