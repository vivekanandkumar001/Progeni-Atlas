import { expect, test } from '@playwright/test';
import { setupPublicApiRoutes } from './helpers/public-api';

const PROTECTED_ROLE_ROUTES = [
  '/candidate/dashboard',
  '/candidate/wallet',
  '/recruiter/dashboard',
  '/super-admin',
] as const;

test.describe('Role-Based Auth Redirects & Anonymous 404 Routing', () => {
  test.beforeEach(async ({ page }) => {
    await setupPublicApiRoutes(page);
  });

  for (const protectedRoute of PROTECTED_ROLE_ROUTES) {
    test(`redirects unauthenticated visitor on ${protectedRoute} to /login?next=...`, async ({ page }) => {
      await page.goto(protectedRoute, { waitUntil: 'domcontentloaded' });

      const currentUrl = new URL(page.url());
      expect(currentUrl.pathname).toBe('/login');
      expect(currentUrl.searchParams.get('next')).toBe(protectedRoute);

      await expect(
        page.getByRole('heading', { level: 1, name: /Better interviews\.\s*Smarter decisions\./i })
      ).toBeVisible();
    });
  }

  test('serves a 404 Not Found page for unknown public routes instead of redirecting to /login', async ({ page }) => {
    const unknownPath = '/this-route-does-not-exist-qa';
    const response = await page.goto(unknownPath, { waitUntil: 'domcontentloaded' });

    expect(response, 'Expected an HTTP response for the unknown route').not.toBeNull();
    expect(response!.status()).toBe(404);

    const currentUrl = new URL(page.url());
    expect(currentUrl.pathname).toBe(unknownPath);
    expect(currentUrl.pathname).not.toBe('/login');

    await expect(page.getByRole('heading', { level: 1, name: /Page not found/i })).toBeVisible();
    await expect(page.getByRole('link', { name: /Go home/i })).toHaveAttribute('href', '/');
  });
});
