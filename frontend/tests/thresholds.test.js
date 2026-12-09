import { test } from 'node:test';
import assert from 'node:assert/strict';
import { editableBounds, checkBounds, barSegments, thresholdInputs } from '../public/js/lib/thresholds.js';

const D = { sangat_sehat: 0.6, sehat: 0.4, kurang_sehat: 0.2, rusak: 0, non_vegetasi: -1 };
const entries = (...los) => ['sangat_sehat', 'sehat', 'kurang_sehat', 'rusak'].map((code, i) => ({ code, lo: los[i] }));
const DESC = 'Batas bawah kelas harus menurun dari kelas tertinggi ke terendah.';

test('editableBounds drops the lowest class', () => {
  const r = editableBounds(D);
  assert.deepEqual(r.map((e) => e.code), ['sangat_sehat', 'sehat', 'kurang_sehat', 'rusak']);
  assert.equal(r[1].lo, 0.4);
});

test('checkBounds mirrors the server messages', () => {
  assert.equal(checkBounds(entries(0.6, 0.6, 0.2, 0)), DESC);
  assert.equal(checkBounds(entries(1.2, 0.4, 0.2, 0)), "Batas kelas 'sangat_sehat' harus berada di antara -1 dan 1.");
  assert.equal(checkBounds(entries(0.6, 0.4, 0.2, -1)), DESC);
  assert.equal(checkBounds(entries(0.6, 0.4, 0.2, -0.5)), null);
  assert.equal(checkBounds(entries(0.6, NaN, 0.2, 0)), "Batas kelas 'sehat' harus berada di antara -1 dan 1.");
});

const rows = Object.keys(D).map((code) => ({ code, label_id: code, color_hex: '#000' }));

test('barSegments: widths over -0.2..1, sehat first', () => {
  const s = barSegments(D, rows);
  assert.deepEqual(s.map((x) => x.widthPct), [33.33, 16.67, 16.67, 16.67, 16.67]);
  assert.equal(s[1].from, 0.4);
  assert.equal(s[1].to, 0.6);
  assert.equal(s[4].from, -0.2);
});

test('thresholdInputs: one spec per editable class', () => {
  const classes = Object.entries(D).map(([code, v]) => ({ code, ndvi_min: v, label_id: code === 'sangat_sehat' ? 'Sangat Sehat' : code }));
  const r = thresholdInputs(classes);
  assert.equal(r.length, 4);
  assert.deepEqual(r[0], { name: 'th_sangat_sehat', label: 'Sangat Sehat', value: '0.6', step: '0.01', min: '-1', max: '1' });
});

test('barSegments also reads class_breakdown rows (label/color)', () => {
  const s = barSegments(D, Object.keys(D).map((code) => ({ code, label: `L ${code}`, color: '#123456' })));
  assert.equal(s[0].label, 'L sangat_sehat');
  assert.equal(s[0].color, '#123456');
});
