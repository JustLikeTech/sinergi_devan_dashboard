// Admin Log Audit: filterable, paged read of audit rows. Rincian is built from a whitelist (auditDetailText), so no contact data or codes.
import { ready, setBreadcrumb } from '../shell.js';
import { api } from '../lib/api.js';
import { h, stateCard } from '../lib/ui.js';
import { adminState, auditQuery, auditRow, AUDIT_COLUMNS } from '../lib/admin-flow.js';
import { AUDIT_ACTION_LABEL } from '../lib/labels.js';
import { renderPager } from '../components/pager.js';

const $ = (id) => document.getElementById(id);
const LIMIT = 20;
let items = [];
let page = 1;
let total = 0;
let applied = { action: '', actor_id: '' };
let seq = 0; // stale-response guard: only the latest load may write

function filtersFromSearch(search) {
  const p = new URLSearchParams(search);
  const action = p.get('action') ?? '';
  const actor = p.get('actor_id') ?? '';
  return { action: Object.hasOwn(AUDIT_ACTION_LABEL, action) ? action : '', actor_id: /^\d+$/.test(actor) ? actor : '' };
}

// Only users link out; the log itself never opens farmer data.
function row(a) {
  const { id, cells } = auditRow(a);
  const tds = cells.map((c, i) => {
    const content = i === 3 && a.entity === 'user' && a.entity_id != null ? h('a', { href: `/admin/users/${a.entity_id}` }, c) : c;
    return h('td', { 'data-label': AUDIT_COLUMNS[i] }, content);
  });
  return h('tr', { 'data-id': id }, ...tds);
}

function render() {
  $('audit-table').tBodies[0].replaceChildren(...items.map(row));
  $('audit-state').replaceChildren(...(items.length ? [] : [stateCard({ kind: 'empty', title: 'Tidak ada catatan yang cocok.' })]));
  $('audit-live').textContent = `${total} catatan.`;
  if (total > LIMIT) renderPager($('audit-pager'), { page, total, limit: LIMIT, onPage: (p) => load(p) });
  else $('audit-pager').replaceChildren();
}

async function load(next, fromForm = false) {
  const mine = ++seq;
  if (fromForm) {
    applied = { action: $('af-action').value, actor_id: $('af-actor').value.trim().replace(/\D/g, '') };
    $('af-actor').value = applied.actor_id;
    const q = new URLSearchParams(Object.entries(applied).filter(([, v]) => v)).toString();
    history.replaceState(null, '', `/admin/audit-log${q ? `?${q}` : ''}`);
  }
  $('audit-live').textContent = 'Memuat…';
  try {
    const res = await api(`/api/admin/audit-logs${auditQuery(applied, next, LIMIT)}`);
    if (mine !== seq) return;
    items = res.items;
    total = res.total;
    page = next;
    render();
  } catch (err) {
    if (mine !== seq) return;
    items = [];
    total = 0;
    $('audit-table').tBodies[0].replaceChildren();
    $('audit-pager').replaceChildren();
    $('audit-state').replaceChildren(stateCard(adminState(err)));
    $('audit-live').textContent = 'Gagal memuat log audit.';
  }
}

async function main() {
  setBreadcrumb([{ label: 'Admin', href: '/admin/users' }, { label: 'Log Audit' }]);
  await ready;
  const sel = $('af-action');
  const byLabel = Object.entries(AUDIT_ACTION_LABEL).sort((a, b) => a[1].localeCompare(b[1], 'id'));
  sel.append(...byLabel.map(([k, label]) => h('option', { value: k }, label)));
  applied = filtersFromSearch(location.search);
  sel.value = applied.action;
  $('af-actor').value = applied.actor_id;
  $('audit-filter').addEventListener('submit', (e) => {
    e.preventDefault();
    load(1, true);
  });
  await load(1);
}

if (typeof document !== 'undefined') main();
