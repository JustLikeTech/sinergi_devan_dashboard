// Unggah Foto Drone: JPEG batch (Amatir: upload on start; Profesional: upload at once with settings and check table) and GeoTIFF.
import { ready, setBreadcrumb } from '../shell.js';
import { api, apiPage } from '../lib/api.js';
import { uploadFile } from '../lib/upload.js';
import { h, stateCard, showAlert, confirmLeave, apiErrorText } from '../lib/ui.js';
import { stateForError } from '../lib/view-state.js';
import { formatBytes } from '../lib/format.js';
import { failNote, classifyFiles, canStart, stageIndex, estimateText, estimateSeconds, settingsPayload } from '../lib/upload-flow.js';
import { checkBounds, thresholdInputs } from '../lib/thresholds.js';
import { renderCheckRow } from '../components/check-table.js';
import { renderStages } from '../components/stages.js';

const $ = (id) => document.getElementById(id);
const isPro = () => document.documentElement.dataset.mode === 'professional';
const START_LABEL = { 'start-amatir': 'Mulai Analisis', 'start-pro': 'Mulai Pemrosesan' };
const STATE_TEXT = { waiting: () => 'Menunggu', uploading: (r) => `Mengunggah ${Math.round(r.pct * 100)}%`, done: () => 'Terunggah', failed: (r) => `Gagal: ${r.detail}` };

const S = {
  health: null, models: [], defaults: {}, rows: [], kind: null, batch: null, batchP: null, started: false, busy: false,
  note: '', pumping: null, patchTimer: null, patchSeq: 0, estimate: null, estSeq: 0, nextId: 1,
};

const fieldValue = () => ($('field_id').value ? Number($('field_id').value) : null);
const curModel = () => S.models.find((m) => String(m.id) === $('model_version_id').value);
const schemeActive = () => curModel()?.scheme_id === S.health.scheme_id;
const sameFile = (a, b) => a.name === b.name && a.size === b.size && a.lastModified === b.lastModified;

// ---- settings (Profesional) ----

function settingsValues() {
  return {
    model_version_id: $('model_version_id').value, tile_size_px: $('tile_size_px').value,
    skip_without_gps: $('skip_without_gps').checked, save_geotiff: $('save_geotiff').checked,
    thresholds: Object.fromEntries(S.health.classes.slice(0, -1).map((c) => [c.code, $(`th_${c.code}`).value])),
  };
}
const payload = () => settingsPayload(settingsValues(), schemeActive(), S.defaults);

function showSettingsError(msg) {
  const el = $('settings-error');
  if (msg) showAlert(el, 'd', msg);
  else el.hidden = true;
}

// Client check first (same messages as the server); true when there is a problem, which is shown and nothing is sent.
function settingsInvalid() {
  const entries = S.health.classes.slice(0, -1).map((c) => ({ code: c.code, lo: parseFloat($(`th_${c.code}`).value) }));
  const problem = schemeActive() ? checkBounds(entries) : null;
  showSettingsError(problem);
  return problem != null;
}

async function patchNow() {
  clearTimeout(S.patchTimer);
  S.patchTimer = null;
  if (!S.batch || S.started) return true;
  if (settingsInvalid()) return false;
  const seq = ++S.patchSeq;
  try {
    await api(`/api/batches/${S.batch.id}`, { method: 'PATCH', json: { settings: payload() } });
    return true;
  } catch (err) {
    if (seq === S.patchSeq) showSettingsError(apiErrorText(err));
    return false;
  }
}

function onModel() {
  const m = curModel();
  if (!m) return;
  $('model-notes').textContent = m.notes || '';
  const tile = $('tile_size_px');
  const prev = tile.value;
  const sizes = (m.supported_tile_sizes?.length ? m.supported_tile_sizes : [256]).map(String);
  tile.replaceChildren(...sizes.map((s) => h('option', { value: s }, `${s} px`)));
  tile.value = sizes.includes(prev) ? prev : sizes.includes('256') ? '256' : sizes[0];
  const own = !schemeActive();
  $('thresholds').hidden = own;
  $('th-h').hidden = own;
  $('th-reset').hidden = own;
  $('th-note').hidden = !own;
}

