import { expect, test } from '@playwright/test';
import { setupPublicApiRoutes, trackRuntimeErrors } from './helpers/public-api';

const PUBLIC_PAGES = [
  {
    path: '/',
    heading: /Face your AI interview/i,
  },
  {
    path: '/pricing',
    heading: /Pocket-Friendly Practice Packs for Every Candidate/i,
  },
  {
    path: '/career',
    heading: /How we make hiring decisions clearer/i,
  },
  {
    path: '/contact',
    heading: /Let's Discuss Your Hiring Goals/i,
  },
  {
    path: '/ai-transparency',
    heading: /How the AI interviewer actually decides/i,
  },
] as const;

const CANONICAL_REDIRECTS = [
  {
    from: '/signup',
    expectedPath: '/register',
    heading: /Start Your AI Technical Interview/i,
  },
  {
    from: '/careers',
    expectedPath: '/career',
    heading: /How we make hiring decisions clearer/i,
  },
] as const;

test.describe('Public Smoke & Canonical Routes', () => {
  test.beforeEach(async ({ page }) => {
    await setupPublicApiRoutes(page);
  });

  for (const route of PUBLIC_PAGES) {
    test(`renders ${route.path} with zero console or page errors`, async ({ page }) => {
      const errors = trackRuntimeErrors(page);

      const response = await page.goto(route.path, { waitUntil: 'domcontentloaded' });
      expect(response, `Expected a response for ${route.path}`).not.toBeNull();
      expect(response!.status()).toBeLessThan(400);

      await expect(page.getByRole('heading', { level: 1, name: route.heading })).toBeVisible();
      await expect(page.locator('nav').first()).toBeVisible();
      await expect(page.locator('footer')).toBeVisible();

      errors.assertNoErrors();
    });
  }

  for (const redirectCase of CANONICAL_REDIRECTS) {
    test(`redirects ${redirectCase.from} to ${redirectCase.expectedPath} without errors`, async ({ page }) => {
      const errors = trackRuntimeErrors(page);

      const response = await page.goto(redirectCase.from, { waitUntil: 'domcontentloaded' });
      expect(response).not.toBeNull();
      expect(response!.status()).toBeLessThan(400);

      expect(new URL(page.url()).pathname).toBe(redirectCase.expectedPath);
      await expect(page.getByRole('heading', { level: 1, name: redirectCase.heading })).toBeVisible();

      errors.assertNoErrors();
    });
  }

  test('displays honest empty-state copy on /career when no openings are published', async ({ page }) => {
    const errors = trackRuntimeErrors(page);

    await page.goto('/career', { waitUntil: 'domcontentloaded' });

    await expect(page.getByRole('heading', { level: 1, name: /How we make hiring decisions clearer/i })).toBeVisible();
    await expect(page.getByText('No open roles are listed right now.')).toBeVisible();
    await expect(page.getByRole('heading', { name: 'No open roles listed' })).toBeVisible();
    await expect(
      page.getByText('We are not accepting applications through this page at the moment.')
    ).toBeVisible();
    await expect(page.getByRole('button', { name: /Apply Now/i })).toHaveCount(0);
    await expect(page.getByRole('link', { name: /Learn about Progeni/i })).toHaveAttribute('href', '/about');
    await expect(page.getByRole('link', { name: /Get in touch/i })).toHaveAttribute('href', '/contact');

    errors.assertNoErrors();
  });

  test('deep-links /pricing paid candidate Buy CTAs to /candidate/wallet?pack=...', async ({ page }) => {
    const errors = trackRuntimeErrors(page);

    await page.goto('/pricing', { waitUntil: 'domcontentloaded' });

    const paidBuyCtas = page.locator('a[href^="/candidate/wallet?pack="]');
    await expect(paidBuyCtas.first()).toBeVisible();

    const count = await paidBuyCtas.count();
    expect(count).toBeGreaterThanOrEqual(1);

    for (let i = 0; i < count; i += 1) {
      const cta = paidBuyCtas.nth(i);
      const href = await cta.getAttribute('href');
      const text = (await cta.innerText()).trim();

      expect(href).toMatch(/^\/candidate\/wallet\?pack=[^&\s]+$/);
      expect(text).toMatch(/^Buy .+ \(₹[\d,]+\)$/);
    }

    const firstHref = await paidBuyCtas.first().getAttribute('href');
    expect(firstHref).toBeTruthy();

    await paidBuyCtas.first().click();
    await page.waitForURL((url) => url.pathname === '/login' || url.pathname === '/candidate/wallet');

    const landedUrl = new URL(page.url());
    if (landedUrl.pathname === '/login') {
      expect(landedUrl.searchParams.get('next')).toBe(firstHref);
    } else {
      expect(`${landedUrl.pathname}${landedUrl.search}`).toBe(firstHref);
    }

    errors.assertNoErrors();
  });
});
