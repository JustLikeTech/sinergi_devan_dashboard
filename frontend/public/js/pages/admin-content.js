// Admin Konten & Pengaturan: health-class scheme activation and typed system-setting forms.
import { ready, setBreadcrumb } from '../shell.js';
import { api } from '../lib/api.js';
import { h, isBusy, openDialog, stateCard, toast } from '../lib/ui.js';
import { SETTING_FORMS, READONLY_SETTINGS, adminState, settingInputs, settingValue } from '../lib/admin-flow.js';
import { formatDateWib, formatDecimal } from '../lib/format.js';

const $ = (id) => document.getElementById(id);
const SAVE_NOTE = 'Perubahan langsung berlaku untuk semua pengguna dan dicatat di log audit.';
const SCHEME_NOTE = 'Skema aktif dipakai untuk legenda dan ringkasan dasbor serta analisis NDVI asli. Analisis sintetis tetap memakai skema model masing-masing; hasil lama tidak berubah.';

const ndviText = (c) => {
  if (c.ndvi_min == null) return `< ${formatDecimal(c.ndvi_max)}`;
  if (c.ndvi_max == null) return `≥ ${formatDecimal(c.ndvi_min)}`;
  return `${formatDecimal(c.ndvi_min)}–${formatDecimal(c.ndvi_max)}`;
};

const updatedNote = (iso) => `Terakhir diubah ${formatDateWib(iso) || '–'}`;

// ---- schemes
function activate(scheme) {
  let done = false;
  openDialog({
    title: `Aktifkan skema ${scheme.name}?`,
    body: h('div', {}, h('p', {}, 'Legenda berubah untuk semua pengguna.'), h('p', {}, SCHEME_NOTE)),
    actions: [{ label: 'Batal', kind: 'sec', autofocus: true, onClick: (c) => c.close() }, {
      label: 'Aktifkan',
      onClick: async (ctx) => {
        ctx.setBusy(true);
        try {
          await api(`/api/admin/health-class-schemes/${scheme.id}/activate`, { method: 'PUT' });
        } catch (err) {
          ctx.setBusy(false);
          ctx.setError(err);
          return;
        }
        ctx.setBusy(false);
        done = true;
        ctx.close();
      },
    }],
    onClose: async () => { // the opener button is gone after the reload, so focus the heading
      if (!done) return;
      await loadSchemes();
      $('schemes-h').focus();
      toast(`Skema ${scheme.name} aktif.`);
    },
  });
}

// style property, not a style attribute: an attribute string is blocked by a strict style-src CSP
function swatch(color) {
  const el = h('span', { class: 'swatch' });
  el.style.backgroundColor = color;
  return el;
}

function schemeCard(s) {
  const rows = s.classes.map((c) => h('tr', {},
    h('td', { 'data-label': 'Kelas' }, swatch(c.color_hex), ' ', c.label_id),
    h('td', { 'data-label': 'Rentang NDVI' }, ndviText(c)),
    h('td', { 'data-label': 'Rusak?' }, c.is_damaged ? 'Ya' : 'Tidak')));
  return h('div', { class: 'card' },
    h('h3', {}, s.name, ' ', s.is_active && h('span', { class: 'badge ok' }, 'Aktif')),
    h('p', { class: 'help' }, `Kode: ${s.code}`),
    h('div', { class: 'table-wrap' }, h('table', { class: 'cards data' },
      h('thead', {}, h('tr', {}, h('th', {}, 'Kelas'), h('th', {}, 'Rentang NDVI'), h('th', {}, 'Rusak?'))),
      h('tbody', {}, rows))),
    !s.is_active && h('button', { type: 'button', class: 'btn sec', onclick: () => activate(s) }, 'Aktifkan skema'));
}

async function loadSchemes() {
  try {
    const list = await api('/api/admin/health-class-schemes');
    $('schemes-state').replaceChildren();
    $('schemes-body').replaceChildren(...list.map(schemeCard));
  } catch (err) {
    $('schemes-body').replaceChildren();
    $('schemes-state').replaceChildren(stateCard(adminState(err)));
  }
}

