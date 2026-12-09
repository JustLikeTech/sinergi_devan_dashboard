import { h } from '../lib/ui.js';
import { formatDecimal } from '../lib/format.js';

const SVG_NS = 'http://www.w3.org/2000/svg';
const num = (x) => Number(x.toFixed(2));

function points(values, { w, h: ht, min, max }) {
  const span = max - min || 1;
  return values.map((v, i) => (v == null || Number.isNaN(v) ? null
    : [num(values.length > 1 ? (i / (values.length - 1)) * w : 0), num(ht - ((v - min) / span) * ht)]));
}

// 'M x,y L x,y …'; a null value starts a new 'M' segment. A single point is drawn by lineChart as a circle.
export function chartPath(values, box) {
  let prev = null;
  return points(values, box).map((p) => {
    const cmd = p && (prev ? 'L' : 'M');
    prev = p;
    return p && `${cmd}${p[0]},${p[1]}`;
  }).filter(Boolean).join(' ');
}

const svg = (tag, attrs = {}, ...kids) => {
  const el = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  el.append(...kids);
  return el;
};

export function lineChart({ series, labels, yLabel, min, max }) {
  const all = series.flatMap((s) => s.values).filter((v) => Number.isFinite(v));
  const lo = min ?? (all.length ? Math.min(...all) : 0);
  const hi = max ?? (all.length ? Math.max(...all) : 1);
  const W = 640; const H = 240; const L = 48; const T = 12;
  const box = { w: W - L - 12, h: H - T - 28, min: lo, max: hi };
  const g = svg('g', { transform: `translate(${L},${T})` });
  for (const v of [lo, (lo + hi) / 2, hi]) {
    const y = box.h - ((v - lo) / (hi - lo || 1)) * box.h;
    g.append(svg('line', { class: 'chart-grid', x1: 0, x2: box.w, y1: y, y2: y }),
      svg('text', { class: 'chart-tick', x: -6, y: y + 4, 'text-anchor': 'end' }, formatDecimal(v, 2)));
  }
  labels.forEach((l, i) => {
    if (i !== 0 && i !== labels.length - 1) return;
    g.append(svg('text', { class: 'chart-tick', x: labels.length > 1 ? (i / (labels.length - 1)) * box.w : 0, y: box.h + 18,
      'text-anchor': i === 0 ? 'start' : 'end' }, l));
  });
  for (const s of series) {
    const stroke = s.color || 'currentColor';
    g.append(svg('path', { class: 'chart-line', d: chartPath(s.values, box), fill: 'none', stroke, 'stroke-width': 2, ...(s.dash && { 'stroke-dasharray': s.dash }) }));
    for (const p of points(s.values, box)) if (p) g.append(svg('circle', { cx: p[0], cy: p[1], r: 3, fill: stroke }));
  }
  const summary = `${yLabel}: ${series.map((s) => `${s.name} ${s.values.filter((v) => v != null).length} titik`).join(', ')}`;
  const table = h('table', {},
    h('thead', {}, h('tr', {}, h('th', { scope: 'col' }, 'Tanggal'), series.map((s) => h('th', { scope: 'col' }, s.name)))),
    h('tbody', {}, labels.map((l, i) => h('tr', {}, h('th', { scope: 'row' }, l),
      series.map((s) => h('td', {}, Number.isFinite(s.values[i]) ? formatDecimal(s.values[i], 2) : '–'))))));
  return h('figure', { class: 'chart' },
    svg('svg', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': summary, class: 'chart-svg' }, g),
    h('details', {}, h('summary', {}, 'Lihat angka'), table));
}
