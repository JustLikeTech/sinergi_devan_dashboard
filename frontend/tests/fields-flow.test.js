import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  toApiDate, fromApiDate, buildTree, cardModel, plotRow, PLOT_COLUMNS, fieldQuery, fieldPayload,
  bulkSummary, importSummary, trendSeries,
} from '../public/js/lib/fields-flow.js';

test('api dates use English month abbreviations', () => {
  assert.equal(toApiDate('2025-01-10'), '10 Jan 2025');
  assert.equal(toApiDate('2025-05-03'), '3 May 2025');
  assert.equal(toApiDate(''), null);
  assert.equal(fromApiDate('10 Jan 2025'), '2025-01-10');
  assert.equal(fromApiDate('3 Aug 2025'), '2025-08-03');
  assert.equal(fromApiDate(null), null);
  assert.equal(fromApiDate('nonsense'), null);
});

test('buildTree roots and children', () => {
  const f = (id, parent_field_id = null) => ({ id, parent_field_id });
  const tree = buildTree([f(1), f(2, 1), f(3, 1), f(4, 2), f(5, 99)]);
  assert.deepEqual(tree.map((n) => n.field.id), [1, 5]);
  assert.deepEqual(tree[0].children.map((n) => n.field.id), [2, 3]);
  assert.deepEqual(tree[0].children[0].children.map((n) => n.field.id), [4]);
});

test('cardModel', () => {
  const lahan = {
    field: { id: 1, name: 'Lahan 1', area_ha: 2.5, variety: 'Inpari 32', days_after_planting: 63,
      summary: { classes: [{ class: 'sehat', pct: 70 }, { class: 'sangat_sehat', pct: 10 }] },
      latest: { photo_date: '2026-12-05T00:40:00Z' } },
    children: [{ field: { id: 3 }, children: [] }, { field: { id: 2 }, children: [] }],
  };
  const m = cardModel(lahan, new Set([3]));
  assert.equal(m.sehat, '80,0%');
  assert.equal(m.attention, 1);
  assert.equal(m.area, '2,50 ha');
  assert.equal(m.hst, '63 HST');
  assert.equal(m.photo, '05 Des 2026, 07.40 WIB');
  const p = cardModel({ field: { id: 9, name: 'P', area_ha: 1, latest: null, summary: null }, children: [] }, new Set());
  assert.equal(p.sehat, 'Belum dianalisis');
  assert.equal(p.photo, 'Belum ada foto');
  assert.equal(p.attention, 0);
});

test('plotRow', () => {
  const field = {
    id: 12, name: 'Petak C', area_ha: 1.25, variety: 'Inpari 32', planted: '10 Jan 2025', growth_phase: 'generative',
    days_after_planting: 63,
    latest: { ndvi_mean: 0.523, ndvi_std: 0.1, pct_sehat: 70, dominant_label: 'Sehat', photo_date: '2026-12-05T00:40:00Z' },
  };
  const row = plotRow(field);
  assert.equal(row.id, 12);
  assert.deepEqual(row.cells, ['12', 'Petak C', '1,25', 'Inpari 32', '10 Jan 2025', 'Generatif · 63 HST', '0,52', '0,10', '70,0%', 'Sehat', '05 Des 2026, 07.40 WIB']);
  assert.equal(row.cells.length, PLOT_COLUMNS.length);
  const bare = plotRow({ ...field, latest: null }).cells;
  assert.deepEqual(bare.slice(6), ['–', '–', '–', '–', '–']);
});

test('fieldQuery drops empty keys', () => {
  assert.equal(fieldQuery({ q: 'sabrang', parent: '', health: 'rusak', phase: null, page: 2, limit: 50 }), '?q=sabrang&health_class=rusak&page=2&limit=50');
  assert.equal(fieldQuery({ parent: '0', phase: 'ripening' }), '?parent_field_id=0&growth_phase=ripening');
  assert.equal(fieldQuery({}), '');
});

test('bulkSummary and importSummary', () => {
  assert.deepEqual(bulkSummary({ queued: [{}, {}], skipped: [{ field_id: 3, detail: 'Belum ada foto untuk lahan ini.' }] }),
    { text: '2 petak diantrekan, 1 dilewati.', skipped: ['Petak #3: Belum ada foto untuk lahan ini.'] });
  assert.deepEqual(importSummary({ created: [{}, {}], errors: [{ index: 2, name: null, detail: 'Bentuk petak tidak valid.' }] }),
    { text: '2 petak dibuat, 1 gagal.', errors: ['Fitur 3: Bentuk petak tidak valid.'] });
});

test('fieldPayload sends only filled keys', () => {
  const coords = [[-8.3, 113.6], [-8.3, 113.601], [-8.301, 113.601]];
  assert.deepEqual(fieldPayload({
    name: 'Petak C', parent_field_id: '1', variety: '', planted: '2025-01-10', growth_phase: 'generative',
    village: '', manual_area_ha: '1.25', farmer_group_id: '',
  }, coords), {
    name: 'Petak C', parent_field_id: 1, planted: '10 Jan 2025', growth_phase: 'generative',
    manual_area_ha: 1.25, farmer_group_id: null, coords,
  });
  assert.deepEqual(fieldPayload({ name: 'A', farmer_group_id: '4' }, null), { name: 'A', farmer_group_id: 4 });
});

test('trendSeries aligns fields on shared dates', () => {
  const res = trendSeries([
    { name: 'A', points: [{ photo_date: '2026-12-01T00:00:00Z', ndvi_mean: 0.5 }, { photo_date: '2026-12-05T00:00:00Z', ndvi_mean: 0.6 }] },
    { name: 'B', points: [{ photo_date: '2026-12-05T01:00:00Z', ndvi_mean: 0.7 }] },
  ]);
  assert.deepEqual(res.labels, ['01 Des 2026', '05 Des 2026']);
  assert.deepEqual(res.series, [{ name: 'A', values: [0.5, 0.6] }, { name: 'B', values: [null, 0.7] }]);
});

test('trendSeries skips CycleGAN and empty points', () => {
  const res = trendSeries([{ name: 'A', points: [
    { photo_date: '2026-12-01T00:00:00Z', ndvi_mean: 0.5, ndvi_source: 'synthetic_pix2pix' },
    { photo_date: '2026-12-02T00:00:00Z', ndvi_mean: 0.9, ndvi_source: 'synthetic_cyclegan' },
    { photo_date: '2026-12-03T00:00:00Z', ndvi_mean: null, ndvi_source: 'synthetic_pix2pix' }] }]);
  assert.deepEqual(res.labels, ['01 Des 2026']);
});
