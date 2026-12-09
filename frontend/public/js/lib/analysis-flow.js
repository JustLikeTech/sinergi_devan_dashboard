// Pure view models for analysis screens (M5b.11 adds readout and stageFor).
import { formatDecimal, formatPct } from './format.js';
import { HEALTHY } from './labels.js';

export const isDone = (status) => status === 'completed' || status === 'completed_pct_only';

const signed = (x, digits) => (Number.isFinite(x) ? `${x > 0 ? '+' : ''}${formatDecimal(x, digits)}` : '–');
const pct = (x) => formatPct(x, 1, '–');
const num = (x) => (Number.isFinite(x) ? formatDecimal(x, 2) : '–');

export function compareRows(res) {
  const { a, b, diff } = res;
  return [
    { label: 'NDVI rata-rata', a: num(a.stats?.mean), b: num(b.stats?.mean), delta: signed(diff.ndvi_mean, 2) },
    { label: 'Rusak (%)', a: pct(a.damaged_pct), b: pct(b.damaged_pct), delta: signed(diff.damaged_pct, 1) },
    ...diff.classes.map((c) => ({ label: c.label, a: pct(c.pct_a), b: pct(c.pct_b), delta: signed(c.delta, 1) })),
  ];
}

export function driftRows(d) {
  const before = new Map(d.class_before.map((c) => [c.class, c]));
  const after = new Map(d.class_after.map((c) => [c.class, c]));
  return [...new Set([...before.keys(), ...after.keys()])].map((code) => {
    const from = before.get(code);
    const to = after.get(code);
    const delta = Number.isFinite(from?.pct) && Number.isFinite(to?.pct) ? to.pct - from.pct : null;
    return { label: (from ?? to).label, a: pct(from?.pct), b: pct(to?.pct), delta: signed(delta, 1) };
  });
}

// Drift hotspots are all degraded; null bounds (unaligned photos) are listed but not drawn.
export const hotspotItems = (hotspots) => hotspots.map((hs, i) => {
  const change = formatDecimal(hs.avg_change, 2);
  return { bounds: hs.bounds ?? null, label: `Memburuk ${change}`,
    text: `Titik ${i + 1}: Memburuk ${change} · ${hs.pixels} piksel${hs.bounds ? '' : ' (tidak ditandai di peta, foto belum bergeoreferensi)'}` };
});

// Healthy share from the HEALTHY rows; hectares stay null when any row has none (pct-only), never 0.
export function readout(a) {
  const rows = (a.class_breakdown ?? []).filter((r) => HEALTHY.includes(r.class));
  const sum = (key) => (rows.length && rows.every((r) => Number.isFinite(r[key])) ? rows.reduce((t, r) => t + r[key], 0) : null);
  const round = (x) => (x === null ? null : Math.round(x * 1e6) / 1e6);
  return { sehatPct: round(sum('pct')), sehatHa: round(sum('ha')), damagedPct: a.damaged_pct ?? null, damagedHa: a.damaged_ha ?? null,
    totalHa: a.total_area_ha ?? null, areaSource: a.area_source, pctOnly: a.status === 'completed_pct_only' };
}

// Index into STAGES; upload and metadata checks are already done once an analysis exists.
export const stageFor = (status) => (status === 'completed' || status === 'completed_pct_only' ? 5 : 2);