function buildSettings() {
  $('model_version_id').replaceChildren(...S.models.map((m) => h('option', { value: String(m.id), selected: m.is_default },
    m.is_default ? `${m.name} (bawaan)` : m.name)));
  $('thresholds').replaceChildren(...thresholdInputs(S.health.classes).map((sp) => h('div', { class: 'fld' },
    h('label', { class: 'f', for: sp.name }, `${sp.label} mulai dari`),
    h('div', { class: 'inp' }, h('input', {
      id: sp.name, name: sp.name, type: 'number', inputmode: 'decimal', step: sp.step, min: sp.min, max: sp.max, value: sp.value,
    })))));
  onModel();
}

function onSettingsChange(e) {
  if (e.target?.id === 'model_version_id') onModel();
  if (S.batch && !S.started) {
    clearTimeout(S.patchTimer);
    S.patchTimer = setTimeout(patchNow, 500);
  } else if (e.type === 'change' && !settingsInvalid()) {
    kick(); // rows waited for valid settings
  }
}

// ---- rows ----

function say(note) {
  S.note = note;
  refresh();
}

function updateRow(row) {
  row.prog.value = row.state === 'done' ? 1 : row.pct;
  row.status.textContent = STATE_TEXT[row.state](row);
  row.retry.hidden = row.state !== 'failed';
  row.li.dataset.state = row.state;
}

function addRow(file) {
  const row = { id: S.nextId++, file, state: 'waiting', pct: 0, detail: '' };
  row.prog = h('progress', { max: '1', value: '0', 'aria-label': `Unggah ${file.name}` });
  row.status = h('p', { class: 'up-status', tabindex: '-1' });
  row.retry = h('button', { type: 'button', class: 'btn sec', 'aria-label': `Coba Lagi ${file.name}`, onclick: () => retryRow(row) }, 'Coba Lagi');
  row.remove = h('button', { type: 'button', class: 'btn sec', 'aria-label': `Hapus ${file.name}`, onclick: () => removeRow(row) }, 'Hapus');
  row.li = h('li', { class: 'up-card' },
    h('div', { class: 'up-head' }, h('strong', {}, file.name), h('span', { class: 'help' }, formatBytes(file.size))),
    row.prog, row.status, h('div', { class: 'row-actions' }, row.retry, row.remove));
  updateRow(row);
  S.rows.push(row);
  $('uploads').append(row.li);
}

function refresh() {
  const n = S.rows.length;
  const done = S.rows.filter((r) => r.state === 'done').length;
  $('uploads-empty').hidden = n > 0;
  // The one polite live region: summary plus the latest failure or coarse progress note (not one region per row).
  const summary = n ? `${done} dari ${n} ${S.kind === 'tiff' ? 'file' : 'foto'} terunggah.` : '';
  $('up-summary').textContent = S.note ? `${summary} ${S.note}` : summary;
  $('estimate').hidden = n === 0;
  $('estimate-t').textContent = estimateText(S.estimate ?? estimateSeconds(n));
  [...$('steps').children].forEach((li, i) => (i === (n ? 1 : 0) ? li.setAttribute('aria-current', 'step') : li.removeAttribute('aria-current')));
  const proReady = S.kind === 'tiff' ? n === 1 && S.rows[0].state !== 'uploading' : canStart(S.rows);
  $('start-amatir').setAttribute('aria-disabled', String(S.busy));
  $('start-pro').setAttribute('aria-disabled', String(S.busy || !proReady));
  $('check-sec').hidden = !S.batch || S.kind !== 'jpeg';
  $('field_id').disabled = !!S.batch;
  $('field_id-help').textContent = S.batch ? 'Lahan dikunci setelah unggahan dimulai. Hapus semua foto untuk memilih lahan lain.' : '';
}

