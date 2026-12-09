import { test } from 'node:test';
import assert from 'node:assert/strict';

const calls = [];
const chain = (o) => new Proxy(o, { get: (t, k) => (k in t ? t[k] : (...a) => { calls.push([k, a]); return chain(t); }) });
globalThis.getComputedStyle = () => ({ getPropertyValue: (n) => ` v(${n}) ` });
globalThis.L = {
  polygon: (c, style) => chain({ kind: 'polygon', c, style }),
  rectangle: (b, style) => chain({ kind: 'rect', b, style }),
};
const { fieldPolygon, hotspotRect, cssVar } = await import('../public/js/components/map.js');

globalThis.document = { documentElement: {} }; // after import: ui.js guards its top level on `document`

test('cssVar trims the custom property', () => assert.equal(cssVar('--c-ink'), 'v(--c-ink)'));

test('fieldPolygon coloured vs null colour', () => {
  const p = fieldPolygon([[0, 0]], { color: 'X', name: 'A', label: 'Sehat' });
  assert.deepEqual(p.style, { color: 'v(--c-ink)', weight: 2, fillColor: 'X', fillOpacity: 0.55 });
  assert.deepEqual(calls.at(-1), ['bindTooltip', ['A · Sehat']]);
  const g = fieldPolygon([[0, 0]], { color: null, name: 'B', label: '' });
  assert.equal(g.style.dashArray, '6 6');
  assert.equal(g.style.fillOpacity, 0);
  assert.equal(g.style.fillColor, undefined);
});

test('hotspotRect outlines without fill', () => {
  const r = hotspotRect([[0, 0], [1, 1]], { color: 'C', label: 'L' });
  assert.deepEqual(r.style, { color: 'C', weight: 3, fill: false });
});
