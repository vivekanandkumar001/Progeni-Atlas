import { NextResponse, type NextRequest } from 'next/server';
import { resolveBackendApiUrl } from './lib/config';
import { ADMIN_AUTH_COOKIES, toBrowserSetCookie } from './lib/cookie-namespace';

/**
 * Authentication gate for the Progeni Atlas admin console.
 *
 * Every route in this app is a staff surface: `/super-admin` and its aliases
 * under `/admin`. A visitor without a valid, non-expired `tp_session` access
 * token is redirected to /login with a `next` return path. The Flask API
 * validates the cryptographic JWT signature, token version, and database role
 * on every API request; this layer is the instant UX/redirect guard.
 */

// Protected portal prefixes that require an authenticated session.
const PROTECTED_PREFIXES = ['/super-admin', '/admin'] as const;

interface JwtPayload {
  sub?: string;
  email?: string;
  role?: string;
  type?: string;
  exp?: number;
  ver?: number;
}

function parseJwt(token: string): JwtPayload | null {
  try {
    const parts = token.split('.');
    if (parts.length !== 3) return null;
    let base64 = parts[1].replace(/-/g, '+').replace(/_/g, '/');
    while (base64.length % 4) {
      base64 += '=';
    }
    const jsonStr = atob(base64);
    return JSON.parse(jsonStr);
  } catch {
    return null;
  }
}

function matchesPrefix(pathname: string, prefix: string): boolean {
  return pathname === prefix || pathname.startsWith(`${prefix}/`);
}

function isProtectedPath(pathname: string): boolean {
  return PROTECTED_PREFIXES.some((prefix) => matchesPrefix(pathname, prefix));
}

function clearAuthCookies(response: NextResponse): void {
  // Only the admin namespace: legacy tp_* cookies belong to the other app on
  // this host (users portal) and deleting them would sign the candidate out.
  for (const name of Object.values(ADMIN_AUTH_COOKIES)) {
    response.cookies.delete(name);
  }
}

function redirectToLogin(request: NextRequest, expired: boolean): NextResponse {
  const loginUrl = new URL('/login', request.url);
  loginUrl.searchParams.set('next', request.nextUrl.pathname + request.nextUrl.search);
  if (expired) loginUrl.searchParams.set('error', 'session_expired');

  const response = NextResponse.redirect(loginUrl);
  // Clear all auth cookies so the client never loops between /login and protected routes
  clearAuthCookies(response);
  return response;
}

