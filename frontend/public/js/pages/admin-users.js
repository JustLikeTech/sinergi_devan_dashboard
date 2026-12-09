// Admin Pengguna: filterable account list with suspend, restore, admin access and reset code (components/user-actions.js).
import { ready, setBreadcrumb } from '../shell.js';
import { api } from '../lib/api.js';
import { h, stateCard } from '../lib/ui.js';
import { adminState, filtersFromSearch, userQuery, userRow, USER_COLUMNS } from '../lib/admin-flow.js';
import { renderPager } from '../components/pager.js';
import { renderUserActions } from '../components/user-actions.js';

const $ = (id) => document.getElementById(id);
const LIMIT = 20;
const FIELDS = { q: 'uf-q', status: 'uf-status', user_type: 'uf-type', role: 'uf-role' };
let me;
let items = [];
let page = 1;
let total = 0;
let applied = {};
let seq = 0; // stale-response guard: only the latest load may write

const readFilters = () => Object.fromEntries(Object.entries(FIELDS).map(([k, id]) => [k, $(id).value.trim()]));

function row(u) {
  const { id, cells } = userRow(u);
  const actions = h('span', { class: 'row-actions' });
  const link = h('a', { href: `/admin/users/${id}` }, 'Lihat');
  renderUserActions(actions, u, me, { onChange });
  const tds = cells.slice(0, -1).map((c, i) => h('td', { 'data-label': USER_COLUMNS[i] }, c));
  return h('tr', { 'data-id': id }, ...tds, h('td', { 'data-label': 'Aksi' }, link, actions));
}

function render() {
  $('users-table').tBodies[0].replaceChildren(...items.map(row));
  const nonEmpty = Object.values(applied).some(Boolean);
  $('users-state').replaceChildren(...(items.length ? [] : [stateCard({
    kind: 'empty', title: 'Tidak ada pengguna yang cocok.',
    action: nonEmpty ? { label: 'Hapus filter', onClick: clearFilters } : null,
  })]));
  $('users-live').textContent = `${total} pengguna ditemukan.`;
  if (total > LIMIT) renderPager($('users-pager'), { page, total, limit: LIMIT, onPage: (p) => load(p) });
  else $('users-pager').replaceChildren();
}

// Runs from the dialog's onClose: the old opener is gone, so focus goes to the updated row.
function onChange(updated) {
  items = items.map((u) => (u.id === updated.id ? updated : u));
  render();
  document.querySelector(`#users-table tr[data-id="${updated.id}"] a`)?.focus();
}

function clearFilters() {
  for (const id of Object.values(FIELDS)) $(id).value = '';
  load(1, true).then(() => $('uf-q').focus());
}

async function load(next, fromForm = false) {
  const mine = ++seq;
  if (fromForm) {
    applied = readFilters();
    const q = new URLSearchParams(Object.entries(applied).filter(([, v]) => v)).toString();
    history.replaceState(null, '', `/admin/users${q ? `?${q}` : ''}`); // no page/limit: a bookmark opens page 1
  }
  $('users-live').textContent = 'Memuat…';
  try {
    const res = await api(`/api/admin/users${userQuery(applied, next, LIMIT)}`);
    if (mine !== seq) return;
    items = res.items;
    total = res.total;
    page = next;
    render();
  } catch (err) {
    if (mine !== seq) return;
    items = [];
    total = 0;
    $('users-table').tBodies[0].replaceChildren();
    $('users-pager').replaceChildren();
    $('users-state').replaceChildren(stateCard(adminState(err)));
    $('users-live').textContent = 'Gagal memuat pengguna.';
  }
}

async function main() {
  setBreadcrumb([{ label: 'Admin', href: '/admin/users' }, { label: 'Pengguna' }]);
  me = await ready;
  applied = filtersFromSearch(location.search);
  for (const [k, id] of Object.entries(FIELDS)) $(id).value = applied[k];
  $('user-filter').addEventListener('submit', (e) => {
    e.preventDefault();
    load(1, true);
  });
  await load(1);
}

if (typeof document !== 'undefined') main();
