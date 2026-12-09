// Pure view models for the Lahan detail panel.
import { HEALTHY, PHASE_LABEL, AREA_SOURCE_LABEL, SOURCE_LABEL } from './labels.js';
import { formatDecimal, formatPct, formatHa, formatDateWib, formatDateOnly } from './format.js';
import { classPct } from './dashboard-flow.js';
import { fromApiDate } from './fields-flow.js';

export function infoRows(f, groupName) {
  const plant = f.planted ? `Tanam ${formatDateOnly(fromApiDate(f.planted)) || f.planted}` : 'Tanam belum diisi';
  const tanam = [plant, PHASE_LABEL[f.growth_phase], f.days_after_planting == null ? null : `${f.days_after_planting} HST`]
    .filter(Boolean).join(' · ');
  return [
    ['Luas', f.manual_area_ha != null ? `${formatHa(f.manual_area_ha)} (luas isian)` : formatHa(f.area_ha)],
    ['Varietas', f.variety || '–'],
    ['Tanam', tanam],
    ['Kelompok', f.farmer_group_id == null ? 'Tidak dibagikan' : (groupName || `Kelompok #${f.farmer_group_id}`)],
    ['Foto terakhir', f.latest?.photo_date ? formatDateWib(f.latest.photo_date) : 'belum ada'],
  ];
}

export const latestModel = (l) => ({
  label: l.dominant_label ?? '–', color: l.dominant_color ?? null, sehat: formatPct(l.pct_sehat, 1, '–'),
  rusak: `Rusak ${formatPct(l.damaged_pct, 1, '–')} · ${formatHa(l.damaged_ha)}`,
  source: AREA_SOURCE_LABEL[l.area_source] ?? '', href: `/app/analisis/${l.analysis_id}`,
});

export const classRows = (summary) => summary.classes.map((c) => ({
  label: c.label, color: c.color, pct: formatPct(c.pct, 1, '–'), ha: formatHa(c.ha),
}));

export function zoneText(z, pro) {
  const rows = Array.isArray(z.class_breakdown) ? z.class_breakdown.filter((r) => Number.isFinite(r.pct)) : [];
  const top = rows.length ? rows.reduce((a, b) => (b.pct > a.pct ? b : a)) : null;
  return [z.plot_id, formatHa(z.area_ha), top?.label ?? 'tanpa data NDVI',
    pro && Number.isFinite(z.avg_ndvi) ? `NDVI ${formatDecimal(z.avg_ndvi)}` : null].filter(Boolean).join(' · ');
}

const GAN = 'synthetic_cyclegan';

// Amatir: % sehat per photo (CycleGAN is a comparison run, not the field's own trend). Pro: mean NDVI plus a table.
export function trendModel(points, pro) {
  if (pro) {
    const label = (p) => formatDateOnly(p.photo_date);
    const series = [{ name: 'NDVI rata-rata', values: points.map((p) => (p.ndvi_source === GAN ? null : p.ndvi_mean)) }];
    if (points.some((p) => p.ndvi_source === GAN)) {
      series.push({ name: 'CycleGAN (pembanding)', values: points.map((p) => (p.ndvi_source === GAN ? p.ndvi_mean : null)) });
    }
    return {
      labels: points.map(label), series, sentence: '',
      rows: points.map((p) => [label(p), SOURCE_LABEL[p.ndvi_source] ?? '', p.model ?? '–', formatDecimal(p.ndvi_mean) || '–',
        formatPct(p.damaged_pct, 1, '–'), formatHa(p.damaged_ha)]),
    };
  }
  const own = points.filter((p) => p.ndvi_source !== GAN);
  const values = own.map((p) => classPct(p.classes ?? [], HEALTHY));
  const known = values.filter((v) => v != null);
  let sentence = 'Belum cukup foto untuk melihat tren.';
  if (known.length >= 2) {
    const d = known.at(-1) - known.at(-2);
    const x = formatDecimal(Math.abs(d), 1);
    sentence = Number(x.replace(',', '.')) === 0 ? 'Padi sehat tidak berubah sejak foto sebelumnya.'
      : `Padi sehat ${d > 0 ? 'naik' : 'turun'} ${x} poin sejak foto sebelumnya.`;
  }
  return { labels: own.map((p) => formatDateOnly(p.photo_date)), series: [{ name: '% padi sehat', values }], sentence, rows: [] };
}
