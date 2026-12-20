import { test } from 'node:test';
import assert from 'node:assert/strict';

import {
  applyExperienceGate,
  describeExperienceGate,
  isExperienceSnapshot,
  normalizeStage,
} from '../interview/experience';

const snapshot = (overrides = {}) => ({
  sessionId: 'sess-1',
  stage: 'interview',
  gate: 'open',
  policy: 'recoverable',
  scoreMultiplier: 1,
  experienceScore: 100,
  blockedBy: [],
  capabilities: {},
  eventCount: 0,
  updatedAtMs: 1,
  ...overrides,
});

test('stage normalization treats coding stages as sandbox-critical', () => {
  assert.equal(normalizeStage('Live Coding'), 'coding');
  assert.equal(normalizeStage('Introduction'), 'interview');
});

test('a paused gate zeroes the displayed score but keeps the reason', () => {
  const result = applyExperienceGate(
    82,
    snapshot({ gate: 'paused', scoreMultiplier: 0, experienceScore: 0, blockedBy: ['media'] }),
  );
  assert.equal(result.score, 0);
  assert.equal(result.experienceScore, 0);
  assert.equal(result.zeroed, true);
  assert.match(result.reason, /media/);
});

test('an open gate never changes a score', () => {
  const result = applyExperienceGate(82, snapshot());
  assert.equal(result.score, 82);
  assert.equal(result.zeroed, false);
});

test('a null score stays null - the gate never invents a score', () => {
  const result = applyExperienceGate(null, snapshot({ scoreMultiplier: 0 }));
  assert.equal(result.score, null);
});

test('gate copy distinguishes paused, degraded and open', () => {
  assert.equal(describeExperienceGate(snapshot()).tone, 'ok');
  assert.equal(describeExperienceGate(snapshot({ gate: 'degraded' })).tone, 'warn');
  assert.equal(
    describeExperienceGate(snapshot({ gate: 'paused', blockedBy: ['voice'] })).tone,
    'danger',
  );
});

test('snapshot guard accepts server payloads only', () => {
  assert.equal(isExperienceSnapshot(snapshot()), true);
  assert.equal(isExperienceSnapshot({ gate: 'made-up' }), false);
  assert.equal(isExperienceSnapshot(null), false);
});
