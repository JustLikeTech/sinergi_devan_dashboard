// Kelompok Tani: my groups, read-only group summary, members, create group.
import { ready, setBreadcrumb } from '../shell.js';
import { api } from '../lib/api.js';
import { h, toast, stateCard, openDialog, showApiError, showFieldErrors, clearFieldErrors, apiErrorText } from '../lib/ui.js';
import { stateForError } from '../lib/view-state.js';
import { GROUP_ROLE_LABEL } from '../lib/labels.js';
import { formatDateOnly, formatDateWib, formatHa, formatPct } from '../lib/format.js';
import { canDissolve, groupActions, isMember, normalizeUsername } from '../lib/groups-flow.js';

const $ = (id) => document.getElementById(id);
const NONE = '–';
let me = null;
let classes = [];
let seq = 0; // stale-response guard: only the latest load may write
let loaded = false;
const busy = new Set(); // forms/buttons with a request in flight (aria-disabled, so focus stays)

const readOnly = () => me?.role === 'admin';
const classLabel = (code) => classes.find((c) => c.code === code)?.label_id ?? NONE;
const photo = (d) => (d ? formatDateWib(d) : 'Belum ada foto');

function swatch(color) {
  const el = h('span', { class: 'swatch', 'aria-hidden': 'true' });
  el.style.backgroundColor = color; // CSSOM, not a style attribute
  return el;
}

function summaryBlock(s) {
  return h('div', {},
    h('dl', { class: 'facts' },
      h('div', {}, h('dt', {}, 'Jumlah petak'), h('dd', {}, String(s.field_count))),
      h('div', {}, h('dt', {}, 'Total luas'), h('dd', {}, formatHa(s.total_ha))),
      h('div', {}, h('dt', {}, 'Luas rusak'), h('dd', {}, formatHa(s.damaged_ha))),
      h('div', {}, h('dt', {}, 'Perlu dicek'), h('dd', {}, `${s.fields_flagged} petak perlu dicek`)),
      h('div', {}, h('dt', {}, 'Foto terakhir'), h('dd', {}, photo(s.latest_photo_date)))),
    h('ul', { class: 'class-rows' }, s.classes.map((c) => h('li', {},
      swatch(c.color), h('span', {}, c.label), h('span', {}, `${formatPct(c.pct, 1, NONE)} · ${formatHa(c.ha)}`)))));
}

function fieldsBlock(s) {
  if (!s.fields.length) return h('p', { class: 'help' }, 'Belum ada lahan yang dibagikan ke kelompok ini.');
  const cards = h('div', { class: 'only-amatir cards-grid' }, s.fields.map((f) => h('article', { class: 'card field-card' },
    h('h4', {}, f.name),
    h('p', {}, `Pemilik: ${f.owner_username}`),
    h('p', {}, `${formatPct(f.pct_sehat, 1, NONE)} sehat`),
    h('p', {}, `Foto terakhir: ${photo(f.photo_date)}`))));
  const th = (t) => h('th', { scope: 'col' }, t);
  const td = (label, ...c) => h('td', { 'data-label': label }, ...c);
  const table = h('div', { class: 'only-pro table-wrap' }, h('table', { class: 'cards data' },
    h('thead', {}, h('tr', {}, ['Petak', 'Pemilik', 'Luas', 'Kelas dominan', '% Sehat', 'Rusak %', 'Foto terakhir'].map(th))),
    h('tbody', {}, s.fields.map((f) => h('tr', {},
      td('Petak', f.name), td('Pemilik', f.owner_username), td('Luas', formatHa(f.area_ha)),
      td('Kelas dominan', f.dominant_class ? classLabel(f.dominant_class) : NONE),
      td('% Sehat', formatPct(f.pct_sehat, 1, NONE)), td('Rusak %', formatPct(f.damaged_pct, 1, NONE)),
      td('Foto terakhir', photo(f.photo_date)))))));
  return h('div', {}, cards, table);
}

function memberRow(g, m, acts) {
  const mine = m.user_id === me.id;
  return h('li', { 'data-user': m.user_id },
    h('span', {}, h('strong', {}, m.full_name), ` @${m.username} `),
    h('span', { class: 'badge ok' }, GROUP_ROLE_LABEL[m.group_role] ?? m.group_role),
    h('span', { class: 'help' }, ` Bergabung ${formatDateOnly(m.joined_at)}`),
    !mine && !readOnly() && acts.canRemove(m) && h('button', { type: 'button', class: 'btn sec', onclick: () => confirmRemove(g, m) },
      'Keluarkan', h('span', { class: 'visually-hidden' }, ` ${m.full_name}`)));
}

