import { test } from 'node:test';
import assert from 'node:assert/strict';
import { compareRows, isDone, driftRows, hotspotItems } from '../public/js/lib/analysis-flow.js';

const res = { a: {}, b: {}, diff: { ndvi_mean: 0.05, damaged_pct: -2, damaged_ha: null, classes: [
  { label: 'Sehat', pct_a: 40, pct_b: 44.2, delta: 4.2 }, { label: 'Non Vegetasi', pct_a: null, pct_b: 3, delta: null }] } };

test('compareRows: class rows with dashes for missing values', () => {
  const rows = compareRows(res);
  assert.deepEqual(rows.find((r) => r.label === 'Sehat'), { label: 'Sehat', a: '40,0%', b: '44,2%', delta: '+4,2' });
  assert.deepEqual(rows.find((r) => r.label === 'Non Vegetasi'), { label: 'Non Vegetasi', a: '–', b: '3,0%', delta: '–' });
});

test('compareRows: NDVI and damaged rows with signed deltas', () => {
  const rows = compareRows({ ...res, a: { stats: { mean: 0.6 }, damaged_pct: 10 }, b: { stats: { mean: 0.65 }, damaged_pct: 8 } });
  assert.equal(rows.find((r) => r.label === 'NDVI rata-rata').delta, '+0,05');
  assert.equal(rows.find((r) => r.label === 'Rusak (%)').delta, '-2,0');
  assert.equal(rows.find((r) => r.label === 'NDVI rata-rata').a, '0,60');
});

test('driftRows: before/after per class', () => {
  const rows = driftRows({ class_before: [{ class: 'sehat', label: 'Sehat', pct: 50 }], class_after: [{ class: 'sehat', label: 'Sehat', pct: 45.5 }] });
  assert.deepEqual(rows, [{ label: 'Sehat', a: '50,0%', b: '45,5%', delta: '-4,5' }]);
});

test('isDone', () => {
  assert.equal(isDone('completed_pct_only'), true);
  assert.equal(isDone('completed'), true);
  assert.equal(isDone('running'), false);
});

test('driftRows: class only in class_after still gets a row', () => {
  const rows = driftRows({ class_before: [], class_after: [{ class: 'rusak', label: 'Rusak', pct: 2 }] });
  assert.deepEqual(rows, [{ label: 'Rusak', a: '–', b: '2,0%', delta: '–' }]);
});

test('hotspotItems: null bounds listed but not drawable', () => {
  const [a, b] = hotspotItems([{ bounds: [[1, 2], [3, 4]], avg_change: -0.2, pixels: 12 }, { bounds: null, avg_change: -0.15, pixels: 9 }]);
  assert.deepEqual(a.bounds, [[1, 2], [3, 4]]);
  assert.equal(a.label, 'Memburuk -0,20');
  assert.equal(b.bounds, null);
  assert.match(b.text, /tidak ditandai di peta/);
});