function showFileErrors(errors) {
  const el = $('file-errors');
  if (!errors.length) { el.hidden = true; return; }
  el.replaceChildren(h('div', {}, h('p', {}, h('strong', {}, 'Sebagian file tidak bisa dipakai')),
    h('ul', {}, errors.map((e) => h('li', {}, `${e.name}: ${e.message}`)))));
  el.setAttribute('role', 'alert');
  el.hidden = false;
}

function addFiles(picked) {
  if (S.started) return;
  $('files-error').hidden = true;
  $('file-errors').hidden = true; // a new selection starts clean
  if (S.busy) {
    showFileErrors([{ name: 'Unggahan', message: 'Tunggu proses mulai selesai sebelum menambah foto.' }]);
    return;
  }
  if (S.kind === 'tiff') {
    showFileErrors([{ name: picked[0]?.name ?? 'File', message: 'Pilih satu GeoTIFF setiap kali unggah. Hapus GeoTIFF yang lama untuk memilih yang lain.' }]);
    $('file-errors').focus();
    return;
  }
  const existing = S.rows.map((r) => r.file);
  const dupes = picked.filter((f) => existing.some((e) => sameFile(e, f)));
  const res = classifyFiles([...existing, ...picked.filter((f) => !dupes.includes(f))]);
  res.errors.push(...dupes.map((f) => ({ name: f.name, message: 'Foto ini sudah dipilih.' })));
  const fresh = res.files.filter((f) => !existing.includes(f));
  showFileErrors(res.errors);
  if (!fresh.length) {
    if (res.errors.length) $('file-errors').focus();
    return;
  }
  S.kind = res.kind;
  S.estimate = null;
  S.estSeq += 1;
  fresh.forEach(addRow);
  refresh();
  $('uploads-h').focus();
  if (isPro()) kick();
}

async function removeRow(row) {
  const rows = S.rows;
  if (row.imageId != null && S.batch) {
    row.remove.setAttribute('aria-disabled', 'true');
    try {
      await api(`/api/batches/${S.batch.id}/files/${row.imageId}`, { method: 'DELETE' });
    } catch (err) {
      row.remove.removeAttribute('aria-disabled');
      row.detail = apiErrorText(err);
      row.status.textContent = `Gagal menghapus: ${row.detail}`;
      row.status.focus();
      return;
    }
  }
  row.removed = true;
  row.up?.abort();
  const i = rows.indexOf(row);
  if (i < 0) return;
  rows.splice(i, 1);
  S.note = failNote(rows); // a removed failed row takes its note along; another failed row keeps its own
  row.li.remove();
  row.tr?.remove();
  S.estimate = null;
  S.estSeq += 1;
  if (!rows.length) { S.kind = null; S.batch = null; S.batchP = null; }
  refresh();
  (rows[Math.min(i, rows.length - 1)]?.remove ?? $('files')).focus();
}

function retryRow(row) {
  row.state = 'waiting';
  S.note = failNote(S.rows);
  updateRow(row);
  row.status.focus();
  refresh();
  if (S.kind === 'tiff') (isPro() ? $('start-pro') : $('start-amatir')).click();
  else kick();
}

// ---- batch and uploads ----

function ensureBatch() {
  S.batchP ||= api('/api/batches', { method: 'POST', json: { field_id: fieldValue(), settings: isPro() ? payload() : null } })
    .then((b) => {
      S.batch = b;
      $('batch-code').textContent = b.code;
      renderStages($('stages'), stageIndex('unggah'));
      return b;
    })
    .catch((err) => { S.batchP = null; throw err; });
  return S.batchP;
}

// Announced at 25% steps only; the bar itself updates on every event.
function progress(row, f) {
  row.pct = f;
  updateRow(row);
  const q = Math.floor(f * 4);
  if (q !== row.quarter) {
    row.quarter = q;
    if (q > 0 && q < 4) say(`Mengunggah ${row.file.name}: ${q * 25}%`);
  }
}

