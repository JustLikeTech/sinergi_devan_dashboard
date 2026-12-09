// Map tools for Lahan & Petak: Tambah Lahan (draw, GPS walk, typed), Petak Baru, ubah titik, belah, ukur, hapus.
import { api } from '../lib/api.js';
import {
  h, toast, openDialog, setBusy, isBusy, showAlert, showFieldErrors, clearFieldErrors, confirmLeave, apiErrorText,
} from '../lib/ui.js';
import { startDraw, startEdit } from '../components/map-draw.js';
import {
  ringProblem, approxAreaHa, parseCoordText, acceptGpsPoint, toLngLat, formatDistance,
} from '../lib/geo.js';
import { fieldPayload, fromApiDate } from '../lib/fields-flow.js';
import { PHASE_LABEL } from '../lib/labels.js';
import { canEdit } from '../lib/view-state.js';
import { formatDecimal } from '../lib/format.js';

const $ = (id) => document.getElementById(id);
const NO_MAP = 'Peta belum siap. Tunggu sebentar lalu coba lagi.';
const PICK = 'Pilih lahan dulu: ketuk lahan di peta atau di daftar.';
const DENIED = 'Izin lokasi ditolak. Aktifkan lokasi di pengaturan browser, atau gambar batas di peta.';
const NO_FIX = 'Lokasi belum didapat. Pastikan GPS aktif dan Anda di tempat terbuka.';
const SELECTED_TOOLS = ['add-petak', 'tool-draw', 'tool-edit', 'tool-split', 'tool-delete'];

const selectedId = () => {
  const m = /^\/app\/lahan\/(\d+)$/.exec(location.pathname);
  return m ? Number(m[1]) : null;
};
const ha = (x) => `± ${formatDecimal(x, 2)} ha`;
const polyHint = (n, area) => `Ketuk peta untuk menaruh titik batas. Titik: ${n} · ${ha(area)}`;

// ---- the one active tool and the shared hint bar ----

let session = null; // {stop(), dirty()}

function endSession() {
  const s = session;
  session = null;
  s?.stop();
  $('draw-bar').hidden = true;
}

const setHint = (text) => { $('draw-hint').textContent = text; };

function showBar(text, buttons) {
  $('draw-bar').hidden = false;
  setHint(text);
  $('draw-actions').replaceChildren(...buttons.map((b) => h('button', {
    type: 'button', class: b.primary ? 'btn' : 'btn sec', onclick: (e) => b.onClick(e.currentTarget),
  }, b.label)));
}

const closeButton = { label: 'Tutup', onClick: () => endSession() };

// Reload the lists after a save; a failed reload is reported, the save itself already succeeded.
async function reloadThen(c, id) {
  try {
    await c.reload();
    if (id != null) {
      c.select(id);
      const el = [...document.querySelectorAll(`[data-field-id="${id}"]`)].find((e) => e.offsetParent !== null);
      el?.querySelector('a')?.focus();
    }
  } catch {
    toast('Data tersimpan, tetapi daftar belum bisa dimuat ulang. Muat ulang halaman.', 'd');
  }
}

// Generic tap-to-draw tool; onDone(draw, button) runs from the primary button.
function drawTool(c, { kind, hint, done, onDone, cancel = true, guard = true, onEnd, onStart }) {
  endSession();
  if (!c.map) { showBar(NO_MAP, [closeButton]); return; }
  let d = null;
  showBar('', [
    { label: 'Urungkan titik', onClick: () => d.undo() },
    { label: done, primary: true, onClick: (btn) => onDone(d, btn) },
    ...(cancel ? [{ label: 'Batal', onClick: () => endSession() }] : []),
  ]);
  d = startDraw(c.map, { kind, onChange: (p, m) => setHint(hint(p.length, m)) });
  session = { stop: () => { d.cancel(); onEnd?.(); }, dirty: () => guard && d.points().length > 0 };
  onStart?.();
}

function needField(c) {
  endSession();
  const f = c.fields.get(selectedId());
  if (!f) showBar(PICK, [closeButton]);
  return f;
}

function confirmDialog({ title, body, yes, onYes }) {
  openDialog({
    title, body: h('p', {}, body),
    actions: [
      { label: yes, kind: 'danger', onClick: (d) => { d.close(); onYes(); } },
      { label: 'Kembali', kind: 'sec', onClick: (d) => d.close() },
    ],
  });
}

// Starting a tool throws away the drawing in progress: ask first when there are unsaved points.
const guarded = (fn) => (...args) => {
  if (!session?.dirty()) { fn(...args); return; }
  confirmDialog({
    title: 'Buang gambar yang belum disimpan?', body: 'Titik yang sudah Anda taruh akan hilang.', yes: 'Ya, buang',
    onYes: () => { endSession(); fn(...args); },
  });
};