function addForm(g) {
  const id = `add-${g.id}`;
  return h('form', { class: 'add-member', novalidate: true, onsubmit: (e) => addMember(e, g) },
    h('h3', {}, 'Tambah anggota'),
    h('div', { class: 'fld' }, h('label', { class: 'f', for: `${id}-u` }, 'Nama pengguna'),
      h('div', { class: 'inp' }, h('input', { id: `${id}-u`, name: 'username', type: 'text', autocomplete: 'off', maxlength: 50 })),
      h('p', { class: 'help err', id: `${id}-u-error`, hidden: true })),
    h('div', { class: 'fld' }, h('label', { class: 'f', for: `${id}-r` }, 'Peran'),
      h('div', { class: 'inp' }, h('select', { id: `${id}-r`, name: 'group_role' },
        h('option', { value: 'member' }, GROUP_ROLE_LABEL.member), h('option', { value: 'leader' }, GROUP_ROLE_LABEL.leader)))),
    h('div', { class: 'row-actions' }, h('button', { type: 'submit', class: 'btn' }, 'Tambah')));
}

function groupSection(g, sum) {
  const acts = groupActions(g, me.id);
  const place = [g.village, g.regency].filter(Boolean).join(', ');
  return h('section', { class: 'card', 'aria-labelledby': `g${g.id}-h`, 'data-group': g.id },
    h('h2', { id: `g${g.id}-h`, tabindex: '-1' }, g.name),
    h('p', {}, place || 'Wilayah belum diisi', ' ', h('span', { class: 'badge ok' }, GROUP_ROLE_LABEL[g.my_role] ?? g.my_role)),
    sum.error ? stateCard(stateForError(sum.error)) : [summaryBlock(sum), h('h3', {}, 'Petak kelompok'), fieldsBlock(sum)],
    h('h3', {}, 'Anggota'),
    h('ul', { class: 'zone-rows' }, g.members.map((m) => memberRow(g, m, acts))),
    acts.canAdd && !readOnly() && addForm(g),
    acts.canLeave && !readOnly() && h('div', { class: 'row-actions' },
      h('button', { type: 'button', class: 'btn sec', onclick: () => confirmLeave(g) }, 'Keluar dari kelompok'),
      canDissolve(g, me) && h('button', { type: 'button', class: 'btn sec danger', onclick: (e) => confirmDissolve(e, g) }, 'Bubarkan kelompok')));
}

async function load() {
  const mine = ++seq;
  try {
    const [groups, hc] = await Promise.all([api('/api/groups/mine'), api('/api/health-classes')]);
    const sums = await Promise.allSettled(groups.map((g) => api(`/api/dashboard/group/${g.id}`)));
    if (mine !== seq) return false;
    classes = hc.classes;
    $('groups-state').replaceChildren(...(groups.length ? [] : [stateCard({
      kind: 'empty', title: 'Anda belum bergabung dengan kelompok tani',
      body: `Buat kelompok baru, atau minta ketua kelompok menambahkan nama pengguna Anda: ${me.username}.`,
    })]));
    $('groups').replaceChildren(...groups.map((g, i) => groupSection(g, sums[i].status === 'fulfilled' ? sums[i].value : { error: sums[i].reason })));
    loaded = true;
    $('groups-live').textContent = `${groups.length} kelompok ditampilkan.`;
    return true;
  } catch (err) {
    if (mine !== seq) return false;
    if (loaded) toast(apiErrorText(err), 'd');
    else $('groups-state').replaceChildren(stateCard(stateForError(err)));
    return false;
  }
}

const focusGroup = (id) => ($(`g${id}-h`) ?? document.querySelector('#groups h2') ?? $('cg-name')).focus();

const MEMBER_ERR = { user_not_found: 'Nama pengguna tidak ditemukan.', already_member: 'Pengguna sudah menjadi anggota kelompok ini.' };

