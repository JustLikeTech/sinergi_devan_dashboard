import { test } from 'node:test';
import assert from 'node:assert/strict';
import { formatDateWib, formatDecimal, formatPct, formatCountdown } from '../public/js/lib/format.js';

test('formatDateWib', () => {
  assert.equal(formatDateWib('2026-12-05T00:40:00Z'), '05 Des 2026, 07.40 WIB');
  assert.equal(formatDateWib('2026-12-31T17:30:00Z'), '01 Jan 2027, 00.30 WIB');
  assert.ok(formatDateWib('2026-08-01T00:00:00Z').includes('Agu'));
});

test('numbers and countdown', () => {
  assert.equal(formatDecimal(1.25), '1,25');
  assert.equal(formatPct(78.4), '78,4%');
  assert.equal(formatCountdown(299), '04:59');
  assert.equal(formatCountdown(-3), '00:00');
});
