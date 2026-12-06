import { expect, test } from '@playwright/test';
import { authenticateAs } from './helpers/auth-session';
import { PUBLIC_PACKAGES_FIXTURE } from './helpers/public-api';

const TEST_SESSION_ID = 'test-session-e2e';

test.describe('Authenticated Role Journeys, Custom IDE & Forensics', () => {
  test('Candidate Pricing -> Wallet deep-link preselects pack, keeps single Add Credits CTA, and renders Credit Statement', async ({
    page,
    baseURL,
  }) => {
    await authenticateAs(page, 'candidate', baseURL);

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

    await page.route('**/api/billing/wallet', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          wallet: {
            availableCredits: 120,
            availableCreditsWhole: 120,
            paidCredits: 100,
            promotionalCredits: 20,
            consumedCredits: 30,
            ratePerMinuteCredits: 2,
          },
        }),
      });
    });

    await page.route('**/api/billing/wallet/transactions*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          transactions: [
            {
              id: 'tx-e2e-1',
              txRef: 'TXN-E2E-001',
              type: 'CREDIT',
              title: 'Starter Pack Top-Up',
              reason: 'UPI Recharge',
              amountCredits: 100,
              balanceAfter: 120,
              status: 'COMPLETED',
              createdAt: '2026-12-01T10:00:00Z',
            },
          ],
          summary: {
            availableCredits: 120,
            totalCredited: 120,
            totalDebited: 0,
            count: 1,
          },
        }),
      });
    });

    await page.route('**/api/candidate/profile', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          id: 'e2e-candidate-001',
          fullName: 'Aarav Sharma',
          email: 'candidate@progeni.live',
          is_email_verified: true,
        }),
      });
    });

    await page.route('**/api/candidate/notifications*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ notifications: [] }),
      });
    });

    await page.route('**/api/billing/razorpay/config*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ configured: false }),
      });
    });

    await page.goto('/candidate/wallet?pack=pack_starter_49', { waitUntil: 'domcontentloaded' });

    await expect(
      page.getByRole('heading', { level: 1, name: /Interview Credits & Passbook/i })
    ).toBeVisible();

    // H12/H14: Single Add Credits CTA + Credit Statement rendered cleanly
    const addCreditsButtons = page.getByRole('button', { name: /^Add Credits$/i });
    await expect(addCreditsButtons).toHaveCount(1);

    await expect(page.getByRole('heading', { name: /Credit Statement/i })).toBeVisible();
    await expect(page.getByText('TXN-E2E-001')).toBeVisible();

    // Deep-link ?pack=pack_starter_49 auto-opens Recharge Modal with pack_starter_49 (₹49 / 100 Credits) preselected
    await expect(page.getByRole('heading', { name: /Add Interview Credits/i })).toBeVisible();
    await expect(page.getByRole('button', { name: /Pay ₹49\.00 via UPI/i })).toBeVisible();
    await expect(page.getByText(/You will receive\s+100 Credits/i)).toBeVisible();
  });

  test('Candidate Profile validates empty Add Skill and executes DPDP Biometric Purge', async ({
    page,
    baseURL,
  }) => {
    await authenticateAs(page, 'candidate', baseURL);

    let purgeRequested = false;

    await page.route('**/api/candidate/profile', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          id: 'e2e-candidate-001',
          fullName: 'Aarav Sharma',
          email: 'candidate@progeni.live',
          is_email_verified: true,
          skillsSummary: ['TypeScript', 'Python'],
        }),
      });
    });

    await page.route('**/api/candidate/resume', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: '[]' });
    });

    await page.route('**/api/candidate/skills', async (route) => {
      await route.fulfill({ status: 200, contentType: 'application/json', body: '[]' });
    });

    await page.route('**/api/candidate/skills/suggestions', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify(['GraphQL']),
      });
    });

    await page.route('**/api/candidate/notifications*', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ notifications: [] }),
      });
    });

    await page.route('**/api/billing/wallet', async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true, wallet: { availableCredits: 100, availableCreditsWhole: 100 } }),
      });
    });

    await page.route('**/api/candidate/privacy/purge-data', async (route) => {
      expect(route.request().method()).toBe('POST');
      purgeRequested = true;
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          success: true,
          report: {
            video_recordings_deleted: 2,
            proctoring_events_deleted: 7,
            resume_embeddings_deleted: 3,
            sessions_redacted: 4,
          },
        }),
      });
    });

    await page.goto('/candidate/profile', { waitUntil: 'domcontentloaded' });

    // Empty skill validation check
    const addSkillBtn = page.getByRole('button', { name: /Add Skill/i });
    await expect(addSkillBtn).toBeVisible();
    await addSkillBtn.click();
    await expect(page.getByText('Enter a skill first.')).toBeVisible();

    // DPDP Biometric Purge confirmation -> report counts
    await page.getByRole('button', { name: /Purge Biometric & Recording Data/i }).click();
    await expect(page.getByText('Confirm Permanent Erasure:')).toBeVisible();
    await page.getByRole('button', { name: /Yes, Permanently Purge/i }).click();

    await expect.poll(() => purgeRequested).toBe(true);
    await expect(page.getByText('Biometric Data Permanently Purged')).toBeVisible();
    await expect(page.getByText(/Video Streams:\s*2/)).toBeVisible();
    await expect(page.getByText(/Proctoring Events:\s*7/)).toBeVisible();
    await expect(page.getByText(/Vector Embeddings:\s*3/)).toBeVisible();
    await expect(page.getByText(/Sessions Redacted:\s*4/)).toBeVisible();
  });

  test('Candidate Interview Room opens Code Sandbox Custom Test Cases and prints mocked output', async ({
    page,
    baseURL,
  }) => {
    await authenticateAs(page, 'candidate', baseURL);

    let capturedCodeRunBody: Record<string, unknown> | null = null;

    await page.route(`**/api/interview/${TEST_SESSION_ID}/**`, async (route) => {
      const url = route.request().url();
      if (url.endsWith('/state')) {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            session_id: TEST_SESSION_ID,
            state: 'LISTENING',
            status: 'in_progress',
            mode: 'practice',
            turn_index: 1,
            total_turns: 5,
            current_stage: 'Live Coding',
            stages: ['Introduction', 'Technical Probe', 'Live Coding', 'System Design', 'Wrap-Up'],
            question: 'Implement twoSum(nums, target) in Python.',
            question_id: 'q-e2e-1',
            remaining_seconds: 1200,
            question_remaining_seconds: 300,
          }),
        });
        return;
      }
      if (url.includes('/proctoring/events')) {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ warningCount: 0, flagged: false }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ ok: true, success: true }),
      });
    });

    await page.route(`**/api/v1/interview-sessions/${TEST_SESSION_ID}/**`, async (route) => {
      const url = route.request().url();
      if (url.endsWith('/room-data')) {
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            activeProblem: {
              id: 'prob-two-sum',
              title: 'Two Sum Challenge',
              difficulty: 'Medium',
              description: 'Return indices of two numbers that add up to target.',
              constraints: ['O(n) time complexity'],
              sampleCode: {
                python: 'def two_sum(nums, target):\n    return [0, 1]\n',
              },
            },
          }),
        });
        return;
      }
      if (url.endsWith('/code-run')) {
        capturedCodeRunBody = route.request().postDataJSON() as Record<string, unknown>;
        await route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            status: 'Custom Ran',
            mode: 'custom',
            stdout: '[0, 1]\nAll custom assertions passed!',
            time: '0.02',
            memory: 9120,
          }),
        });
        return;
      }
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ success: true }),
      });
    });

    await page.goto(`/candidate/interview/${TEST_SESSION_ID}/room`, { waitUntil: 'domcontentloaded' });

    const codeEditorTab = page.getByRole('button', { name: /Code Editor/i });
    await expect(codeEditorTab).toBeVisible();
    await codeEditorTab.click();

    await expect(page.getByText('Code Sandbox')).toBeVisible();
    await expect(page.getByText('Two Sum Challenge')).toBeVisible();

    await page.getByRole('button', { name: /Custom Test Cases/i }).click();
    const stdinArea = page.getByPlaceholder(/Type custom arguments or input lines/i);
    await expect(stdinArea).toBeVisible();
    await stdinArea.fill('nums = [2, 7, 11, 15]\ntarget = 9');

    await page.getByRole('button', { name: /Run Custom Test/i }).click();

    await expect(page.getByText('Test Execution Console')).toBeVisible();
    await expect(page.getByText('Custom Ran')).toBeVisible();
    await expect(page.getByText(/All custom assertions passed!/i)).toBeVisible();

    expect(capturedCodeRunBody).toMatchObject({
      mode: 'custom',
      custom_input: 'nums = [2, 7, 11, 15]\ntarget = 9',
    });
  });

  test('Recruiter Recording Playback renders Question Jump pills and Keystroke Time-Travel paste anomaly badge', async ({
    page,
    baseURL,
  }) => {
    await authenticateAs(page, 'recruiter', baseURL);

    await page.route(`**/api/v1/interview-sessions/${TEST_SESSION_ID}/recording`, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          status: 'unavailable',
          playbackUrl: null,
          durationSec: 420,
          questionBookmarks: [
            { turn_index: 1, timestamp: 12, question: 'Explain idempotency keys.' },
            { turn_index: 2, timestamp: 95, question: 'Implement token bucket.' },
          ],
          codeTimeline: [
            {
              turnIndex: 1,
              language: 'python',
              question: 'Implement allow_request helper.',
              code: 'def allow_request(user_id):\n    return True',
              telemetry: {
                keystrokeCount: 42,
                pasteCount: 0,
                totalPastedChars: 0,
              },
            },
            {
              turnIndex: 2,
              language: 'python',
              question: 'Optimize token bucket refill.',
              code: 'class TokenBucket:\n    def refill(self):\n        pass',
              telemetry: {
                keystrokeCount: 15,
                pasteCount: 2,
                totalPastedChars: 145,
              },
            },
          ],
        }),
      });
    });

    await page.route(`**/api/v1/interview-sessions/${TEST_SESSION_ID}/report`, async (route) => {
      await route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({
          sessionId: TEST_SESSION_ID,
          candidate: { fullName: 'Aarav Sharma', email: 'candidate@progeni.live' },
          jobContext: { roleTitle: 'Senior Backend Engineer', companyName: 'Progeni Labs' },
          verificationDossierId: 'TP-E2E-9001',
          overallScore: 86,
          hiringRecommendation: 'HIRE',
          turnReviews: [],
        }),
      });
    });

    await page.goto(`/recruiter/interview/${TEST_SESSION_ID}/recording`, {
      waitUntil: 'domcontentloaded',
    });

    // Question Timeline Jump pills
    await expect(page.getByText('Question Timeline Jump')).toBeVisible();
    await expect(page.getByRole('button', { name: /Q1 \(00:12\)/i })).toBeVisible();
    await expect(page.getByRole('button', { name: /Q2 \(01:35\)/i })).toBeVisible();

    // IDE Keystroke Time-Travel & Code Evolution + Paste Anomaly Forensics
    await expect(
      page.getByRole('heading', { name: /IDE Keystroke Time-Travel & Code Evolution/i })
    ).toBeVisible();
    await expect(page.getByText('2 Code Snapshots')).toBeVisible();
    await expect(page.getByText('42 Keystrokes')).toBeVisible();
    await expect(page.getByText('def allow_request(user_id):')).toBeVisible();

    const turn2Button = page.getByRole('button', { name: /Turn 2/i });
    await expect(turn2Button).toContainText('2 paste');
    await turn2Button.click();

    await expect(page.getByText('15 Keystrokes')).toBeVisible();
    await expect(page.getByText('2 Pastes (145 chars)')).toBeVisible();
    await expect(page.getByText('class TokenBucket:')).toBeVisible();
  });
});