// ---- field dialog (also used by M5b.7 for "Ubah data") ----

export function openFieldDialog(c, { field = null, parentId = null, coords = null, name = '', onSaved } = {}) {
  const form = $('field-form-tpl').content.querySelector('form').cloneNode(true);
  const fill = (sel, options) => sel.append(...options.map(([v, label]) => h('option', { value: v }, label)));
  fill(form.elements.parent_field_id, [...c.fields.values()].filter((f) => f.id !== field?.id).map((f) => [String(f.id), f.name]));
  fill(form.elements.growth_phase, Object.entries(PHASE_LABEL));
  fill(form.elements.farmer_group_id, c.groups.map((g) => [String(g.id), g.name]));
  const set = (n, v) => { form.elements[n].value = v ?? ''; };
  set('name', field?.name ?? name);
  set('parent_field_id', field?.parent_field_id ?? parentId);
  set('variety', field?.variety);
  set('planted', fromApiDate(field?.planted));
  set('growth_phase', field?.growth_phase);
  set('village', field?.village);
  set('manual_area_ha', field?.manual_area_ha);
  set('farmer_group_id', field?.farmer_group_id);
  form.addEventListener('submit', (e) => e.preventDefault());

  async function save(d) {
    d.setError(null);
    clearFieldErrors(form);
    const values = Object.fromEntries(new FormData(form));
    values.name = values.name.trim();
    if (!values.name) { showFieldErrors(form, [{ field: 'name', detail: 'Nama lahan wajib diisi.' }]); return; }
    d.setBusy(true);
    let saved;
    try {
      saved = await api(field ? `/api/fields/${field.id}` : '/api/fields', {
        method: field ? 'PUT' : 'POST', json: fieldPayload(values, coords),
      });
    } catch (err) {
      d.setBusy(false);
      if (!(err.errors?.length && showFieldErrors(form, err.errors))) d.setError(err);
      return;
    }
    d.setBusy(false); // close() does nothing while busy
    d.close();
    toast(field ? 'Data lahan disimpan.' : 'Lahan disimpan.');
    onSaved?.(saved);
    await reloadThen(c, field ? null : saved.id);
  }

  return openDialog({
    title: 'Data lahan', body: form,
    actions: [{ label: 'Simpan', onClick: save }, { label: 'Batal', kind: 'sec', onClick: (d) => d.close() }],
  });
}

// ---- Tambah Lahan ----

const add = { name: '', draw: null, watch: null, coords: null };

const addFail = (msg) => showAlert($('tambah-alert'), 'd', msg);

function setAddStep(n) {
  $('tambah-alert').hidden = true;
  for (const s of $('tambah').querySelectorAll('[data-step]')) s.hidden = Number(s.dataset.step) !== n;
  [...$('tambah').querySelectorAll('.steps li')].forEach((li, i) => {
    if (i + 1 === n) li.setAttribute('aria-current', 'step');
    else li.removeAttribute('aria-current');
  });
  // keyboard and screen-reader users land on the step's first control instead of <body>
  $({ 1: 'add-name', 2: 'add-by-draw', 3: 'add-save' }[n]).focus();
}

function stopWatch() {
  if (add.watch != null) navigator.geolocation.clearWatch(add.watch);
  add.watch = null;
}

function resetMethod() {
  stopWatch();
  add.draw?.cancel();
  add.draw = null;
  add.coords = null;
  $('add-text').hidden = true;
  $('draw-bar').hidden = true;
}

function closeAdd() {
  resetMethod();
  $('tambah').hidden = true;
}

function startAdd() {
  endSession();
  add.name = '';
  $('add-name').value = '';
  $('tambah').hidden = false;
  setAddStep(1);
  session = { stop: closeAdd, dirty: () => add.coords != null || (add.draw?.points().length ?? 0) > 0 };
  $('tambah').scrollIntoView({ block: 'nearest' });
}

// Every path (draw, walk, typed) ends here: validate in the browser before step 3.
function acceptRing(pts) {
  const problem = ringProblem(pts);
  if (problem) { addFail(problem); return false; }
  add.coords = pts;
  $('draw-bar').hidden = true;
  $('add-area').textContent = `Luas perkiraan: ${ha(approxAreaHa(pts))}`;
  setAddStep(3);
  return true;
}

function finishAdd() {
  const pts = add.draw.points();
  if (!acceptRing(pts)) return;
  stopWatch();
  add.draw.finish();
}

