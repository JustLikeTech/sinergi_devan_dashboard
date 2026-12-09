// Admin Laporan: aggregate counts only (no personal data), re-fetched on demand.
import { ready, setBreadcrumb } from '../shell.js';
import { api } from '../lib/api.js';
import { h, isBusy, setBusy, stateCard } from '../lib/ui.js';
import { adminState, reportSections } from '../lib/admin-flow.js';
import { formatDateWib } from '../lib/format.js';

const $ = (id) => document.getElementById(id);

function card({ title, rows }) {
  const body = h('div', { class: 'table-wrap' }, h('table', { class: 'data' },
    h('tbody', {}, ...rows.map((r) => h('tr', {}, h('th', { scope: 'row' }, r.label), h('td', {}, r.value))))));
  const extra = title === 'Permintaan hapus akun' ? [
    h('p', {}, h('a', { href: '/admin/audit-log?action=delete_request' }, 'Lihat di log audit')),
    h('p', { class: 'help' }, 'Penghapusan akun dikerjakan pengembang (belum ada tombol di v1).')] : [];
  return h('section', { class: 'card' }, h('h2', {}, title), body, ...extra);
}

async function load(btn) {
  if (isBusy(btn)) return;
  setBusy(btn, true);
  $('report-live').textContent = 'Memuat…';
  try {
    const summary = await api('/api/admin/reports/summary');
    $('report').replaceChildren(...reportSections(summary).map(card));
    const time = formatDateWib(new Date().toISOString()).split(', ')[1] ?? '';
    $('report-live').textContent = `Diperbarui ${time}`;
  } catch (err) {
    $('report').replaceChildren(stateCard(adminState(err)));
    $('report-live').textContent = 'Gagal memuat laporan.';
  } finally {
    setBusy(btn, false);
  }
}

async function main() {
  setBreadcrumb([{ label: 'Admin', href: '/admin/users' }, { label: 'Laporan' }]);
  await ready;
  const btn = $('report-reload');
  btn.addEventListener('click', (e) => load(e.currentTarget));
  await load(btn);
}

if (typeof document !== 'undefined') main();