export async function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl;

  // Sanitize URLs to prevent credential leakage in search bar / logs
  const SENSITIVE_PASSWORD_PARAMS = [
    'password',
    'pwd',
    'pass',
    'newpassword',
    'new_password',
    'confirmpassword',
    'confirm_password',
    'current_password',
  ];
  const hasPasswordParam = SENSITIVE_PASSWORD_PARAMS.some((param) =>
    request.nextUrl.searchParams.has(param)
  );
  if (hasPasswordParam) {
    const cleanUrl = new URL(request.nextUrl.pathname, request.url);
    for (const [key, val] of request.nextUrl.searchParams.entries()) {
      const lowerKey = key.toLowerCase();
      if (!SENSITIVE_PASSWORD_PARAMS.includes(lowerKey)) {
        cleanUrl.searchParams.set(key, val);
      }
    }
    return NextResponse.redirect(cleanUrl);
  }

  const rawCookie = request.cookies.get(ADMIN_AUTH_COOKIES.session)?.value;
  let token = rawCookie ? decodeURIComponent(rawCookie).replace(/^"|"$/g, '') : null;
  let payload = token ? parseJwt(token) : null;
  let isExpired = payload?.exp ? Date.now() / 1000 >= payload.exp : false;

  const rawRefresh = request.cookies.get(ADMIN_AUTH_COOKIES.refresh)?.value;
  const refreshToken = rawRefresh ? decodeURIComponent(rawRefresh).replace(/^"|"$/g, '') : null;
  const newSetCookies: string[] = [];

  // Seamless session rotation: if access token is missing or expired, attempt refresh via tp_refresh
  if ((!token || isExpired || !payload || (payload.type && payload.type !== 'access') || !payload.role) && refreshToken) {
    try {
      const flaskBase = resolveBackendApiUrl();
      const cookieHeader = `tp_refresh=${encodeURIComponent(refreshToken)}${token ? `; tp_session=${encodeURIComponent(token)}` : ''}`;
      const refreshRes = await fetch(`${flaskBase}/api/auth/refresh`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          'Cookie': cookieHeader,
          'Origin': request.nextUrl.origin,
          'X-Client-Platform': 'web',
        },
      });

      if (refreshRes.ok) {
        const setCookies =
          typeof refreshRes.headers.getSetCookie === 'function'
            ? refreshRes.headers.getSetCookie()
            : [refreshRes.headers.get('set-cookie') || ''];

        for (const cookieStr of setCookies) {
          if (!cookieStr) continue;
          newSetCookies.push(toBrowserSetCookie(cookieStr));
          const match = cookieStr.match(/tp_session=([^;]+)/);
          if (match) {
            const rotatedToken = decodeURIComponent(match[1]).replace(/^"|"$/g, '');
            const rotatedPayload = parseJwt(rotatedToken);
            if (rotatedPayload && (!rotatedPayload.type || rotatedPayload.type === 'access') && rotatedPayload.role) {
              token = rotatedToken;
              payload = rotatedPayload;
              isExpired = false;
            }
          }
        }
      }
    } catch {
      // Refresh network failure: fall back to normal redirect
    }
  }

  // Role is taken ONLY from the session token payload — never from the JS-writable tp_role cookie.
  const effectiveRole = (payload?.role ? String(payload.role) : '').toLowerCase().trim() || null;

  const isAuthenticated = Boolean(
    token &&
    payload &&
    (!payload.type || payload.type === 'access') &&
    effectiveRole &&
    !isExpired
  );

  // Logged-in staff landing on '/' or '/login' go straight to the console.
  const isAuthLandingPath = pathname === '/' || pathname === '/login';
  const isExplicitLogout = pathname === '/login' && request.nextUrl.searchParams.has('logout');

  if (isAuthenticated && isAuthLandingPath && !isExplicitLogout) {
    const destination = '/super-admin';
    if ((pathname as string) !== destination) {
      const redirectRes = NextResponse.redirect(new URL(destination, request.url));
      for (const c of newSetCookies) redirectRes.headers.append('set-cookie', c);
      return redirectRes;
    }
  }

  // Public and unknown paths fall through so /login renders and unknown URLs 404.
  if (!isProtectedPath(pathname)) {
    const res = NextResponse.next();
    if (isExplicitLogout) {
      clearAuthCookies(res);
    }
    for (const c of newSetCookies) res.headers.append('set-cookie', c);
    return res;
  }

  if (!isAuthenticated) {
    return redirectToLogin(request, isExpired);
  }

  // Super Admin route protection: verified role super_admin (with optional environment allowlist if set)
  const defaultAdminEmails = ['admin@progeni.live'];
  // Both lists matter: SUPER_ADMIN_EMAILS is the explicit allowlist, while
  // PRIMARY_SUPER_ADMIN_EMAIL identifies the bootstrap owner. Union them so a
  // valid super admin is never bounced just because only one variable is set.
  const allowedAdminEmailsStr = [process.env.SUPER_ADMIN_EMAILS, process.env.PRIMARY_SUPER_ADMIN_EMAIL]
    .filter(Boolean)
    .join(',');
  const allowedAdminEmails = allowedAdminEmailsStr
    ? Array.from(new Set([...defaultAdminEmails, ...allowedAdminEmailsStr.split(',').map((e) => e.trim().toLowerCase()).filter(Boolean)]))
    : defaultAdminEmails;
  const email = String(payload?.email || '').toLowerCase().trim();
  const isEmailAllowed = allowedAdminEmails.includes(email);

  if (effectiveRole !== 'super_admin' || !isEmailAllowed) {
    const loginUrl = new URL('/login', request.url);
    loginUrl.searchParams.set('next', request.nextUrl.pathname + request.nextUrl.search);
    loginUrl.searchParams.set('error', 'unauthorized_admin');
    const response = NextResponse.redirect(loginUrl);
    clearAuthCookies(response);
    return response;
  }

  const response = NextResponse.next();
  for (const c of newSetCookies) {
    response.headers.append('set-cookie', c);
  }
  return response;
}

export const config = {
  // Run on every page except static assets, next internals, and the /api proxy
  matcher: [
    '/((?!api/|_next/|favicon.ico|robots.txt|sitemap.xml|manifest.webmanifest|.*\\.(?:svg|png|jpg|jpeg|gif|webp|avif|ico|css|js|map|txt|xml|json|webmanifest|woff|woff2|ttf|otf|mp4|webm|mp3|wav)$).*)',
  ],
};

export default proxy;
