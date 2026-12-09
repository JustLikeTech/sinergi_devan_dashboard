// Lahan & Petak: field cards (Amatir), plot table (Profesional), map, import, export and bulk actions.
import { ready, setBreadcrumb } from '../shell.js';
import { api, apiPage } from '../lib/api.js';
import { h, toast, stateCard, openDialog, setBusy, isBusy, apiErrorText } from '../lib/ui.js';
import { stateForError } from '../lib/view-state.js';
import { PHASE_LABEL } from '../lib/labels.js';
import { downloadFile } from '../lib/download.js';
import { renderPager } from '../components/pager.js';
import { createMap, fieldPolygon } from '../components/map.js';
import { lineChart } from '../components/chart.js';
import { init as initEdit } from './lahan-edit.js';
import { openDetail, closeDetail, refreshDetail } from './lahan-detail.js';
import {
  buildTree, cardModel, plotRow, PLOT_COLUMNS, fieldQuery, bulkSummary, importSummary, trendSeries,
} from '../lib/fields-flow.js';

const $ = (id) => document.getElementById(id);
const LIMIT = 50;
const SERIES_COLORS = ['var(--c-primary)', 'var(--c-info)', 'var(--c-warn)', 'var(--c-danger)', 'var(--c-ink)'];
// A second cue besides colour (WCAG 1.4.1): each series gets its own dash pattern.
const DASHES = ['', '6 4', '2 3', '10 3 2 3', '1 5'];
const DASH_NAMES = ['garis penuh', 'putus-putus', 'titik-titik', 'putus-titik', 'titik jarang'];
const isPro = () => document.documentElement.dataset.mode === 'professional';

// startAdd, startPetak and onSelect are set by lahan-edit.js (M5b.6) in init().
const ctx = { me: null, map: null, fields: new Map(), groups: [], reload, select, startAdd: null, startPetak: null, onSelect: null };
let attention = new Set();
let nodes = new Map(); // id -> tree node
let roots = [];
let polys = new Map();
let layer = null;
let mapReady = null;
let fitted = false;
const filters = { q: '', parent: '', health: '', phase: '', page: 1 };
const selected = new Set();
let tableSeq = 0;

// ---- data ----

async function loadFields() {
  const all = [];
  let total = Infinity;
  // shortcut: loads every field page; fine below ~1000 fields, page on demand when larger
  for (let page = 1; all.length < total; page += 1) {
    const r = await apiPage(`/api/fields?limit=100&page=${page}`);
    all.push(...r.items);
    total = r.total;
    if (!r.items.length) break;
  }
  ctx.fields = new Map(all.map((f) => [f.id, f]));
  roots = buildTree(all);
  nodes = new Map();
  const index = (n) => { nodes.set(n.field.id, n); n.children.forEach(index); };
  roots.forEach(index);
}

async function reload() {
  // Alerts and groups only decorate the list: if either fails, the fields still show.
  const [fieldsDone, alerts, groups] = await Promise.allSettled([loadFields(), api('/api/dashboard/alerts'), api('/api/groups/mine')]);
  if (fieldsDone.status === 'rejected') throw fieldsDone.reason;
  attention = new Set(alerts.status === 'fulfilled' ? alerts.value.items.map((a) => a.field_id) : []);
  ctx.groups = groups.status === 'fulfilled' ? groups.value : [];
  $('lahan-state').replaceChildren(...(ctx.fields.size ? [] : [stateCard({
    kind: 'empty', title: 'Belum ada lahan',
    body: 'Tambahkan lahan pertama Anda: beri nama, gambar batasnya di peta, lalu simpan.',
    action: { label: 'Tambah Lahan', onClick: () => ctx.startAdd?.() },
  })]));
  renderCards();
  fillParents();
  await drawMap();
  if (isPro()) await loadTable();
  await refreshDetail(ctx);
}

// A failed (re)load is shown in the page's own state container, never by replacing #main's children.
const refresh = () => reload().catch((err) => $('lahan-state').replaceChildren(stateCard(stateForError(err))));

// ---- selection and URL ----

