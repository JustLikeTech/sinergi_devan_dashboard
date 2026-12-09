// Pure view models for analysis screens (M5b.11 adds readout and stageFor).
import { formatDecimal, formatPct } from './format.js';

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
  const after = new Map(d.class_after.map((c) => [c.class, c.pct]));
  return d.class_before.map((c) => {
    const to = after.get(c.class);
    return { label: c.label, a: pct(c.pct), b: pct(to), delta: signed(Number.isFinite(to) && Number.isFinite(c.pct) ? to - c.pct : null, 1) };
  });
}