// ---- settings
function settingForm(form, row) {
  const note = h('p', { class: 'help' }, updatedNote(row.updated_at));
  const inputs = settingInputs(form, row.value);
  const fields = inputs.map((i, n) => h('div', { class: 'fld' },
    h('label', { class: 'f', for: i.id }, i.label),
    h('div', { class: 'inp' }, h('input', { id: i.id, type: 'text', inputmode: form.fields[n].type === 'int' ? 'numeric' : 'decimal',
      value: i.value, autocomplete: 'off', 'aria-describedby': `${i.id}-h ${i.id}-e` })),
    h('p', { class: 'help', id: `${i.id}-h` }, `Antara ${formatDecimal(i.min, 0)} dan ${formatDecimal(i.max, 0)}.`),
    h('p', { class: 'help err', id: `${i.id}-e`, hidden: true })));
  const save = (value) => {
    let ok = false;
    openDialog({
      title: `Simpan ${form.title}?`, body: h('p', {}, SAVE_NOTE),
      actions: [{ label: 'Batal', kind: 'sec', autofocus: true, onClick: (c) => c.close() }, {
        label: 'Simpan',
        onClick: async (ctx) => {
          ctx.setBusy(true);
          try {
            const res = await api(`/api/admin/settings/${form.key}`, { method: 'PUT', json: { value } });
            note.textContent = updatedNote(res.updated_at);
            ok = true;
          } catch (err) {
            ctx.setBusy(false);
            ctx.setError(err); // setting_invalid and others stay in the dialog
            return;
          }
          ctx.setBusy(false);
          ctx.close();
        },
      }],
      onClose: () => { if (ok) toast('Pengaturan disimpan.'); },
    });
  };
  const submit = h('button', { type: 'submit', class: 'btn' }, 'Simpan');
  return h('form', { class: 'card', novalidate: true,
    onsubmit: (e) => {
      e.preventDefault();
      if (isBusy(submit)) return;
      for (const i of inputs) {
        $(i.id).removeAttribute('aria-invalid');
        $(`${i.id}-e`).hidden = true;
      }
      const raw = {};
      for (const i of inputs) raw[i.name ?? 'value'] = $(i.id).value;
      const r = settingValue(form, raw);
      if (!r.error) { save(r.value); return; }
      const el = $(inputs.find((i) => i.name === r.name).id);
      el.setAttribute('aria-invalid', 'true');
      const err = $(`${el.id}-e`);
      err.textContent = r.error;
      err.hidden = false;
      el.focus();
    } },
  h('fieldset', {}, h('legend', {}, form.title), fields), note, submit);
}

async function loadSettings() {
  try {
    const rows = await Promise.all(SETTING_FORMS.map((f) => api(`/api/admin/settings/${f.key}`)));
    $('settings-state').replaceChildren();
    $('settings-body').replaceChildren(...SETTING_FORMS.map((f, n) => settingForm(f, rows[n])));
  } catch (err) {
    $('settings-body').replaceChildren();
    $('settings-state').replaceChildren(stateCard(adminState(err)));
  }
}

// ---- read-only
const LEGAL_LABEL = { privacy_notice: 'Kebijakan Privasi', terms_of_use: 'Ketentuan Penggunaan', cookie_policy: 'Kebijakan Cookie' };

function readonlyBlock(key, value) {
  if (key === 'legal_versions') {
    return h('div', {}, h('h3', {}, 'Versi dokumen hukum'),
      h('dl', { class: 'kv' }, ...Object.entries(LEGAL_LABEL).flatMap(([k, label]) => [h('dt', {}, label), h('dd', {}, String(value?.[k] ?? '–'))])));
  }
  return h('div', {}, h('h3', {}, 'Lapisan peta'),
    h('dl', { class: 'kv' }, ...Object.values(value ?? {}).flatMap((l) => [h('dt', {}, l.name), h('dd', {}, l.url)])));
}

async function loadReadonly() {
  try {
    const rows = await Promise.all(READONLY_SETTINGS.map((k) => api(`/api/admin/settings/${k}`)));
    $('readonly-body').replaceChildren(...rows.map((r) => readonlyBlock(r.key, r.value)));
  } catch (err) {
    $('readonly-body').replaceChildren(stateCard(adminState(err)));
  }
}

async function main() {
  setBreadcrumb([{ label: 'Admin', href: '/admin/users' }, { label: 'Konten & Pengaturan' }]);
  await ready;
  await Promise.all([loadSchemes(), loadSettings(), loadReadonly()]);
}

if (typeof document !== 'undefined') main();
