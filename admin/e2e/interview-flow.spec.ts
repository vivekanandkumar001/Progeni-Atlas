import { test, expect } from '@playwright/test';

function makeCandidateJwt(): string {
  const header = Buffer.from(JSON.stringify({ alg: 'HS256', typ: 'JWT' })).toString('base64url');
  const payload = Buffer.from(
    JSON.stringify({
      sub: 'cand-e2e-1',
      user_id: 'cand-e2e-1',
      email: 'candidate.e2e@progeni.test',
      role: 'candidate',
      status: 'active',
      exp: 4102444800,
    }),
  ).toString('base64url');
  return `${header}.${payload}.e2e-signature`;
}

test.describe('Candidate Core Interview E2E Flow', () => {
  test('Auth login -> Lobby check -> /room-agent WebSocket -> Code editor run -> Session completion', async ({
    page,
    context,
  }) => {
    const sessionId = 'sess-e2e-1';
    const token = makeCandidateJwt();

    const apiEvents = {
      login: false,
      lobbyCheckin: false,
      audioToken: false,
      codeRun: false,
      finish: false,
    };
    const wsClientMessages: string[] = [];
    let wsBinaryFrames = 0;

    // Mock /ws/interview/sess-e2e-1 realtime agent WebSocket directly in the browser context
    await page.routeWebSocket(new RegExp(`/ws/interview/${sessionId}`), (ws) => {
      ws.send(
        JSON.stringify({
          type: 'hello_ack',
          session_id: sessionId,
          server_time_ms: Date.now(),
          state: 'QUESTION_READY',
          resumed: false,
          resume_token: 'resume-e2e-tok',
          next_expected: 0,
        }),
      );

      ws.onMessage((raw) => {
        if (typeof raw !== 'string') {
          wsBinaryFrames += 1;
          return;
        }
        try {
          const msg = JSON.parse(raw) as { type?: string };
          if (msg.type) wsClientMessages.push(msg.type);

          if (msg.type === 'start_turn') {
            ws.send(
              JSON.stringify({
                type: 'state',
                state: 'SPEAKING',
              }),
            );
            ws.send(
              JSON.stringify({
                type: 'final_transcript',
                text: 'Walk me through consistent hashing with virtual nodes.',
              }),
            );
          }
        } catch {
          // Ignore non-JSON control payloads
        }
      });
    });

    // Unified deterministic API route handler covering Next.js /api proxy endpoints
    await page.route('**/api/**', async (route) => {
      const url = new URL(route.request().url());
      const path = url.pathname;
      const method = route.request().method();

      if (path === '/api/auth/login' && method === 'POST') {
        apiEvents.login = true;
        await context.addCookies([
          {
            name: 'tp_session',
            value: token,
            url: 'http://127.0.0.1:3105',
            httpOnly: false,
            sameSite: 'Lax',
          },
          {
            name: 'tp_role',
            value: 'candidate',
            url: 'http://127.0.0.1:3105',
            httpOnly: false,
            sameSite: 'Lax',
          },
        ]);
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            token,
            access_token: token,
            redirectUrl: '/candidate/dashboard',
            user: {
              id: 'cand-e2e-1',
              name: 'E2E Candidate',
              email: 'candidate.e2e@progeni.test',
              role: 'candidate',
              status: 'active',
            },
          }),
        });
      }

      if (path === '/api/auth/me') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            id: 'cand-e2e-1',
            name: 'E2E Candidate',
            email: 'candidate.e2e@progeni.test',
            role: 'candidate',
            status: 'active',
          }),
        });
      }

      if (path === '/api/ping') {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ ok: true }),
        });
      }

      if (path === `/api/interview/${sessionId}/state`) {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            session_id: sessionId,
            state: 'CREATED',
            status: 'scheduled',
            mode: 'practice',
            turn_index: 1,
            total_turns: 3,
            question_id: 'q-e2e-1',
            question: 'Explain consistent hashing and how virtual nodes prevent hot shards.',
            voice_agent: true,
            legacy_room_enabled: false,
            job_title: 'Senior Backend Engineer',
            candidate_name: 'E2E Candidate',
            language: 'en',
            history: [],
          }),
        });
      }

      if (path === `/api/v1/interview-sessions/${sessionId}/lobby-info`) {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            jobRole: 'Senior Backend Engineer',
            companyName: 'Progeni Labs',
            candidateName: 'E2E Candidate',
            durationMinutes: 10,
            hasResume: true,
            resumeFileName: 'e2e_resume.pdf',
            resumeKeyHighlights: ['Python, FastAPI, Redis, MongoDB'],
            resumeHighlightsSource: 'resume',
            billing: {
              ratePerMinuteCredits: 0.5,
              chargingEnabled: true,
              isDemoEligible: false,
              candidateWalletBalance: 50,
            },
          }),
        });
      }

      if (path === `/api/v1/interview-sessions/${sessionId}/candidate-media-token`) {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            livekitUrl: null,
            jwt: null,
            status: 'local_mock_mode',
          }),
        });
      }

      if (path === `/api/v1/interview-sessions/${sessionId}/lobby-checkin`) {
        apiEvents.lobbyCheckin = true;
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            roomToken: 'room-e2e-tok',
            targetUrl: `/candidate/interview/${sessionId}/room-agent`,
          }),
        });
      }

      if (path === `/api/interview/${sessionId}/audio-token`) {
        apiEvents.audioToken = true;
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            token: 'audio-e2e-tok',
            ws_url: 'ws://127.0.0.1:3105',
          }),
        });
      }

      if (path === `/api/interview/${sessionId}/recording/presign`) {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: false,
            mode: 'chunked_fallback',
            uploadUrl: null,
          }),
        });
      }

      if (
        path === `/api/interview/${sessionId}/recording/chunk` ||
        path === `/api/interview/${sessionId}/recording/finalize`
      ) {
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({ success: true }),
        });
      }

      if (path === `/api/v1/interview-sessions/${sessionId}/code-run` && method === 'POST') {
        apiEvents.codeRun = true;
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            status: 'Accepted',
            stdout: 'E2E_CODE_RUN_OK',
            stderr: '',
            executionTimeMs: 14,
            passedCount: 2,
            totalCount: 2,
          }),
        });
      }

      if (path === `/api/interview/${sessionId}/finish` && method === 'POST') {
        apiEvents.finish = true;
        return route.fulfill({
          status: 200,
          contentType: 'application/json',
          body: JSON.stringify({
            success: true,
            status: 'completed',
            report_url: `/candidate/interview/${sessionId}/report`,
          }),
        });
      }

      return route.fulfill({
        status: 200,
        contentType: 'application/json',
        body: JSON.stringify({ ok: true, items: [], sessions: [] }),
      });
    });

    // 1. Auth login
    await page.goto('/login');
    await page.fill('#login-email', 'candidate.e2e@progeni.test');
    await page.fill('#login-password', 'StrongPass123!');
    await Promise.all([
      page.waitForURL(/\/candidate\/dashboard/, { timeout: 15000 }),
      page.getByRole('button', { name: /Sign in securely/i }).click(),
    ]);
    expect(apiEvents.login).toBe(true);

    // 2. Lobby check -> navigates to /room-agent
    await page.goto(`/candidate/interview/${sessionId}/lobby`);
    const enableMediaBtn = page.getByRole('button', {
      name: /Enable Camera, Microphone & Interview Audio/i,
    });
    await expect(enableMediaBtn).toBeVisible({ timeout: 15000 });
    await enableMediaBtn.click();

    await page.locator('input[type="checkbox"]').check();
    const enterRoomBtn = page.getByRole('button', { name: /Enter Video Interview Room/i });
    await expect(enterRoomBtn).toBeEnabled({ timeout: 15000 });

    await Promise.all([
      page.waitForURL(new RegExp(`/candidate/interview/${sessionId}/room-agent`), {
        timeout: 15000,
      }),
      enterRoomBtn.click(),
    ]);
    expect(apiEvents.lobbyCheckin).toBe(true);

    // 3. /room-agent WebSocket connection + start_turn handshake
    const startBtn = page.getByRole('button', { name: /Start Realtime Interview/i });
    await expect(startBtn).toBeVisible({ timeout: 15000 });
    await startBtn.click();

    await expect(page.getByText(/Socket:\s*connected/i)).toBeVisible({ timeout: 15000 });
    await expect(
      page.getByText(/Walk me through consistent hashing with virtual nodes\./i),
    ).toBeVisible({ timeout: 15000 });
    expect(apiEvents.audioToken).toBe(true);
    expect(wsClientMessages).toContain('memory');
    expect(wsClientMessages).toContain('start_turn');
    await expect.poll(() => wsBinaryFrames).toBeGreaterThan(0);

    // 4. Code editor run
    await page.getByRole('button', { name: /Code Sandbox \(Judge0\)/i }).click();
    const runTestsBtn = page.getByRole('button', { name: /Run Tests/i });
    await expect(runTestsBtn).toBeVisible({ timeout: 15000 });
    await runTestsBtn.click();
    await expect(page.getByText(/E2E_CODE_RUN_OK/)).toBeVisible({ timeout: 15000 });
    expect(apiEvents.codeRun).toBe(true);

    // 5. Session completion -> routes to /report
    const endBtn = page.getByRole('button', { name: /End Interview/i });
    await Promise.all([
      page.waitForURL(new RegExp(`/candidate/interview/${sessionId}/report`), {
        timeout: 15000,
      }),
      endBtn.click(),
    ]);
    expect(apiEvents.finish).toBe(true);
  });
});