const showDetail = (id) => openDetail(id, ctx);

function select(id) {
  if (location.pathname !== `/app/lahan/${id}`) history.pushState({}, '', `/app/lahan/${id}`);
  ctx.onSelect?.();
  showDetail(id);
}

const pick = (id) => (e) => {
  if (e.ctrlKey || e.metaKey || e.shiftKey) return; // let "open in new tab" through
  e.preventDefault();
  select(id);
};

function fromPath() {
  ctx.onSelect?.();
  const m = /^\/app\/lahan\/(\d+)$/.exec(location.pathname);
  if (m) showDetail(Number(m[1]));
  else closeDetail(ctx, { focus: false });
}

// ---- map ----

async function drawMap() {
  mapReady ??= createMap($('peta'), { label: 'Peta lahan dan petak' });
  ctx.map = await mapReady;
  layer ??= L.featureGroup().addTo(ctx.map);
  layer.clearLayers();
  polys = new Map();
  for (const f of ctx.fields.values()) {
    if (!f.coords || f.coords.length < 3) continue;
    const poly = fieldPolygon(f.coords, {
      color: f.latest?.dominant_color ?? null, name: f.name, label: f.latest?.dominant_label ?? 'Belum dianalisis',
    });
    poly.on('click', () => select(f.id));
    polys.set(f.id, poly);
    layer.addLayer(poly);
  }
  ctx.map.invalidateSize();
  if (!fitted && polys.size) {
    ctx.map.fitBounds(layer.getBounds(), { padding: [20, 20] });
    fitted = true;
  }
}

function showOnMap(id) {
  const ids = [];
  const visit = (n) => { ids.push(n.field.id); n.children.forEach(visit); };
  visit(nodes.get(id));
  const found = ids.filter((i) => polys.has(i)).map((i) => polys.get(i));
  if (!found.length) {
    toast('Batas lahan ini belum digambar di peta.', 'd');
    return;
  }
  ctx.map.fitBounds(L.featureGroup(found).getBounds(), { padding: [20, 20] });
  $('peta').focus();
}

// ---- Amatir cards ----

function fieldCard(node) {
  const m = cardModel(node, attention);
  const fact = (k, v) => h('div', {}, h('dt', {}, k), h('dd', {}, v));
  return h('article', { class: 'card field-card', 'data-field-id': m.id },
    h('h2', {}, h('a', { href: `/app/lahan/${m.id}`, onclick: pick(m.id) }, m.name)),
    m.attention > 0 && h('p', {}, h('span', { class: 'badge no' }, `${m.attention} petak perlu dicek`)),
    h('dl', { class: 'facts' }, fact('Luas', m.area), fact('Varietas', m.variety), fact('Umur tanam', m.hst),
      fact('Padi sehat', m.sehat), fact('Foto terakhir', m.photo)),
    h('div', { class: 'row-actions' },
      h('button', { type: 'button', class: 'btn sec', onclick: () => showOnMap(m.id) }, 'Lihat di Peta'),
      h('a', { class: 'btn sec', href: `/app/unggah?lahan=${m.id}` }, 'Unggah Foto Baru')));
}

const renderCards = () => $('field-cards').replaceChildren(...roots.map(fieldCard));

// ---- Profesional table ----

function fillSelect(sel, options) {
  const keep = sel.value;
  sel.replaceChildren(sel.options[0], ...options.map(([v, label]) => h('option', { value: v }, label)));
  sel.value = [...sel.options].some((o) => o.value === keep) ? keep : '';
}

function fillParents() {
  const options = roots.map((n) => [String(n.field.id), n.field.name]);
  fillSelect($('f-parent'), options);
  fillSelect($('import-parent'), options);
}

function syncSelection() {
  $('sel-count').textContent = `${selected.size} dipilih`;
  $('bulk-hint').textContent = '';
  const boxes = [...$('plot-table').tBodies[0].querySelectorAll('input[type=checkbox]')];
  $('select-all').checked = boxes.length > 0 && boxes.every((b) => b.checked);
}

