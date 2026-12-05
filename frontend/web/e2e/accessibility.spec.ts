import { expect, test } from '@playwright/test';
import { setupPublicApiRoutes } from './helpers/public-api';

const AXE_SCRIPT_PATH = require.resolve('axe-core/axe.min.js');
const WCAG_AA_TAGS = ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] as const;

interface AxeViolationNode {
  target: string[];
  failureSummary?: string;
}

interface AxeViolation {
  id: string;
  impact?: 'minor' | 'moderate' | 'serious' | 'critical' | null;
  description: string;
  help: string;
  helpUrl: string;
  nodes: AxeViolationNode[];
}

const AUDIT_PAGES = [
  {
    name: 'Home (/)',
    path: '/',
    readyLocator: (page: import('@playwright/test').Page) =>
      page.getByRole('heading', { level: 1, name: /Face your AI interview/i }),
  },
  {
    name: 'Pricing (/pricing)',
    path: '/pricing',
    readyLocator: (page: import('@playwright/test').Page) =>
      page.locator('a[href^="/candidate/wallet?pack="]').first(),
  },
] as const;

test.describe('WCAG 2.1 AA Accessibility Audits (axe-core)', () => {
  test.beforeEach(async ({ page }) => {
    await setupPublicApiRoutes(page);
  });

  for (const targetPage of AUDIT_PAGES) {
    test(`${targetPage.name} has 0 critical or serious WCAG 2.1 AA violations`, async ({ page }, testInfo) => {
      await page.goto(targetPage.path, { waitUntil: 'domcontentloaded' });
      await expect(targetPage.readyLocator(page)).toBeVisible();

      await page.addScriptTag({ path: AXE_SCRIPT_PATH });

      const violations = await page.evaluate(async (tags) => {
        const axeRuntime = (window as unknown as {
          axe?: {
            run: (
              context: Document,
              options: { runOnly: { type: string; values: string[] } }
            ) => Promise<{ violations: AxeViolation[] }>;
          };
        }).axe;

        if (!axeRuntime) {
          throw new Error('axe-core did not attach to window.axe');
        }

        const results = await axeRuntime.run(document, {
          runOnly: {
            type: 'tag',
            values: [...tags],
          },
        });

        return results.violations;
      }, [...WCAG_AA_TAGS]);

      const blockingViolations = violations.filter(
        (v) => v.impact === 'critical' || v.impact === 'serious'
      );

      if (blockingViolations.length > 0) {
        await testInfo.attach(`axe-violations-${targetPage.path.replace(/\W+/g, '_')}.json`, {
          body: JSON.stringify(blockingViolations, null, 2),
          contentType: 'application/json',
        });
      }

      const formattedViolations = blockingViolations.map((v) => {
        const targets = v.nodes.map((n) => n.target.join(' ')).join(', ');
        return `[${v.impact}] ${v.id}: ${v.help} (${v.helpUrl}) -> ${targets}`;
      });

      expect(
        blockingViolations,
        `WCAG 2.1 AA critical/serious violations on ${targetPage.path}:\n${formattedViolations.join('\n')}`
      ).toEqual([]);
    });
  }
});