async function uploadRow(row) {
  row.state = 'uploading';
  row.pct = 0;
  updateRow(row);
  refresh();
  try {
    const batch = await ensureBatch();
    const form = new FormData();
    form.append('file', row.file); // the original File, never re-encoded
    row.up = uploadFile(`/api/batches/${batch.id}/files`, form, { onProgress: (f) => progress(row, f) });
    const out = await row.up.promise;
    if (row.removed) { api(`/api/batches/${batch.id}/files/${out.id}`, { method: 'DELETE' }).catch(() => {}); return false; }
    row.state = 'done';
    S.note = failNote(S.rows);
    row.imageId = out.id;
    row.tr = renderCheckRow(out);
    $('check-table').tBodies[0].append(row.tr);
  } catch (err) {
    if (row.removed) return false;
    row.state = 'failed';
    row.detail = apiErrorText(err);
    S.note = `Gagal mengunggah ${row.file.name}: ${row.detail}`;
    if (err.status === 401) { updateRow(row); return true; } // the shell is already redirecting: stop the loop
  }
  updateRow(row);
  return false;
}

async function run() {
  for (;;) {
    const row = S.rows.find((r) => r.state === 'waiting');
    if (!row) return;
    if (await uploadRow(row)) return;
    refresh();
  }
}

// One at a time, so one failed file never stalls the rest.
function pump() {
  S.pumping ||= run().finally(() => {
    S.pumping = null;
    refresh();
    loadEstimate();
  });
  return S.pumping;
}

// Profesional uploads at once, so settings must be valid before a batch is created.
function kick() {
  if (S.kind !== 'jpeg' || S.started || !S.rows.some((r) => r.state === 'waiting')) return;
  if (!S.batch && isPro() && settingsInvalid()) return;
  pump();
}

async function loadEstimate() {
  if (!S.batch || !canStart(S.rows)) return;
  const seq = ++S.estSeq;
  try {
    const b = await api(`/api/batches/${S.batch.id}`);
    if (seq === S.estSeq) { S.estimate = b.summary.estimated_seconds; refresh(); }
  } catch { /* the local estimate stays */ }
}

// ---- start ----

function showMsg(text) {
  showAlert($('start-msg'), 'd', text);
  $('start-msg').focus();
}

async function startJpeg(label) {
  if (isPro() && (S.batch ? !(await patchNow()) : settingsInvalid())) return;
  for (const r of S.rows) {
    if (r.state === 'failed') { r.state = 'waiting'; updateRow(r); }
  }
  if (S.rows.some((r) => r.state === 'waiting')) await pump();
  const failed = S.rows.find((r) => r.state === 'failed');
  if (failed) {
    showMsg(`Ada foto yang gagal terunggah. Tekan Coba Lagi atau hapus foto itu, lalu tekan ${label} lagi.`);
    return;
  }
  if (!canStart(S.rows)) return;
  try {
    await api(`/api/batches/${S.batch.id}/start`, { method: 'POST' });
  } catch (err) {
    if (err.code !== 'batch_started') { showMsg(apiErrorText(err)); return; }
  }
  S.started = true;
  location.assign(`/app/unggah/batch/${S.batch.id}`);
}

async function startTiff() {
  const row = S.rows[0];
  const kind = isPro() ? document.querySelector('input[name=ortho_kind]:checked').value : 'rgb';
  const real = kind === 'ndvi_real';
  const body = { field_id: fieldValue(), ndvi_source: real ? 'real_multispectral' : 'synthetic_pix2pix' };
  if (isPro() && !real) {
    if (settingsInvalid()) return;
    const p = payload();
    Object.assign(body, { model_version_id: p.model_version_id, tile_size_px: p.tile_size_px, user_thresholds: p.user_thresholds });
  }
  if (row.orthoId == null || row.orthoKind !== kind) {
    row.state = 'uploading';
    row.pct = 0;
    updateRow(row);
    const form = new FormData();
    form.append('file', row.file);
    form.append('kind', kind);
    if (body.field_id != null) form.append('field_id', String(body.field_id));
    try {
      row.up = uploadFile('/api/orthomosaic/upload', form, { onProgress: (f) => progress(row, f) });
      const out = await row.up.promise;
      Object.assign(row, { orthoId: out.id, orthoKind: kind, state: 'done' });
      S.note = failNote(S.rows);
    } catch (err) {
      if (row.removed) return;
      Object.assign(row, { state: 'failed', detail: apiErrorText(err) });
      updateRow(row);
      say(`Gagal mengunggah ${row.file.name}: ${row.detail}`);
      row.status.focus(); // e.g. an invalid_crs detail on the card
      return;
    }
    updateRow(row);
  }
  try {
    const a = await api('/api/analyses', { method: 'POST', json: { orthomosaic_id: row.orthoId, ...body } });
    S.started = true;
    location.assign(`/app/analisis/${a.id}`);
  } catch (err) {
    showMsg(apiErrorText(err));
  }
}