function plotTr(f) {
  const r = plotRow(f);
  const cb = h('input', {
    type: 'checkbox', 'aria-label': `Pilih ${f.name}`, checked: selected.has(f.id),
    onchange: (e) => {
      e.currentTarget.checked ? selected.add(f.id) : selected.delete(f.id);
      syncSelection();
    },
  });
  cb.dataset.id = f.id;
  return h('tr', { 'data-field-id': f.id },
    h('td', { 'data-label': 'Pilih' }, cb),
    r.cells.map((text, i) => h('td', { 'data-label': PLOT_COLUMNS[i] },
      i === 1 ? h('a', { href: `/app/lahan/${f.id}`, onclick: pick(f.id) }, text) : text)));
}

async function loadTable() {
  const seq = (tableSeq += 1);
  try {
    const { items, total } = await apiPage(`/api/fields${fieldQuery({ ...filters, limit: LIMIT })}`);
    if (seq !== tableSeq) return;
    $('plot-state').replaceChildren(...(items.length ? [] : [h('p', { class: 'help' }, 'Tidak ada petak yang cocok.')]));
    $('plot-table').tBodies[0].replaceChildren(...items.map(plotTr));
    syncSelection();
    renderPager($('plot-pager'), { page: filters.page, total, limit: LIMIT, onPage: (p) => { filters.page = p; selected.clear(); loadTable(); } });
  } catch (err) {
    if (seq !== tableSeq) return;
    $('plot-state').replaceChildren(stateCard(stateForError(err)));
    $('plot-table').tBodies[0].replaceChildren(); // stale rows and "N dipilih" would lie about the failed page
    syncSelection();
  }
}

function setFilter(key, value) {
  filters[key] = value;
  filters.page = 1;
  selected.clear(); // the checkboxes only show the current page, so the count must too
  loadTable();
}

let searchTimer = null;

function resetFilters() {
  clearTimeout(searchTimer);
  Object.assign(filters, { q: '', parent: '', health: '', phase: '', page: 1 });
  for (const id of ['f-q', 'f-parent', 'f-health', 'f-phase']) $(id).value = '';
}

// ---- bulk actions, export, import ----

const hint = (text) => { $('bulk-hint').textContent = text; };
const closeAction = { label: 'Tutup', onClick: (c) => c.close() };

async function reanalyze(e) {
  const btn = e.currentTarget;
  const ids = [...selected];
  if (ids.length < 1 || ids.length > 100) { hint('Pilih 1 sampai 100 petak.'); return; }
  const box = $('bulk-skipped');
  box.hidden = true;
  if (isBusy(btn)) return;
  setBusy(btn, true);
  try {
    const res = bulkSummary(await api('/api/fields/bulk/reanalyze', { method: 'POST', json: { field_ids: ids } }));
    toast(res.text);
    box.hidden = res.skipped.length === 0;
    box.replaceChildren(h('ul', {}, res.skipped.map((t) => h('li', {}, t))));
  } catch (err) {
    toast(apiErrorText(err), 'd'); // no dialog is open here, so a toast is visible
  } finally {
    setBusy(btn, false);
  }
}

const swatch = (color) => {
  const el = h('span', { class: 'swatch', 'aria-hidden': 'true' });
  el.style.backgroundColor = color;
  return el;
};

async function compare() {
  const ids = [...selected];
  if (ids.length < 2 || ids.length > 5) { hint('Pilih 2 sampai 5 petak.'); return; }
  const body = h('div', {}, h('p', { class: 'help' }, 'Memuat data tren…'));
  const dlg = openDialog({ title: 'Bandingkan tren', body, actions: [closeAction] });
  try {
    const res = await Promise.all(ids.map((id) => api(`/api/fields/${id}/timeseries`)));
    const { labels, series } = trendSeries(res.map((r, i) => ({
      name: ctx.fields.get(ids[i])?.name ?? `Petak #${ids[i]}`,
      points: r.points,
    })));
    const colored = series.map((s, i) => ({ ...s, color: SERIES_COLORS[i], dash: DASHES[i] }));
    body.replaceChildren(labels.length
      ? h('div', {}, lineChart({ series: colored, labels, yLabel: 'NDVI rata-rata' }),
        h('ul', { class: 'legend' }, colored.map((s, i) => h('li', {}, swatch(s.color), `${s.name} (${DASH_NAMES[i]})`))))
      : h('p', {}, 'Petak yang dipilih belum punya hasil analisis.'));
  } catch (err) {
    body.replaceChildren();
    dlg.setError(err);
  }
}

