// Admin Detail pengguna: account (with shared actions) plus the user's fields and analyses, read-only and audited.
import { ready, setBreadcrumb } from '../shell.js';
import { api } from '../lib/api.js';
import { h, stateCard } from '../lib/ui.js';
import { adminState } from '../lib/admin-flow.js';
import { areaText, badgeClass, sourceText, statusText } from '../lib/riwayat-flow.js';
import { formatDateWib, formatHa, formatPct } from '../lib/format.js';
import { PHASE_LABEL, ROLE_LABEL, USER_STATUS_LABEL, USER_TYPE_LABEL } from '../lib/labels.js';
import { renderPager } from '../components/pager.js';
import { renderUserActions } from '../components/user-actions.js';

const $ = (id) => document.getElementById(id);
const LIMIT = 10;
let me;
let id;
let names = new Map();
let seq = 0; // stale-response guard for analysis pages

const td = (label, ...c) => h('td', { 'data-label': label }, ...c);

function renderAccount(u) {
  setBreadcrumb([{ label: 'Admin', href: '/admin/users' }, { label: 'Pengguna', href: '/admin/users' }, { label: u.full_name || u.username }]);
  const rows = [['Nama', u.full_name], ['Nama pengguna', u.username], ['Peran', USER_TYPE_LABEL[u.user_type] ?? u.user_type],
    ['Akses', ROLE_LABEL[u.role] ?? u.role], ['Status', USER_STATUS_LABEL[u.status] ?? u.status], ['Email', u.email],
    ['Nomor WhatsApp', u.phone], ['Terdaftar', formatDateWib(u.created_at)], ['Terakhir masuk', formatDateWib(u.last_login_at)]];
  const actions = h('div', { class: 'row-actions' });
  renderUserActions(actions, u, me, {
    onChange: (updated) => {
      renderAccount(updated);
      $('account-h').focus(); // the clicked button is gone after the re-render
    },
  });
  $('account-body').replaceChildren(
    h('dl', { class: 'kv' }, ...rows.flatMap(([k, v]) => [h('dt', {}, k), h('dd', {}, v || '–')])),
    actions,
    h('p', {}, h('a', { href: `/admin/audit-log?actor_id=${u.id}` }, 'Lihat aktivitas akun ini di log audit')));
}

function renderFields(items) {
  names = new Map(items.map((f) => [f.id, f.name]));
  $('fields-state').replaceChildren(...(items.length ? [] : [stateCard({ kind: 'empty', title: 'Pengguna ini belum punya lahan.' })]));
  $('fields-table').hidden = !items.length;
  $('fields-table').tBodies[0].replaceChildren(...items.map((f) => h('tr', {},
    td('Nama lahan', f.name), td('Fase', PHASE_LABEL[f.growth_phase] ?? '–'),
    td('Lokasi', [f.village, f.district, f.regency].filter(Boolean).join(', ') || '–'),
    td('Luas', formatHa(f.area_ha)), td('Dibuat', formatDateWib(f.created_at)),
    td('Aksi', h('a', { href: `/app/lahan/${f.id}` }, 'Lihat')))));
}

const fieldName = (a) => (a.field_id == null ? 'Belum ditautkan' : names.get(a.field_id) ?? `Lahan #${a.field_id}`);

function renderAnalyses(res, page) {
  $('analyses-state').replaceChildren(...(res.items.length ? [] : [stateCard({ kind: 'empty', title: 'Belum ada analisis.' })]));
  $('analyses-table').hidden = !res.items.length;
  $('analyses-table').tBodies[0].replaceChildren(...res.items.map((a) => h('tr', {},
    td('Tanggal', formatDateWib(a.finished_at || a.queued_at)), td('Lahan', fieldName(a)), td('Sumber', sourceText(a.ndvi_source)),
    td('Status', h('span', { class: badgeClass(a.status) }, statusText(a.status))),
    td('Rusak', formatPct(a.damaged_pct, 1, '–')), td('Luas', areaText(a)),
    td('Aksi', h('a', { href: `/app/analisis/${a.id}` }, 'Lihat')))));
  if (res.total > LIMIT) renderPager($('analyses-pager'), { page, total: res.total, limit: LIMIT, onPage: (p) => loadAnalyses(p) });
  else $('analyses-pager').replaceChildren();
}

function fail(stateId, tableId, err) {
  $(tableId).tBodies[0].replaceChildren();
  $(tableId).hidden = true;
  $(stateId).replaceChildren(stateCard(adminState(err)));
}

const fetchAnalyses = (page) => api(`/api/admin/users/${id}/analyses?page=${page}&limit=${LIMIT}`);

async function loadAnalyses(page) {
  const mine = ++seq;
  try {
    const res = await fetchAnalyses(page);
    if (mine === seq) renderAnalyses(res, page);
  } catch (err) {
    if (mine !== seq) return;
    fail('analyses-state', 'analyses-table', err); // the pager stays, so the user can retry the page
    $('analyses-state').focus(); // the clicked pager button may be gone; keep focus on the visible error
  }
}

async function main() {
  id = Number(/^\/admin\/users\/(\d+)/.exec(location.pathname)?.[1]);
  $('analyses-state').tabIndex = -1;
  const crumb = (label) => setBreadcrumb([{ label: 'Admin', href: '/admin/users' }, { label: 'Pengguna', href: '/admin/users' }, { label }]);
  // Whole-page failure (bad id, 404, 403): fields and analyses are never requested.
  const failPage = (card) => {
    crumb('Tidak ditemukan');
    for (const s of ['user-fields', 'user-analyses']) $(s).hidden = true;
    $('account-body').replaceChildren(card);
  };
  crumb('…');
  me = await ready;
  if (!Number.isInteger(id) || id < 1) {
    failPage(stateCard({ kind: 'missing', title: 'Data tidak ditemukan', body: 'Data mungkin sudah dihapus.' }));
    return;
  }
  try {
    renderAccount(await api(`/api/admin/users/${id}`));
  } catch (err) {
    failPage(stateCard(adminState(err)));
    return;
  }
  // Both start together; analysis rows need the field names, so render after both settle.
  const [fields, analyses] = await Promise.allSettled([api(`/api/admin/users/${id}/fields`), fetchAnalyses(1)]);
  if (fields.status === 'fulfilled') renderFields(fields.value.items);
  else fail('fields-state', 'fields-table', fields.reason);
  if (analyses.status === 'fulfilled') renderAnalyses(analyses.value, 1);
  else fail('analyses-state', 'analyses-table', analyses.reason);
}

if (typeof document !== 'undefined') main();