async function onStart(e) {
  const btn = e.currentTarget;
  if (btn.getAttribute('aria-disabled') === 'true' || S.busy) return;
  const label = START_LABEL[btn.id];
  $('start-msg').hidden = true;
  if (!S.rows.length) {
    const err = $('files-error');
    err.textContent = 'Pilih minimal satu foto JPEG atau satu GeoTIFF.';
    err.hidden = false;
    $('files').setAttribute('aria-invalid', 'true');
    $('files').focus();
    return;
  }
  $('files').removeAttribute('aria-invalid');
  S.busy = true;
  btn.textContent = 'Memproses…';
  btn.setAttribute('aria-busy', 'true');
  refresh();
  try {
    await (S.kind === 'tiff' ? startTiff() : startJpeg(label));
  } finally {
    S.busy = false;
    btn.textContent = label;
    btn.removeAttribute('aria-busy');
    refresh();
  }
}

// ---- load ----

async function loadFields() {
  const all = [];
  let total = Infinity;
  // shortcut: loads every field page; fine below ~1000 fields
  for (let page = 1; all.length < total; page += 1) {
    const r = await apiPage(`/api/fields?limit=100&page=${page}`);
    all.push(...r.items);
    total = r.total;
    if (!r.items.length) break;
  }
  return all;
}

async function load() {
  await ready;
  const [fields, health, models] = await Promise.all([loadFields(), api('/api/health-classes'), api('/api/model-versions?selectable=true')]);
  S.health = { ...health, classes: [...health.classes].sort((a, b) => a.sort_order - b.sort_order) };
  S.models = models;
  S.defaults = Object.fromEntries(S.health.classes.map((c) => [c.code, c.ndvi_min]));
  $('field_id').append(...fields.map((f) => h('option', { value: String(f.id) }, f.name)));
  const want = new URLSearchParams(location.search).get('lahan');
  if (want && fields.some((f) => String(f.id) === want)) $('field_id').value = want;
  buildSettings();
  $('up-body').hidden = false;
  refresh();
}

function main() {
  setBreadcrumb([{ label: 'Unggah Foto Drone' }]);
  confirmLeave(() => !S.started && S.rows.length > 0);
  const drop = $('drop');
  drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('drag'); });
  drop.addEventListener('dragleave', () => drop.classList.remove('drag'));
  drop.addEventListener('drop', (e) => {
    e.preventDefault();
    drop.classList.remove('drag');
    addFiles([...e.dataTransfer.files]);
  });
  $('files').addEventListener('change', (e) => {
    const input = e.currentTarget;
    const picked = [...input.files];
    input.value = ''; // the same file can be picked again
    addFiles(picked);
  });
  $('start-amatir').addEventListener('click', onStart);
  $('start-pro').addEventListener('click', onStart);
  $('settings').addEventListener('change', onSettingsChange);
  $('settings').addEventListener('input', (e) => { if (e.target.type === 'number') onSettingsChange(e); });
  $('th-reset').addEventListener('click', () => {
    for (const sp of thresholdInputs(S.health.classes)) $(sp.name).value = sp.value;
    onSettingsChange(new Event('change'));
  });
  document.addEventListener('sawahku:mode', () => {
    refresh();
    if (isPro()) kick();
  });
  load().catch((err) => {
    $('up-state').replaceChildren(stateCard({ ...stateForError(err), action: { label: 'Muat ulang', onClick: () => location.reload() } }));
  });
}

if (typeof document !== 'undefined') main();
