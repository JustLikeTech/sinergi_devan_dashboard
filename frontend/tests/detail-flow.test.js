import { test } from 'node:test';
import assert from 'node:assert/strict';
import { infoRows, latestModel, classRows, zoneText, trendModel } from '../public/js/lib/detail-flow.js';

const field = { area_ha: 1.5, manual_area_ha: null, variety: 'Inpari 32', planted: '10 Jan 2026', growth_phase: 'vegetative',
  days_after_planting: 40, farmer_group_id: null, latest: { photo_date: '2026-02-19T03:00:00Z' } };

test('infoRows: manual area wins and is labelled', () => {
  const rows = Object.fromEntries(infoRows(field, null));
  assert.equal(rows.Luas, '1,50 ha');
  assert.equal(Object.fromEntries(infoRows({ ...field, manual_area_ha: 2 }, null)).Luas, '2,00 ha (luas isian)');
  assert.equal(rows.Tanam, 'Tanam 10 Jan 2026 · Vegetatif · 40 HST');
  assert.equal(rows.Kelompok, 'Tidak dibagikan');
  assert.equal(Object.fromEntries(infoRows({ ...field, farmer_group_id: 3 }, 'Tani Maju')).Kelompok, 'Tani Maju');
  assert.equal(rows['Foto terakhir'], '19 Feb 2026, 10.00 WIB');
  assert.equal(Object.fromEntries(infoRows({ ...field, latest: null }, null))['Foto terakhir'], 'belum ada');
});

test('infoRows: no planting date still reads', () => {
  const r = Object.fromEntries(infoRows({ ...field, planted: null, growth_phase: null, days_after_planting: null }, null));
  assert.equal(r.Tanam, 'Tanam belum diisi');
});

test('latestModel and classRows', () => {
  const m = latestModel({ analysis_id: 7, dominant_label: 'Sehat', dominant_color: '#91cf60', pct_sehat: 62.5,
    damaged_pct: 8, damaged_ha: null, area_source: 'manual' });
  assert.deepEqual(m, { label: 'Sehat', color: '#91cf60', sehat: '62,5%', rusak: 'Rusak 8,0% · –',
    source: 'Luas yang Anda isi', href: '/app/analisis/7' });
  assert.deepEqual(classRows({ classes: [{ class: 'sehat', label: 'Sehat', color: '#1', pct: 50, ha: 1.2 },
    { class: 'rusak', label: 'Rusak', color: '#2', pct: null, ha: null }] }),
  [{ label: 'Sehat', color: '#1', pct: '50,0%', ha: '1,20 ha' }, { label: 'Rusak', color: '#2', pct: '–', ha: '–' }]);
});

test('zoneText names the dominant class, Pro adds NDVI', () => {
  const z = { plot_id: 'Zona A', area_ha: 0.25, avg_ndvi: 0.6234,
    class_breakdown: [{ class: 'sehat', label: 'Sehat', pct: 30 }, { class: 'rusak', label: 'Rusak', pct: 70 }] };
  assert.equal(zoneText(z, false), 'Zona A · 0,25 ha · Rusak');
  assert.equal(zoneText(z, true), 'Zona A · 0,25 ha · Rusak · NDVI 0,62');
  assert.equal(zoneText({ ...z, class_breakdown: null, avg_ndvi: null }, true), 'Zona A · 0,25 ha · tanpa data NDVI');
});

const pts = [
  { analysis_id: 1, photo_date: '2026-01-01T03:00:00Z', ndvi_source: 'synthetic_pix2pix', model: 'm1', ndvi_mean: 0.5, damaged_pct: 10, damaged_ha: 0.1,
    classes: [{ class: 'sehat', pct: 50 }, { class: 'sangat_sehat', pct: 10 }] },
  { analysis_id: 2, photo_date: '2026-01-10T03:00:00Z', ndvi_source: 'synthetic_pix2pix', model: 'm1', ndvi_mean: 0.7, damaged_pct: 5, damaged_ha: null,
    classes: [{ class: 'sehat', pct: 60 }, { class: 'sangat_sehat', pct: 15 }] },
  { analysis_id: 3, photo_date: '2026-01-10T04:00:00Z', ndvi_source: 'synthetic_cyclegan', model: 'cg', ndvi_mean: 0.65, damaged_pct: 6, damaged_ha: 0.05,
    classes: [{ class: 'sehat', pct: 1 }] },
];

test('trendModel amatir: % sehat and a sentence, CycleGAN left out', () => {
  const t = trendModel(pts, false);
  assert.deepEqual(t.series.map((s) => s.name), ['% padi sehat']);
  assert.deepEqual(t.series[0].values, [60, 75]);
  assert.equal(t.sentence, 'Padi sehat naik 15,0 poin sejak foto sebelumnya.');
  assert.equal(trendModel(pts.slice(0, 1), false).sentence, 'Belum cukup foto untuk melihat tren.');
  assert.equal(trendModel([pts[1], { ...pts[1], classes: [{ class: 'sehat', pct: 10 }, { class: 'sangat_sehat', pct: 15 }] }], false).sentence,
    'Padi sehat turun 50,0 poin sejak foto sebelumnya.');
});

test('trendModel pro: NDVI, CycleGAN as second series, table rows', () => {
  const t = trendModel(pts, true);
  assert.deepEqual(t.series.map((s) => s.name), ['NDVI rata-rata', 'CycleGAN (pembanding)']);
  assert.deepEqual(t.series[0].values, [0.5, 0.7, null]);
  assert.deepEqual(t.series[1].values, [null, null, 0.65]);
  assert.equal(t.labels.length, 3);
  assert.deepEqual(t.rows[1], ['10 Jan 2026', 'NDVI sintetis (Pix2Pix)', 'm1', '0,70', '5,0%', '–']);
  assert.equal(trendModel(pts.slice(0, 2), true).series.length, 1);
});
