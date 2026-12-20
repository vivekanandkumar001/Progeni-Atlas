import assert from 'node:assert/strict';
import test from 'node:test';

import { alignMicSeq } from '../interview/micSeq.ts';

test('the server next_expected always wins', () => {
  assert.equal(alignMicSeq({ serverNextExpected: 5, storedSeq: 100, currentSeq: 3 }), 5);
  assert.equal(alignMicSeq({ serverNextExpected: 0, storedSeq: 42, currentSeq: 7 }), 0);
});

test('without a server value the highest local value is kept', () => {
  assert.equal(alignMicSeq({ storedSeq: 100, currentSeq: 3 }), 100);
  assert.equal(alignMicSeq({ storedSeq: 3, currentSeq: 12 }), 12);
  assert.equal(alignMicSeq({}), 0);
});

test('invalid server/stored values are ignored, never trusted', () => {
  assert.equal(alignMicSeq({ serverNextExpected: -1, storedSeq: 9 }), 9);
  assert.equal(alignMicSeq({ serverNextExpected: Number.NaN, storedSeq: 9 }), 9);
  assert.equal(alignMicSeq({ storedSeq: Number.NaN, currentSeq: 4 }), 4);
  assert.equal(alignMicSeq({ serverNextExpected: 7.9 }), 7);
});
