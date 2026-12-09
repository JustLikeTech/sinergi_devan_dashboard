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

test('invalid input gives an empty string, never NaN or throws', () => {
  for (const bad of [null, undefined, 'bukan tanggal']) assert.equal(formatDateWib(bad), '');
  for (const bad of [null, undefined, NaN, 'x']) {
    assert.equal(formatDecimal(bad), '');
    assert.equal(formatPct(bad), '');
  }
  assert.equal(formatCountdown(NaN), '00:00');
  assert.equal(formatCountdown(null), '00:00');
});

test('formatHa, formatDateOnly, formatBytes, relativeDays', async () => {
  const f = await import('../public/js/lib/format.js');
  assert.equal(f.formatHa(1.25), '1,25 ha');
  assert.equal(f.formatHa(null), '–');
  assert.equal(f.formatHa(NaN), '–');
  assert.equal(f.formatDateOnly('2025-01-10'), '10 Jan 2025');
  assert.equal(f.formatDateOnly('2026-12-31T17:30:00Z'), '01 Jan 2027');
  assert.equal(f.formatBytes(12.3 * 1048576), '12,3 MB');
  assert.equal(f.formatBytes(870400), '850 KB');
  const now = Date.parse('2026-12-09T02:00:00Z');
  assert.equal(f.relativeDays('2026-12-08T23:00:00Z', now), 'hari ini');
  assert.equal(f.relativeDays('2026-12-08T10:00:00Z', now), 'kemarin');
  assert.equal(f.relativeDays('2026-12-05T10:00:00Z', now), '4 hari lalu');
});

test('formatPct empty parameter', () => {
  assert.equal(formatPct(null), '');
  assert.equal(formatPct(null, 1, '–'), '–');
  assert.equal(formatPct(7.5, 1, '–'), '7,5%');
});

test('formatBytes never shows 1024 KB', async () => {
  const { formatBytes } = await import('../public/js/lib/format.js');
  assert.equal(formatBytes(1048575), '1,0 MB');
  assert.equal(formatBytes(1048064), '1,0 MB');
  assert.equal(formatBytes(1047000), '1022 KB');
});
