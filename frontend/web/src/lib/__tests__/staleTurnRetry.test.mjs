import assert from 'node:assert/strict';
import test from 'node:test';

import {
  MAX_STALE_TURN_RETRIES,
  shouldRetryStaleTurn,
} from '../interview/staleTurnRetry.ts';

test('QUESTION_STALE retries up to the cap', () => {
  assert.equal(shouldRetryStaleTurn('QUESTION_STALE', 0), true);
  assert.equal(shouldRetryStaleTurn('QUESTION_STALE', MAX_STALE_TURN_RETRIES - 1), true);
  assert.equal(shouldRetryStaleTurn('QUESTION_STALE', MAX_STALE_TURN_RETRIES), false);
  assert.equal(shouldRetryStaleTurn('QUESTION_STALE', MAX_STALE_TURN_RETRIES + 3), false);
});

test('other errors never retry', () => {
  assert.equal(shouldRetryStaleTurn(undefined, 0), false);
  assert.equal(shouldRetryStaleTurn(null, 0), false);
  assert.equal(shouldRetryStaleTurn('TTS_UNAVAILABLE', 0), false);
  assert.equal(shouldRetryStaleTurn('RATE_LIMITED', 0), false);
});
