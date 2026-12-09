// Riwayat Analisis: own analyses newest first, Lahan and Status filters, "Muat lebih banyak" (R74).
import { ready, setBreadcrumb } from '../shell.js';
import { api, apiPage } from '../lib/api.js';
import { h, toast, stateCard, setBusy, apiErrorText } from '../lib/ui.js';
import { stateForError } from '../lib/view-state.js';
import { STATUS_LABEL, SOURCE_LABEL } from '../lib/labels.js';
import { formatDateWib, formatPct, formatHa } from '../lib/format.js';

const $ = (id) => document.getElementById(id);
const LIMIT = 20;
let items = [];
let names = new Map();
let page = 1;
let hasMore = false;
let seq = 0; // stale-response guard: only the latest load may write

const fieldName = (a) => (a.field_id == null ? 'Belum ditautkan' : names.get(a.field_id) ?? `Lahan #${a.field_id}`);
const when = (a) => formatDateWib(a.finished_at || a.queued_at);
const area = (a) => (Number.isFinite(a.total_area_ha) ? formatHa(a.total_area_ha) : 'Hanya %');
const detail = (a) => `/app/analisis/${a.id}`;

function card(a) {
  return h('article', { class: 'card', 'data-id': a.id },
    h('h2', {}, when(a)),
    h('p', {}, fieldName(a)),
    h('p', {}, h('span', { class: a.status === 'failed' ? 'badge no' : 'badge ok' }, STATUS_LABEL[a.status] ?? a.status)),
    h('div', { class: 'row-actions' }, h('a', { class: 'btn sec', href: detail(a) }, 'Lihat hasil')));
}

function row(a) {
  const td = (label, ...c) => h('td', { 'data-label': label }, ...c);
  return h('tr', { 'data-id': a.id },
    td('Tanggal', when(a)), td('Lahan', fieldName(a)), td('Sumber', SOURCE_LABEL[a.ndvi_source] ?? a.ndvi_source),
    td('Status', STATUS_LABEL[a.status] ?? a.status), td('Rusak', formatPct(a.damaged_pct, 1, '–')), td('Luas', area(a)),
    td('Aksi', h('a', { href: detail(a) }, 'Lihat'),
      a.status === 'failed' && h('button', { type: 'button', class: 'btn sec', onclick: (e) => retry(e, a.id) }, 'Coba lagi')));
}

function render() {
  $('riwayat-cards').replaceChildren(...items.map(card));
  $('riwayat-table').tBodies[0].replaceChildren(...items.map(row));
  $('more').hidden = !hasMore;
}

async function retry(e, id) {
  const btn = e.currentTarget;
  setBusy(btn, true);
  try {
    await api(`/api/analyses/${id}/retry`, { method: 'POST' });
    const fresh = await api(`/api/analyses/${id}`);
    items = items.map((a) => (a.id === id ? { ...a, ...fresh } : a));
    render();
    document.querySelector(`#riwayat-table tr[data-id="${id}"] a`)?.focus();
    $('riwayat-live').textContent = `Analisis #${id} diantrekan ulang.`;
  } catch (err) {
    setBusy(btn, false);
    toast(apiErrorText(err), 'd');
  }
}

async function load(append) {
  const mine = ++seq;
  const next = append ? page + 1 : 1;
  const q = new URLSearchParams({ page: next, limit: LIMIT });
  for (const k of ['field_id', 'status']) if ($(k).value) q.set(k, $(k).value);
  try {
    const rows = await api(`/api/analyses?${q}`);
    if (mine !== seq) return;
    const before = items.length;
    items = append ? [...items, ...rows] : rows;
    page = next;
    hasMore = rows.length === LIMIT;
    $('riwayat-state').replaceChildren(...(items.length ? [] : [stateCard({
      kind: 'empty', title: 'Belum ada analisis', body: 'Hasil analisis foto drone akan tampil di sini.',
      action: { label: 'Unggah Foto Drone', href: '/app/unggah' },
    })]));
    render();
    $('riwayat-live').textContent = `${items.length} analisis ditampilkan.`;
    if (append && rows.length) { // keep keyboard position: first newly loaded row
      document.querySelector(`#riwayat-table tr[data-id="${items[before].id}"] a`)?.focus();
      if (!$('riwayat-table').offsetParent) document.querySelector(`#riwayat-cards [data-id="${items[before].id}"] a`)?.focus();
    }
  } catch (err) {
    if (mine !== seq) return;
    if (append) toast(apiErrorText(err), 'd');
    else {
      items = [];
      hasMore = false;
      render();
      $('riwayat-state').replaceChildren(stateCard(stateForError(err)));
    }
  } finally {
    if (mine === seq) setBusy($('more'), false);
  }
}

async function main() {
  setBreadcrumb([{ label: 'Dasbor', href: '/app/dasbor' }, { label: 'Riwayat Analisis' }]);
  await ready;
  try {
    // shortcut: first 100 fields name the rows; others show "Lahan #id"
    const { items: fields } = await apiPage('/api/fields?limit=100');
    names = new Map(fields.map((f) => [f.id, f.name]));
    $('field_id').append(...fields.map((f) => h('option', { value: f.id }, f.name)));
  } catch { /* rows fall back to "Lahan #id"; the list itself still loads */ }
  for (const id of ['field_id', 'status']) $(id).addEventListener('change', () => load(false));
  $('more').addEventListener('click', (e) => { setBusy(e.currentTarget, true); load(true); });
  await load(false);
}

if (typeof document !== 'undefined') main();
