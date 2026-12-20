/**
 * Admin cookie namespace.
 *
 * Cookies are scoped to the host, not the port, so on a shared host (dev
 * `localhost`, or any single-domain deployment) signing in to the admin console
 * would overwrite a candidate/recruiter session and vice versa. The admin app
 * therefore keeps its auth cookies under `tp_admin_*`:
 *
 *   browser  ->  tp_admin_session / tp_admin_role / tp_admin_refresh / tp_admin_email
 *   backend  <-  tp_session / tp_role / tp_refresh / tp_email (canonical names)
 *
 * Only the Next proxy boundary translates; the Flask API never sees the prefix.
 */

export const ADMIN_COOKIE_PREFIX = 'tp_admin_';

export const ADMIN_AUTH_COOKIES = {
  session: `${ADMIN_COOKIE_PREFIX}session`,
  role: `${ADMIN_COOKIE_PREFIX}role`,
  refresh: `${ADMIN_COOKIE_PREFIX}refresh`,
  email: `${ADMIN_COOKIE_PREFIX}email`,
} as const;

/** Browser-facing name -> the name the Flask backend expects. */
export function toBackendCookieName(name: string): string {
  const clean = name.trim();
  return clean.startsWith(ADMIN_COOKIE_PREFIX) ? `tp_${clean.slice(ADMIN_COOKIE_PREFIX.length)}` : clean;
}

/** Backend name -> the name this app keeps in the browser jar. */
export function toBrowserCookieName(name: string): string {
  const clean = name.trim();
  if (!clean.startsWith('tp_') || clean.startsWith(ADMIN_COOKIE_PREFIX)) return clean;
  return `${ADMIN_COOKIE_PREFIX}${clean.slice('tp_'.length)}`;
}

/** Rewrite a Cookie request header into the backend's canonical names. */
export function toBackendCookieHeader(header: string): string {
  if (!header) return header;
  return header
    .split(';')
    .map((part) => {
      const eq = part.indexOf('=');
      if (eq === -1) return part.trim();
      return `${toBackendCookieName(part.slice(0, eq))}=${part.slice(eq + 1)}`;
    })
    .filter(Boolean)
    .join('; ');
}

/** Rewrite one Set-Cookie header into the admin namespace (attributes kept). */
export function toBrowserSetCookie(header: string): string {
  if (!header) return header;
  const semi = header.indexOf(';');
  const pair = semi === -1 ? header : header.slice(0, semi);
  const attributes = semi === -1 ? '' : header.slice(semi);
  const eq = pair.indexOf('=');
  if (eq === -1) return header;
  return `${toBrowserCookieName(pair.slice(0, eq))}=${pair.slice(eq + 1)}${attributes}`;
}
