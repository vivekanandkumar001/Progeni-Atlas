/**
 * Pure helpers of the admin console (src/lib/super-admin.ts).
 *
 * Node-only: no DOM, no network. These are the formatting contracts every admin
 * page renders through, so a regression here is visible platform-wide.
 */
import { test } from 'node:test';
import assert from 'node:assert/strict';

import { formatCurrencyInr, formatIstSchedule, formatNumber, initialsOf } from '../super-admin';

test('formatNumber renders an em dash for missing values', () => {
  assert.equal(formatNumber(null), '—');
  assert.equal(formatNumber(undefined), '—');
  assert.equal(formatNumber(1234), '1,234');
});

test('formatCurrencyInr is INR with two decimals', () => {
  assert.match(formatCurrencyInr(1500), /1,500\.00/);
  assert.match(formatCurrencyInr(0), /0\.00/);
  assert.match(formatCurrencyInr(null), /0\.00/);
});

test('formatIstSchedule sorts and labels hours in IST', () => {
  assert.equal(formatIstSchedule([22, 9]), '9:00 AM & 10:00 PM IST');
  assert.equal(formatIstSchedule([]), '10:00 PM IST');
  assert.equal(formatIstSchedule([0]), '12:00 AM IST');
});

test('initialsOf falls back for empty names', () => {
  assert.equal(initialsOf('Vivekanand Kumar'), 'VK');
  assert.equal(initialsOf(''), 'SA');
  assert.equal(initialsOf(null, 'AD'), 'AD');
});
