import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const css = readFileSync(new URL('../public/css/tokens.css', import.meta.url), 'utf8');

function block(selector) {
  const m = css.match(new RegExp('(?:^|\\n)' + selector.replace('.', '\\.') + '\\s*\\{([^}]*)\\}'));
  assert.ok(m, `${selector} block missing`);
  return Object.fromEntries([...m[1].matchAll(/--([\w-]+)\s*:\s*([^;]+);/g)].map((x) => [x[1], x[2].trim()]));
}

function lum(hex) {
  const v = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
    .map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2];
}
function ratio(a, b) {
  const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
  return (x + 0.05) / (y + 0.05);
}
function check(t, pairs, min) {
  for (const [a, b] of pairs) {
    const r = ratio(t[a], t[b]);
    assert.ok(r >= min, `${a} on ${b}: ${r.toFixed(2)} < ${min}`);
  }
}

const root = block(':root');
const hc = { ...root, ...block('html.hc') };

test('text pairs reach 4.5:1', () => check(root, [
  ['c-ink', 'c-bg'], ['c-ink', 'c-surface'], ['c-muted', 'c-bg'], ['c-muted', 'c-surface'],
  ['c-muted', 'c-primary-tint'], ['c-primary', 'c-surface'], ['c-primary', 'c-bg'],
  ['c-surface', 'c-primary'], ['c-danger', 'c-danger-bg'], ['c-warn', 'c-warn-bg'],
  ['c-info', 'c-info-bg'], ['c-on-dark', 'c-primary-deep'],
], 4.5));

test('UI pairs reach 3:1', () => check(root, [
  ['c-control', 'c-surface'], ['c-control', 'c-bg'], ['c-focus', 'c-surface'],
  ['c-focus', 'c-bg'], ['c-focus-on-dark', 'c-primary-deep'],
], 3));

test('high contrast reaches 7:1', () => check(hc, [
  ['c-ink', 'c-surface'], ['c-muted', 'c-surface'], ['c-primary', 'c-surface'],
], 7));

test('field help and error text stay at body size (>= 1rem)', () => {
  const base = readFileSync(new URL('../public/css/base.css', import.meta.url), 'utf8');
  const rules = base.split('\n').filter((l) => l.startsWith('.help'));
  assert.ok(rules.length >= 2);
  for (const r of rules) assert.ok(!r.includes('font-size'), r);
});

test('public.css: footer meta is light on dark; only eyebrow and footer meta use --fs-xs', () => {
  const pub = readFileSync(new URL('../public/css/public.css', import.meta.url), 'utf8');
  assert.match(pub, /\.pub-foot \.meta\s*\{[^}]*color:\s*var\(--c-on-dark\)/);
  const small = [...pub.matchAll(/([^{}]+)\{[^}]*font-size:\s*var\(--fs-xs\)/g)].map((m) => m[1].trim());
  assert.deepEqual(small, ['.eyebrow', '.pub-foot .meta']);
});