async function addMember(e, g) {
  e.preventDefault();
  const form = e.currentTarget;
  const input = form.elements.username;
  const username = normalizeUsername(input.value);
  const fail = (detail) => showFieldErrors(form, [{ field: 'username', detail }]);
  if (busy.has(form)) return;
  if (!username) return fail('Isi nama pengguna.');
  if (isMember(g, username)) return fail(MEMBER_ERR.already_member);
  clearFieldErrors(form);
  busy.add(form);
  const btn = form.querySelector('button[type=submit]');
  btn.setAttribute('aria-disabled', 'true');
  try {
    await api(`/api/groups/${g.id}/members`, { method: 'POST', json: { username, group_role: form.elements.group_role.value } });
    const ok = await load();
    busy.delete(form);
    btn.removeAttribute('aria-disabled'); // load() failed: the old form stays on screen
    if (ok) toast('Anggota ditambahkan.');
    document.querySelector(`[data-group="${g.id}"] input[name=username]`)?.focus();
  } catch (err) {
    busy.delete(form);
    btn.removeAttribute('aria-disabled');
    if (MEMBER_ERR[err.code]) fail(MEMBER_ERR[err.code]);
    else showApiError(form, err, { username: 'username' });
  }
}

// One confirm dialog for removing a member and for leaving; errors (last_leader, ...) stay inside it.
function confirmDelete({ title, text, label, g, userId, after }) {
  openDialog({
    title, body: h('p', {}, text),
    actions: [
      { label: 'Batal', kind: 'sec', onClick: (ctx) => ctx.close() },
      {
        label, kind: 'danger',
        onClick: async (ctx) => {
          ctx.setError(null);
          ctx.setBusy(true);
          try {
            await api(`/api/groups/${g.id}/members/${userId}`, { method: 'DELETE' });
          } catch (err) {
            ctx.setBusy(false);
            ctx.setError(err);
            return;
          }
          ctx.setBusy(false);
          ctx.close();
          await load();
          after();
        },
      },
    ],
  });
}

const confirmRemove = (g, m) => confirmDelete({
  title: 'Keluarkan anggota?', label: 'Keluarkan', g, userId: m.user_id,
  text: `${m.full_name} akan dikeluarkan dari ${g.name}. Lahan yang dibagikannya tidak lagi tampil di kelompok ini.`,
  after: () => focusGroup(g.id),
});

const confirmLeave = (g) => confirmDelete({
  title: 'Keluar dari kelompok?', label: 'Keluar', g, userId: me.id,
  text: 'Lahan yang Anda bagikan tidak lagi tampil di kelompok ini.',
  after: () => focusGroup(null),
});

function confirmDissolve(e, g) {
  const opener = e.currentTarget; // captured before the first await
  openDialog({
    title: 'Bubarkan kelompok?',
    body: h('p', {}, 'Semua anggota keluar dan lahan tidak lagi terhubung ke kelompok ini. Tindakan ini tidak bisa dibatalkan.'),
    actions: [
      { label: 'Batal', kind: 'sec', onClick: (ctx) => ctx.close() },
      {
        label: 'Bubarkan', kind: 'danger',
        onClick: async (ctx) => {
          ctx.setError(null);
          ctx.setBusy(true);
          try {
            await api(`/api/groups/${g.id}`, { method: 'DELETE' });
          } catch (err) {
            ctx.setBusy(false);
            ctx.setError(err);
            return;
          }
          ctx.setBusy(false);
          ctx.close();
          const ok = await load();
          if (ok) toast('Kelompok dibubarkan.');
          if (opener.isConnected) opener.focus(); else focusGroup(null);
        },
      },
    ],
  });
}

async function createGroup(e) {
  e.preventDefault();
  const form = e.currentTarget;
  if (busy.has(form)) return;
  const name = form.elements.name.value.trim();
  if (!name) return showFieldErrors(form, [{ field: 'name', detail: 'Isi nama kelompok.' }]);
  clearFieldErrors(form);
  busy.add(form);
  const btn = form.querySelector('button[type=submit]');
  btn.setAttribute('aria-disabled', 'true');
  try {
    const body = { name, regency: form.elements.regency.value.trim() || null, village: form.elements.village.value.trim() || null };
    const g = await api('/api/groups', { method: 'POST', json: body });
    form.reset();
    const ok = await load();
    busy.delete(form);
    if (ok) toast('Kelompok dibuat. Anda menjadi ketua.');
    focusGroup(g.id);
  } catch (err) {
    busy.delete(form);
    showApiError(form, err, { name: 'name', regency: 'regency', village: 'village' });
  } finally {
    btn.removeAttribute('aria-disabled');
  }
}

async function main() {
  setBreadcrumb([{ label: 'Dasbor', href: '/app/dasbor' }, { label: 'Kelompok Tani' }]);
  me = await ready;
  $('create-group').closest('section').hidden = readOnly();
  $('create-group').addEventListener('submit', createGroup);
  await load();
}

if (typeof document !== 'undefined') main();
