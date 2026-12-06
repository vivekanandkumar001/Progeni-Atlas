import type { Page } from '@playwright/test';

export type E2ERole = 'candidate' | 'recruiter';

/**
 * Builds a structurally valid, non-expired JWT string accepted by the Edge
 * `proxy.ts` router for deterministic client-side E2E testing.
 */
export function createDummyJwt(role: E2ERole, email = `${role}@progeni.live`): string {
  const header = Buffer.from(JSON.stringify({ alg: 'HS256', typ: 'JWT' })).toString('base64url');
  const payload = Buffer.from(
    JSON.stringify({
      sub: `e2e-${role}-001`,
      email,
      role,
      type: 'access',
      exp: Math.floor(Date.now() / 1000) + 3600,
    })
  ).toString('base64url');
  return `${header}.${payload}.e2e_dummy_signature`;
}

/**
 * Seeds the `tp_session` cookie and stubs `/api/auth/me` so `proxy.ts` and
 * `<RoleGate>` admit the browser into authenticated role trees without a live backend.
 */
export async function authenticateAs(
  page: Page,
  role: E2ERole,
  baseURL = process.env.PLAYWRIGHT_BASE_URL || 'http://127.0.0.1:3105'
): Promise<void> {
  const email = role === 'recruiter' ? 'recruiter@progeni.live' : 'candidate@progeni.live';
  const fullName = role === 'recruiter' ? 'Maya Patel' : 'Aarav Sharma';
  const userId = `e2e-${role}-001`;
  const token = createDummyJwt(role, email);
  const origin = new URL(baseURL).origin;

  page.on('pageerror', (err) => {
    console.error(`[E2E pageerror] ${err.message}\n${err.stack || ''}`);
  });
  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      console.error(`[E2E console.error] ${msg.text()}`);
    }
  });

  await page.context().addCookies([
    { name: 'tp_session', value: token, url: origin },
    { name: 'tp_role', value: role, url: origin },
  ]);

  await page.route('**/api/auth/me', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        id: userId,
        email,
        role,
        full_name: fullName,
        user: {
          id: userId,
          email,
          role,
          full_name: fullName,
        },
      }),
    });
  });

  await page.route('**/api/auth/refresh', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ success: true }),
    });
  });
}
