// Riwayat Analisis: own analyses newest first, Lahan and Status filters, "Muat lebih banyak" (R74).
import { ready, setBreadcrumb } from '../shell.js';
import { api, apiPage } from '../lib/api.js';
import { h, toast, stateCard, setBusy, isBusy, apiErrorText } from '../lib/ui.js';
import { stateForError } from '../lib/view-state.js';
import { formatDateWib, formatPct } from '../lib/format.js';
import { areaText, statusText, sourceText, badgeClass, listQuery } from '../lib/riwayat-flow.js';

const $ = (id) => document.getElementById(id);
const LIMIT = 20;
let items = [];
let names = new Map();
let page = 1;
let hasMore = false;
let seq = 0; // stale-response guard: only the latest load may write
let loading = false;
let applied = { field_id: '', status: '' }; // filters of the list on screen; load-more pages with these

const fieldName = (a) => (a.field_id == null ? 'Belum ditautkan' : names.get(a.field_id) ?? `Lahan #${a.field_id}`);
const when = (a) => formatDateWib(a.finished_at || a.queued_at);
const detail = (a) => `/app/analisis/${a.id}`;

function card(a) {
  return h('article', { class: 'card', 'data-id': a.id },
    h('h2', {}, when(a)),
    h('p', {}, fieldName(a)),
    h('p', {}, h('span', { class: badgeClass(a.status) }, statusText(a.status))),
    h('div', { class: 'row-actions' }, h('a', { class: 'btn sec', href: detail(a) }, 'Lihat hasil')));
}

function row(a) {
  const td = (label, ...c) => h('td', { 'data-label': label }, ...c);
  return h('tr', { 'data-id': a.id },
    td('Tanggal', when(a)), td('Lahan', fieldName(a)), td('Sumber', sourceText(a.ndvi_source)),
    td('Status', statusText(a.status)), td('Rusak', formatPct(a.damaged_pct, 1, '–')), td('Luas', areaText(a)),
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
  if (isBusy(btn)) return;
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

const emptyState = () => (applied.field_id || applied.status
  ? stateCard({ kind: 'empty', title: 'Tidak ada analisis yang cocok dengan filter.', action: { label: 'Hapus filter', onClick: clearFilters } })
  : stateCard({
    kind: 'empty', title: 'Belum ada analisis', body: 'Hasil analisis foto drone akan tampil di sini.',
    action: { label: 'Unggah Foto Drone', href: '/app/unggah' },
  }));

function clearFilters() {
  $('field_id').value = '';
  $('status').value = '';
  load(false).then(() => $('field_id').focus());
}

async function load(append) {
  const mine = ++seq;
  loading = true;
  const next = append ? page + 1 : 1;
  if (!append) {
    applied = { field_id: $('field_id').value, status: $('status').value };
    $('riwayat-live').textContent = 'Memuat…';
  }
  try {
    const rows = await api(`/api/analyses${listQuery(applied, next, LIMIT)}`);
    if (mine !== seq) return;
    const before = items.length;
    items = append ? [...items, ...rows] : rows;
    page = next;
    hasMore = rows.length === LIMIT;
    $('riwayat-state').replaceChildren(...(items.length ? [] : [emptyState()]));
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
      $('riwayat-live').textContent = 'Gagal memuat analisis.'; // not "Memuat…" forever
    }
  } finally {
    if (mine === seq) {
      loading = false;
      $('more').removeAttribute('aria-disabled');
      $('more').textContent = 'Muat lebih banyak';
    }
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
  $('more').addEventListener('click', (e) => {
    const btn = e.currentTarget;
    if (loading) return; // aria-disabled keeps focus; ignore clicks while any load is in flight
    btn.setAttribute('aria-disabled', 'true');
    btn.textContent = 'Memuat…';
    load(true).then(() => { if (!document.activeElement || document.activeElement === document.body) $('main').focus(); });
  });
  await load(false);
}

if (typeof document !== 'undefined') main();