async function exportAs(e, format) {
  const btn = e.currentTarget;
  const { q, parent, health, phase } = filters;
  const qs = fieldQuery({ q, parent, health, phase });
  if (isBusy(btn)) return;
  setBusy(btn, true);
  try {
    await downloadFile(`/api/fields/export?format=${format}${qs && `&${qs.slice(1)}`}`);
  } catch (err) {
    toast(apiErrorText(err), 'd');
  } finally {
    setBusy(btn, false);
  }
}

async function importFile(e) {
  const input = e.currentTarget;
  const file = input.files[0];
  if (!file) return;
  const form = new FormData();
  form.append('file', file);
  if ($('import-parent').value) form.append('parent_field_id', $('import-parent').value);
  input.value = '';
  const body = h('div', {}, h('p', { class: 'help' }, `Mengimpor ${file.name}…`));
  const dlg = openDialog({ title: 'Hasil impor', body, actions: [closeAction] });
  dlg.setBusy(true);
  try {
    const sum = importSummary(await api('/api/fields/import', { method: 'POST', form }));
    body.replaceChildren(h('p', {}, sum.text), sum.errors.length > 0 && h('ul', {}, sum.errors.map((t) => h('li', {}, t))));
    dlg.setBusy(false);
    await refresh();
  } catch (err) {
    dlg.setBusy(false);
    body.replaceChildren();
    dlg.setError(err);
  }
}

// ---- page ----

function onMode() {
  resetFilters();
  selected.clear();
  if (isPro()) loadTable();
}

async function main() {
  setBreadcrumb([{ label: 'Lahan & Petak' }]);
  ctx.me = await ready;
  $('peta').tabIndex = 0; // Leaflet already sets this; explicit so "Lihat di Peta" can always focus it
  $('add-lahan').addEventListener('click', () => ctx.startAdd?.());
  $('add-petak').addEventListener('click', () => ctx.startPetak?.());
  initEdit(ctx);
  fillSelect($('f-phase'), Object.entries(PHASE_LABEL));
  $('f-q').addEventListener('input', (e) => {
    const value = e.currentTarget.value.trim();
    clearTimeout(searchTimer);
    searchTimer = setTimeout(() => setFilter('q', value), 300);
  });
  for (const [id, key] of [['f-parent', 'parent'], ['f-health', 'health'], ['f-phase', 'phase']]) {
    $(id).addEventListener('change', (e) => setFilter(key, e.currentTarget.value));
  }
  $('select-all').addEventListener('change', (e) => {
    const on = e.currentTarget.checked;
    for (const b of $('plot-table').tBodies[0].querySelectorAll('input[type=checkbox]')) {
      b.checked = on;
      on ? selected.add(Number(b.dataset.id)) : selected.delete(Number(b.dataset.id));
    }
    syncSelection();
  });
  $('bulk-reanalyze').addEventListener('click', reanalyze);
  $('bulk-compare').addEventListener('click', compare);
  $('export-csv').addEventListener('click', (e) => exportAs(e, 'csv'));
  $('export-geojson').addEventListener('click', (e) => exportAs(e, 'geojson'));
  $('import-file').addEventListener('change', importFile);
  document.addEventListener('sawahku:mode', onMode);
  window.addEventListener('popstate', fromPath);
  try {
    const { classes } = await api('/api/health-classes');
    fillSelect($('f-health'), [...classes].sort((a, b) => a.sort_order - b.sort_order).map((c) => [c.code, c.label_id]));
  } catch { /* the filter stays at "Semua kelas"; the table itself still loads */ }
  await refresh();
  fromPath();
}

if (typeof document !== 'undefined') main();
