import assert from 'node:assert/strict';
import test from 'node:test';

import { isLastTurn } from '../interview/turnPlan.ts';

test('the final planned turn is detected', () => {
  assert.equal(isLastTurn(6, 6), true);
  assert.equal(isLastTurn(7, 6), true);
  assert.equal(isLastTurn(5, 6), false);
});

test('unknown or invalid plan values are never treated as the last turn', () => {
  assert.equal(isLastTurn(undefined, 6), false);
  assert.equal(isLastTurn(6, undefined), false);
  assert.equal(isLastTurn(1, 0), false);
  assert.equal(isLastTurn(Number.NaN, 6), false);
});
