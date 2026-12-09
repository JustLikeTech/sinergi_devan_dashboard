import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { greeting, overviewCards, classPct, toLatLng, rangeText, petakRows, mapNote } from '../public/js/lib/dashboard-flow.js';

test('greeting follows the WIB hour', () => {
  assert.equal(greeting(new Date('2026-12-09T00:30:00Z')), 'Selamat pagi');
  assert.equal(greeting(new Date('2026-12-09T06:00:00Z')), 'Selamat siang');
  assert.equal(greeting(new Date('2026-12-09T09:00:00Z')), 'Selamat sore');
  assert.equal(greeting(new Date('2026-12-09T14:00:00Z')), 'Selamat malam');
});

const NOW = Date.parse('2026-12-09T02:00:00Z');
const byKey = (cards) => Object.fromEntries(cards.map((c) => [c.key, c]));

test('overviewCards with data', () => {
  const ov = {
    field_count: 4, lahan_count: 1, total_ha: 3.2, damaged_ha: 0.24,
    classes: [{ class: 'sangat_sehat', pct: 50.1, ha: 1.6 }, { class: 'sehat', pct: 28.3, ha: 0.91 }, { class: 'rusak', pct: 7.5, ha: 0.24 }],
    latest_photo_date: '2026-12-07T00:40:00Z',
  };
  const c = byKey(overviewCards(ov, ['rusak'], NOW));
  assert.deepEqual([c.lahan.value, c.lahan.note], ['3,20 ha', '4 petak · 1 lahan']);
  assert.deepEqual([c.sehat.value, c.sehat.note], ['78,4%', '2,51 ha']);
  assert.deepEqual([c.rusak.value, c.rusak.note], ['0,24 ha', '7,5% dari luas tanam']);
  assert.deepEqual([c.foto.value, c.foto.note], ['2 hari lalu', '07 Des 2026, 07.40 WIB']);
});

test('overviewCards when empty', () => {
  const ov = { field_count: 0, lahan_count: 0, total_ha: null, damaged_ha: null, classes: [], latest_photo_date: null };
  const c = byKey(overviewCards(ov, ['rusak'], NOW));
  assert.deepEqual([c.lahan.value, c.sehat.value, c.rusak.value, c.foto.value], ['0,00 ha', '–', '–', 'Belum ada foto']);
});

test('classPct is null without percentages', () => {
  assert.equal(classPct([], ['sehat']), null);
  assert.equal(classPct([{ class: 'sehat', pct: null }], ['sehat']), null);
});

test('dashboard-flow holds no class-code literal', () => {
  const src = fs.readFileSync(new URL('../public/js/lib/dashboard-flow.js', import.meta.url), 'utf8')
    .replace(/key: '\w+'/g, ''); // card keys are not class codes
  assert.doesNotMatch(src, /sangat_sehat|kurang_sehat|non_vegetasi|['"](sehat|rusak)['"]/);
});

test('toLatLng swaps at any depth', () => {
  assert.deepEqual(toLatLng([[[113.7, -8.1], [113.8, -8.2]]]), [[[-8.1, 113.7], [-8.2, 113.8]]]);
});

test('rangeText', () => {
  assert.equal(rangeText({ ndvi_min: 0.6, ndvi_max: 1 }), '≥ 0,60');
  assert.equal(rangeText({ ndvi_min: 0.4, ndvi_max: 0.6 }), '0,40–0,60');
  assert.equal(rangeText({ ndvi_min: -1, ndvi_max: 0.2 }), '< 0,20');
});

test('petakRows', () => {
  const rows = petakRows([
    { properties: { id: 3, name: 'A', label: 'Sehat', damaged_pct: 7.5, photo_date: '2026-12-07T00:40:00Z' } },
    { properties: { id: 4, name: 'B', label: 'Belum dianalisis', damaged_pct: null, photo_date: null } },
  ]);
  assert.deepEqual(rows[0], { id: 3, name: 'A', label: 'Sehat', damaged: '7,5%', photo: '07 Des 2026, 07.40 WIB', href: '/app/lahan/3' });
  assert.deepEqual([rows[1].damaged, rows[1].photo], ['–', '–']);
  assert.deepEqual(petakRows([]), []);
});

test('mapNote explains an empty map or missing NDVI overlays', () => {
  const f = (o) => ({ properties: o });
  assert.match(mapNote([]), /batas petak/);
  assert.match(mapNote([f({ overlay: null, real_overlay: null })]), /lapisan NDVI/);
  assert.equal(mapNote([f({ overlay: { url: 'x' } })]), '');
  assert.equal(mapNote([f({ real_overlay: { url: 'x' } })]), '');
});
