/**
 * Admin cookie namespace (src/lib/cookie-namespace.ts).
 *
 * Security-relevant: the admin jar must never write to the same cookie names
 * as the candidate/recruiter app on the same host, while the Flask backend must
 * only ever see the canonical tp_* names.
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';

import {
  ADMIN_AUTH_COOKIES,
  ADMIN_COOKIE_PREFIX,
  toBackendCookieHeader,
  toBackendCookieName,
  toBrowserCookieName,
  toBrowserSetCookie,
} from '../cookie-namespace';

test('browser cookie names are namespaced and backend names are canonical', () => {
  assert.equal(toBackendCookieName(`${ADMIN_COOKIE_PREFIX}session`), 'tp_session');
  assert.equal(toBackendCookieName(`${ADMIN_COOKIE_PREFIX}refresh`), 'tp_refresh');
  assert.equal(toBackendCookieName('tp_session'), 'tp_session'); // already canonical
  assert.equal(toBrowserCookieName('tp_session'), `${ADMIN_COOKIE_PREFIX}session`);
  assert.equal(toBrowserCookieName('tp_role'), `${ADMIN_COOKIE_PREFIX}role`);
  // Non-auth cookies are untouched in both directions.
  assert.equal(toBrowserCookieName('_ga'), '_ga');
  assert.equal(toBackendCookieName('_ga'), '_ga');
});

test('request Cookie header is rewritten to canonical names', () => {
  const header = `${ADMIN_COOKIE_PREFIX}session=abc; ${ADMIN_COOKIE_PREFIX}role=super_admin; _ga=GA1`;
  assert.equal(toBackendCookieHeader(header), 'tp_session=abc; tp_role=super_admin; _ga=GA1');
  assert.equal(toBackendCookieHeader(''), '');
});

test('Set-Cookie headers keep their attributes', () => {
  const raw = 'tp_session=abc123; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=3600';
  assert.equal(
    toBrowserSetCookie(raw),
    `${ADMIN_COOKIE_PREFIX}session=abc123; Path=/; HttpOnly; Secure; SameSite=Lax; Max-Age=3600`
  );
  // Deletion headers (empty value + expiry) survive too.
  assert.equal(
    toBrowserSetCookie('tp_refresh=; Expires=Thu, 01 Jan 1970 00:00:00 GMT; Path=/'),
    `${ADMIN_COOKIE_PREFIX}refresh=; Expires=Thu, 01 Jan 1970 00:00:00 GMT; Path=/`
  );
  // Values containing '=' are preserved verbatim.
  assert.equal(
    toBrowserSetCookie('tp_session=a=b=c; Path=/'),
    `${ADMIN_COOKIE_PREFIX}session=a=b=c; Path=/`
  );
});

test('admin auth cookie names are all namespaced', () => {
  for (const name of Object.values(ADMIN_AUTH_COOKIES)) {
    assert.ok(name.startsWith(ADMIN_COOKIE_PREFIX), name);
  }
});
