import { expect, type Page } from '@playwright/test';

/**
 * Canonical package fixture mirroring the public /api/packages contract
 * so E2E smoke and accessibility suites remain deterministic without a live backend.
 */
export const PUBLIC_PACKAGES_FIXTURE = [
  {
    id: 'pack_free_starter',
    name: 'Free Starter',
    price: 0,
    credits: 20,
    included_interviews: 1,
    target_audience: 'individual',
    billing_period: 'one_time',
    description: 'Try your first full AI technical screening round free.',
    popular: false,
    active: true,
    status: 'published',
  },
  {
    id: 'pack_starter_49',
    name: 'Starter Pack',
    price: 49,
    credits: 100,
    included_interviews: 2,
    target_audience: 'individual',
    billing_period: 'one_time',
    description: 'Focused mock rounds with adaptive follow-up questions.',
    popular: false,
    active: true,
    status: 'published',
  },
  {
    id: 'pack_placement_199',
    name: 'Placement Pro',
    price: 199,
    credits: 500,
    included_interviews: 10,
    target_audience: 'individual',
    billing_period: 'one_time',
    description: 'Complete interview preparation pack with full scorecards.',
    popular: true,
    active: true,
    status: 'published',
  },
  {
    id: 'pack_recruiter_growth',
    name: 'Growth Team',
    price: 999,
    credits: 1000,
    included_interviews: 40,
    included_recruiter_seats: 5,
    target_audience: 'organization',
    billing_period: 'one_time',
    description: 'Automated technical screening for hiring teams.',
    popular: true,
    active: true,
    status: 'published',
  },
] as const;

/**
 * Intercepts public API requests with deterministic fixtures unless
 * PLAYWRIGHT_LIVE_API=1 is explicitly set.
 */
export async function setupPublicApiRoutes(page: Page): Promise<void> {
  if (process.env.PLAYWRIGHT_LIVE_API === '1') return;

  await page.route('**/api/auth/me', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: 'null',
    });
  });

  await page.route('**/api/packages', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        success: true,
        packages: PUBLIC_PACKAGES_FIXTURE,
        items: PUBLIC_PACKAGES_FIXTURE,
        total: PUBLIC_PACKAGES_FIXTURE.length,
      }),
    });
  });

  await page.route('**/api/careers/openings', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({
        success: true,
        jobs: [],
      }),
    });
  });
}

export interface RuntimeErrorTracker {
  consoleErrors: string[];
  pageErrors: string[];
  assertNoErrors: () => void;
}

/**
 * Attaches listeners for browser console errors and uncaught page errors.
 */
export function trackRuntimeErrors(page: Page): RuntimeErrorTracker {
  const consoleErrors: string[] = [];
  const pageErrors: string[] = [];

  page.on('console', (msg) => {
    if (msg.type() === 'error') {
      consoleErrors.push(msg.text());
    }
  });

  page.on('pageerror', (err) => {
    pageErrors.push(err.message);
  });

  return {
    consoleErrors,
    pageErrors,
    assertNoErrors: () => {
      expect(pageErrors, `Uncaught page errors: ${pageErrors.join(' | ')}`).toEqual([]);
      expect(consoleErrors, `Console errors: ${consoleErrors.join(' | ')}`).toEqual([]);
    },
  };
}