function chooseDraw(c) {
  resetMethod();
  if (!c.map) { addFail(NO_MAP); return; }
  $('tambah-alert').hidden = true;
  showBar('', [
    { label: 'Urungkan titik', onClick: () => add.draw.undo() },
    { label: 'Selesai', primary: true, onClick: finishAdd },
    { label: 'Batal', onClick: () => endSession() },
  ]);
  add.draw = startDraw(c.map, { kind: 'polygon', onChange: (p, area) => setHint(polyHint(p.length, area)) });
}

function chooseGps(c) {
  resetMethod();
  if (!c.map) { addFail(NO_MAP); return; }
  $('tambah-alert').hidden = true;
  let accuracy = null;
  const render = (n) => setHint(`Akurasi ± ${accuracy == null ? '–' : Math.round(accuracy)} m · Titik: ${n}`);
  const walk = () => {
    if (add.watch != null) return;
    if (!navigator.geolocation) { addFail(NO_FIX); return; }
    add.watch = navigator.geolocation.watchPosition((pos) => {
      const { latitude: lat, longitude: lng } = pos.coords;
      accuracy = pos.coords.accuracy;
      const pts = add.draw.points();
      if (acceptGpsPoint(pts.at(-1) ?? null, { lat, lng, accuracy })) add.draw.add([lat, lng]);
      else render(pts.length);
    }, (err) => addFail(err.code === err.PERMISSION_DENIED ? DENIED : NO_FIX), { enableHighAccuracy: true });
  };
  showBar('', [
    { label: 'Mulai jalan', onClick: walk },
    { label: 'Selesai', primary: true, onClick: finishAdd },
    { label: 'Batal', onClick: () => endSession() },
  ]);
  add.draw = startDraw(c.map, { kind: 'polygon', tap: false, onChange: (p) => render(p.length) });
}

function chooseText() {
  resetMethod();
  $('add-text').hidden = false;
  $('add-coords').focus();
}

function useTyped(c) {
  const r = parseCoordText($('add-coords').value);
  if (r.error) { addFail(r.error); return; }
  if (!acceptRing(r.points)) return;
  if (!c.map) return;
  add.draw = startDraw(c.map, { kind: 'polygon', tap: false });
  r.points.forEach((p) => add.draw.add(p));
  add.draw.finish();
  c.map.fitBounds(r.points, { padding: [20, 20] });
}

// ---- Petak Baru and the other tools ----

function startPetak(c) {
  const parent = needField(c);
  if (!parent) return;
  drawTool(c, {
    kind: 'polygon', hint: polyHint, done: 'Selesai',
    onDone(d) {
      const pts = d.points();
      const problem = ringProblem(pts);
      if (problem) { setHint(problem); return; }
      openFieldDialog(c, { parentId: parent.id, coords: pts, onSaved: endSession });
    },
  });
}

async function saveShape(c, id, pts, btn) {
  const problem = ringProblem(pts);
  if (problem) { setHint(problem); return; }
  if (isBusy(btn)) return;
  setBusy(btn, true);
  try {
    await api(`/api/fields/${id}`, { method: 'PUT', json: { coords: pts } });
  } catch (err) {
    setBusy(btn, false);
    setHint(apiErrorText(err));
    return;
  }
  setBusy(btn, false);
  toast('Bentuk lahan disimpan.');
  endSession();
  await reloadThen(c, null);
}

function drawBoundary(c) {
  const f = needField(c);
  if (!f) return;
  drawTool(c, {
    kind: 'polygon', hint: polyHint, done: 'Simpan bentuk',
    onDone(d, btn) {
      const pts = d.points();
      const problem = ringProblem(pts);
      if (problem) { setHint(problem); return; }
      if (!f.coords || f.coords.length < 3) { saveShape(c, f.id, pts, btn); return; }
      confirmDialog({
        title: `Ganti batas ${f.name}?`, body: 'Batas lahan yang ada akan diganti dengan gambar baru.', yes: 'Ya, ganti',
        onYes: () => saveShape(c, f.id, pts, btn),
      });
    },
  });
}

function editPoints(c) {
  const f = needField(c);
  if (!f) return;
  if (!c.map) { showBar(NO_MAP, [closeButton]); return; }
  if (!f.coords || f.coords.length < 3) {
    showBar('Lahan ini belum punya batas. Pakai Gambar batas dulu.', [closeButton]);
    return;
  }
  let changed = false;
  let e = null;
  showBar('', [
    { label: 'Simpan bentuk', primary: true, onClick: (btn) => saveShape(c, f.id, e.points(), btn) },
    { label: 'Batal', onClick: () => endSession() },
  ]);
  e = startEdit(c.map, f.coords, {
    onChange(p, area) {
      changed = true;
      setHint(`Ketuk titik untuk memilih, lalu ketuk peta untuk memindahkannya. Titik: ${p.length} · ${ha(area)}`);
    },
  });
  setHint('Ketuk titik untuk memilih, lalu ketuk peta untuk memindahkannya.');
  session = { stop: () => e.cancel(), dirty: () => changed };
}

