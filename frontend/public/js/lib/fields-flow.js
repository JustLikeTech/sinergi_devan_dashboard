// Pure view models for Lahan & Petak.
import { HEALTHY, PHASE_LABEL } from './labels.js';
import { formatDecimal, formatPct, formatHa, formatDateWib, formatDateOnly } from './format.js';
import { classPct } from './dashboard-flow.js';

export const PLOT_COLUMNS = ['ID', 'Petak', 'Luas (ha)', 'Varietas', 'Tanam', 'Fase · HST', 'NDVI rata-rata',
  'Simpangan baku', '% Sehat', 'Kelas dominan', 'Analisis terakhir'];

// The backend parses English month abbreviations only (fields.MONTHS).
const API_MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

export function toApiDate(isoDate) {
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(isoDate || '');
  return m ? `${Number(m[3])} ${API_MONTHS[Number(m[2]) - 1]} ${m[1]}` : null;
}

export function fromApiDate(s) {
  const m = /^(\d{1,2}) ([A-Za-z]{3}) (\d{4})$/.exec(s || '');
  const i = m ? API_MONTHS.indexOf(m[2]) : -1;
  return i < 0 ? null : `${m[3]}-${String(i + 1).padStart(2, '0')}-${m[1].padStart(2, '0')}`;
}

// Roots: no parent, or a parent that is not in the list (e.g. not visible to this user).
export function buildTree(fields) {
  const nodes = new Map(fields.map((f) => [f.id, { field: f, children: [] }]));
  const roots = [];
  for (const n of nodes.values()) {
    const parent = nodes.get(n.field.parent_field_id);
    (parent ? parent.children : roots).push(n);
  }
  return roots;
}

const count = (node, ids) => (ids.has(node.field.id) ? 1 : 0) + node.children.reduce((s, c) => s + count(c, ids), 0);

export function cardModel(node, attentionIds) {
  const f = node.field;
  const pct = f.summary ? classPct(f.summary.classes, HEALTHY) : f.latest?.pct_sehat;
  return {
    id: f.id, name: f.name, area: formatHa(f.area_ha), variety: f.variety || '–',
    hst: f.days_after_planting == null ? '–' : `${f.days_after_planting} HST`,
    sehat: Number.isFinite(pct) ? formatPct(pct) : 'Belum dianalisis',
    photo: f.latest?.photo_date ? formatDateWib(f.latest.photo_date) : 'Belum ada foto',
    attention: count(node, attentionIds),
  };
}

export function plotRow(f) {
  const l = f.latest;
  const phase = [PHASE_LABEL[f.growth_phase], f.days_after_planting == null ? null : `${f.days_after_planting} HST`].filter(Boolean).join(' · ');
  const dash = (v) => (v == null || v === '' ? '–' : v);
  return {
    id: f.id,
    cells: [String(f.id), f.name, formatDecimal(f.area_ha), dash(f.variety), dash(f.planted), dash(phase),
      dash(l && formatDecimal(l.ndvi_mean)), dash(l && formatDecimal(l.ndvi_std)), l ? formatPct(l.pct_sehat, 1, '–') : '–',
      dash(l?.dominant_label), l?.photo_date ? formatDateWib(l.photo_date) : '–'],
  };
}

export function fieldQuery({ q, parent, health, phase, page, limit } = {}) {
  const p = new URLSearchParams();
  for (const [k, v] of [['q', q], ['parent_field_id', parent], ['health_class', health], ['growth_phase', phase], ['page', page], ['limit', limit]]) {
    if (v != null && v !== '') p.set(k, v);
  }
  const s = p.toString();
  return s && `?${s}`;
}

const filled = (v) => v != null && v !== '';

// FieldCreate/FieldUpdate body with only the filled keys; '' farmer_group_id is null so "Tidak dibagikan" unshares.
export function fieldPayload(v, coords) {
  const out = {};
  for (const k of ['name', 'variety', 'growth_phase', 'village']) if (filled(v[k])) out[k] = v[k];
  for (const k of ['parent_field_id', 'farmer_group_id']) if (filled(v[k])) out[k] = Number(v[k]);
  if (filled(v.manual_area_ha)) out.manual_area_ha = Number(v.manual_area_ha);
  if (filled(v.planted)) out.planted = toApiDate(v.planted);
  if (v.farmer_group_id === '') out.farmer_group_id = null;
  if (coords) out.coords = coords;
  return out;
}

export function bulkSummary(res) {
  return {
    text: `${res.queued.length} petak diantrekan, ${res.skipped.length} dilewati.`,
    skipped: res.skipped.map((s) => `Petak #${s.field_id}: ${s.detail}`),
  };
}

export function importSummary(res) {
  return {
    text: `${res.created.length} petak dibuat, ${res.errors.length} gagal.`,
    errors: res.errors.map((e) => `Fitur ${e.index + 1}: ${e.detail}`),
  };
}

const dayKey = (iso) => Math.floor((new Date(iso).getTime() + 7 * 3600 * 1000) / 86400000);

// One value per WIB day per field (the last point of that day), null where a field has no photo that day.
// CycleGAN points are a comparison run, not the field's own trend.
export function trendSeries(raw) {
  const items = raw.map((it) => ({ ...it, points: it.points.filter((p) => p.ndvi_source !== 'synthetic_cyclegan' && p.ndvi_mean != null) }));
  const days = new Map();
  for (const it of items) for (const p of it.points) days.set(dayKey(p.photo_date), p.photo_date);
  const keys = [...days.keys()].sort((a, b) => a - b);
  return {
    labels: keys.map((k) => formatDateOnly(days.get(k))),
    series: items.map((it) => {
      const byDay = new Map(it.points.map((p) => [dayKey(p.photo_date), p.ndvi_mean]));
      return { name: it.name, values: keys.map((k) => byDay.get(k) ?? null) };
    }),
  };
}