async function split(c, id, d, btn) {
  const pts = d.points();
  if (pts.length < 2) { setHint('Gambar garis potong dengan minimal 2 titik.'); return; }
  if (isBusy(btn)) return;
  setBusy(btn, true);
  let kids;
  try {
    kids = await api(`/api/fields/${id}/split`, {
      method: 'POST', json: { line: { type: 'LineString', coordinates: toLngLat(pts) } },
    });
  } catch (err) { // split_invalid, no_boundary and the rest: the server's detail
    setBusy(btn, false);
    setHint(apiErrorText(err));
    return;
  }
  setBusy(btn, false);
  toast(`Petak dibelah menjadi ${kids[0].name} dan ${kids[1].name}.`);
  endSession();
  await reloadThen(c, null);
}

function splitPlot(c) {
  const f = needField(c);
  if (!f) return;
  drawTool(c, {
    kind: 'line', done: 'Belah',
    hint: (n) => `Ketuk peta untuk menggambar garis potong melewati petak. Titik: ${n}`,
    onDone: (d, btn) => split(c, f.id, d, btn),
  });
}

function measure(c) {
  drawTool(c, {
    kind: 'line', done: 'Selesai', cancel: false, guard: false,
    hint: (n, m) => `Jarak: ${formatDistance(m)}${n < 2 ? ' · Ketuk peta untuk menaruh titik.' : ''}`,
    onDone: () => endSession(),
  });
}

function remove(c) {
  const f = needField(c);
  if (!f) return;
  openDialog({
    title: `Hapus ${f.name}?`,
    body: h('p', {}, 'Petak di dalamnya ikut terhapus. Foto dan hasil analisis tetap tersimpan.'),
    actions: [
      {
        label: 'Ya, hapus', kind: 'danger',
        async onClick(d) {
          d.setError(null);
          d.setBusy(true);
          try {
            await api(`/api/fields/${f.id}`, { method: 'DELETE' });
          } catch (err) {
            d.setBusy(false);
            d.setError(err);
            return;
          }
          d.setBusy(false);
          d.close();
          toast('Lahan dihapus.');
          history.pushState({}, '', '/app/lahan');
          sync(c);
          await reloadThen(c, null);
        },
      },
      { label: 'Batal', kind: 'sec', onClick: (d) => d.close() },
    ],
  });
}

// Tools that edit the selected field are hidden when it is someone else's (an admin reading a farmer's field).
function sync(c) {
  const f = c.fields.get(selectedId());
  const hide = Boolean(f) && !canEdit(f, c.me);
  for (const id of SELECTED_TOOLS) {
    $(id).hidden = hide;
    $(id).setAttribute('aria-disabled', String(!f)); // clicks still answer with the hint
  }
  $('tools-hint').hidden = Boolean(f);
}

export function init(c) {
  c.startAdd = guarded(startAdd);
  c.startPetak = guarded(() => startPetak(c));
  c.onSelect = () => sync(c);
  c.zoneTool = { draw: (opts) => guarded(() => drawTool(c, opts))(), end: endSession, hint: setHint }; // for the detail panel's zone drawing
  $('tool-draw').addEventListener('click', guarded(() => drawBoundary(c)));
  $('tool-edit').addEventListener('click', guarded(() => editPoints(c)));
  $('tool-split').addEventListener('click', guarded(() => splitPlot(c)));
  $('tool-measure').addEventListener('click', guarded(() => measure(c)));
  $('tool-delete').addEventListener('click', guarded(() => remove(c)));
  $('add-next').addEventListener('click', () => {
    const name = $('add-name').value.trim();
    if (!name) { addFail('Nama lahan wajib diisi.'); $('add-name').focus(); return; }
    add.name = name;
    setAddStep(2);
  });
  $('add-name').addEventListener('keydown', (e) => {
    if (e.key === 'Enter') { e.preventDefault(); $('add-next').click(); }
  });
  $('add-by-draw').addEventListener('click', () => chooseDraw(c));
  $('add-by-gps').addEventListener('click', () => chooseGps(c));
  $('add-by-text').addEventListener('click', chooseText);
  $('add-coords-ok').addEventListener('click', () => useTyped(c));
  $('add-save').addEventListener('click', () => openFieldDialog(c, { name: add.name, coords: add.coords, onSaved: endSession }));
  $('add-redo').addEventListener('click', () => { resetMethod(); setAddStep(2); });
  for (const b of document.querySelectorAll('[data-cancel-add]')) b.addEventListener('click', () => endSession());
  confirmLeave(() => session?.dirty() ?? false);
  if (location.hash === '#tambah') startAdd();
  sync(c);
}
