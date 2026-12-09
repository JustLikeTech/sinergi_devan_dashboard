// Hasil Analisis: stage tracker while running, then overlay map, threshold bar, readout and fallbacks.
import { ready, setBreadcrumb } from '../shell.js';
import { api, apiPage } from '../lib/api.js';
import { h, toast, stateCard, showAlert, apiErrorText } from '../lib/ui.js';
import { stateForError, canEdit } from '../lib/view-state.js';
import { formatPct, formatHa, formatDecimal, formatDateWib } from '../lib/format.js';
import { AREA_SOURCE_LABEL, METADATA_LABEL, damagedCodes } from '../lib/labels.js';
import { readout, stageFor } from '../lib/analysis-flow.js';
import { createPoller } from '../lib/poller.js';
import { createMap, overlay, hotspotRect, fieldPolygon, cssVar } from '../components/map.js';
import { renderStages } from '../components/stages.js';
import { renderThresholdBar } from '../components/threshold-bar.js';

const $ = (el) => document.getElementById(el);
const id = Number(location.pathname.split('/').pop());
const FINAL = ['completed', 'completed_pct_only', 'failed'];
const OK = ['completed', 'completed_pct_only'];
const S = { me: null, a: null, health: null, status: null, map: null, layers: [], hot: [], seq: 0, image: null, fitted: false, errors: 0, fields: null, imageId: null };

const isPro = () => document.documentElement.dataset.mode === 'professional';
const mine = () => S.a && S.me && canEdit(S.a, S.me);
const pct = (x) => formatPct(x, 1, '–');
const withHa = (p, ha) => (ha == null ? pct(p) : `${pct(p)} (${formatHa(ha)})`);
const swatch = (color) => {
  const el = h('span', { class: 'swatch', 'aria-hidden': 'true' });
  if (color) el.style.backgroundColor = color;
  return el;
};

// ---- readout, table, stats, meta ----

function renderReadout(a) {
  const r = readout(a);
  $('readout').replaceChildren(
    h('p', {}, `Padi sehat: ${withHa(r.sehatPct, r.sehatHa)}`),
    h('p', {}, `Padi rusak: ${withHa(r.damagedPct, r.damagedHa)}`),
    h('p', {}, `Luas yang dinilai: ${formatHa(r.totalHa)}`),
    h('p', { class: 'help' }, AREA_SOURCE_LABEL[r.areaSource] ?? ''));
  $('class-table').tBodies[0].replaceChildren(...(a.class_breakdown ?? []).map((c) => h('tr', {},
    h('td', {}, swatch(c.color), ' ', c.label), h('td', {}, pct(c.pct)), h('td', {}, formatHa(c.ha)), h('td', {}, String(c.pixels ?? '–')))));
  const s = a.stats ?? {};
  const n3 = (x) => (Number.isFinite(x) ? formatDecimal(x, 3) : '–');
  $('stats').replaceChildren(
    h('p', {}, `NDVI rata-rata ${n3(s.mean)}, terendah ${n3(s.min)}, tertinggi ${n3(s.max)}, simpangan baku ${n3(s.std)}.`),
    h('p', {}, `Piksel valid: ${s.valid_pixels ?? '–'}; piksel tanpa data: ${s.nodata_pixels ?? '–'}.`));
}

function metaLines(a, img) {
  const lines = [];
  if (a.model) lines.push(`Model: ${a.model.name}`);
  if (a.scheme) lines.push(`Skema kelas: ${a.scheme.name}${a.scheme.source_citation ? ` (${a.scheme.source_citation})` : ''}`);
  if (a.duration_ms != null) lines.push(`Lama proses: ${formatDecimal(a.duration_ms / 1000, 1)} detik`);
  if (img) {
    lines.push(`Kamera: ${img.camera_model ?? '–'}`, `Tanggal ambil: ${formatDateWib(img.capture_date) || '–'}`,
      `Koordinat: ${img.latitude == null ? '–' : `${formatDecimal(img.latitude, 6)}, ${formatDecimal(img.longitude, 6)}`}`,
      `Ketinggian terbang: ${img.flight_altitude == null ? '–' : `${formatDecimal(img.flight_altitude, 1)} m`}`,
      `Sudut gimbal: ${img.gimbal_pitch == null ? '–' : `${formatDecimal(img.gimbal_pitch, 1)}°`}`,
      `Metadata: ${METADATA_LABEL[img.metadata_status] ?? '–'}`);
    if (img.missing?.length) lines.push(`Data yang hilang: ${img.missing.join(', ')}`);
  }
  return lines;
}

async function renderMeta(a) {
  const alerts = [];
  if (a.scheme?.differs_from_active) alerts.push(h('div', { class: 'alert i' }, h('p', {}, `Hasil ini memakai skema ${a.scheme.name}, bukan skema aktif.`)));
  if (a.disclaimer) alerts.push(h('div', { class: 'alert i' }, h('p', {}, a.disclaimer)));
  const draw = (img) => $('meta-body').replaceChildren(...metaLines(a, img).map((t) => h('p', {}, t)), ...alerts);
  draw(null);
  if (a.image_id == null) return;
  if (S.imageId !== a.image_id || !S.image) S.image = await api(`/api/images/${a.image_id}`).catch(() => null);
  S.imageId = a.image_id;
  draw(S.image);
}

// ---- map and hotspots ----

const damagedColor = (a) => {
  const row = (a.class_breakdown ?? []).find((r) => damagedCodes(S.health ?? { classes: [] }).includes(r.class));
  return row?.color ?? S.health?.classes.find((c) => c.is_damaged)?.color_hex ?? cssVar('--c-danger');
};

function mapFailed(a) {
  $('map-wrap').hidden = true;
  const note = $('map-error');
  note.replaceChildren(h('p', {}, 'Peta tidak bisa dimuat. Angka hasil tetap tersedia di bawah.'),
    h('button', { type: 'button', class: 'btn sec', onclick: () => { note.hidden = true; renderMap(a); } }, 'Coba lagi'));
  note.hidden = false;
  renderHotspots(a, false);
}

function renderHotspots(a, hasMap) {
  for (const l of S.hot) l.remove();
  S.hot = [];
  const list = a.hotspots ?? [];
  $('hotspots').hidden = !list.length;
  const color = damagedColor(a);
  $('hot-list').replaceChildren(...list.map((hs, i) => {
    const text = `Titik rawan ${i + 1}: ${hs.area_ha == null ? 'luas tidak tersedia' : formatHa(hs.area_ha)} (${hs.pixel_count} piksel)`;
    const bounds = [[hs.south, hs.west], [hs.north, hs.east]];
    if (!hasMap) return h('li', {}, text);
    if (isPro()) S.hot.push(hotspotRect(bounds, { color, label: text }).addTo(S.map)); // rectangles Pro only (R67)
    return h('li', {}, text, ' ', h('button', { type: 'button', class: 'btn sec', 'aria-label': `Tampilkan titik rawan ${i + 1}`,
      onclick: () => { S.map.fitBounds(bounds); $('result-map').focus(); } }, 'Tampilkan'));
  }));
}

async function renderMap(a) {
  const token = S.seq + 1;
  try {
    await drawMap(a);
  } catch {
    if (token === S.seq) mapFailed(a); // a superseded run's failure is ignored
  }
}

async function drawMap(a) {
  const mine_ = ++S.seq; // a newer render (poll or PATCH) supersedes this one
  const ov = a.overlay;
  const hasMap = Boolean(ov?.bounds);
  $('map-wrap').hidden = !hasMap;
  $('overlay-img').hidden = !(ov && !hasMap);
  $('overlay-note').hidden = !(ov && !hasMap);
  if (ov && !hasMap) $('overlay-img').src = ov.url;
  if (!hasMap) {
    $('map-error').hidden = true;
    renderHotspots(a, false);
    return;
  }
  S.mapReady ??= createMap($('result-map'), { label: 'Peta hasil analisis NDVI sintetis' }).then((m) => { S.map = m; }, (err) => { S.mapReady = null; throw err; }); // only a failed createMap is retried
  await S.mapReady;
  const f = a.field_id != null ? await api(`/api/fields/${a.field_id}`).catch(() => null) : null;
  if (mine_ !== S.seq) return;
  for (const l of S.layers) l.remove();
  S.layers = [overlay(ov).addTo(S.map)];
  if (f?.coords?.length >= 3) S.layers.push(fieldPolygon(f.coords, { color: null, name: f.name }).addTo(S.map));
  if (!S.fitted) { S.fitted = true; S.map.fitBounds(ov.bounds); }
  $('map-error').hidden = true;
  renderHotspots(a, true);
}

// ---- threshold bar ----

const barClasses = (a) => (a.class_breakdown ?? []).map((r) => ({ code: r.class, label_id: r.label, color_hex: r.color, ndvi_min: a.thresholds?.[r.class] }));

async function patchBounds(lowerBounds) {
  const a = await api(`/api/analyses/${id}/thresholds`, { method: 'PATCH', body: { lower_bounds: lowerBounds } });
  toast(lowerBounds ? 'Batas kelas diterapkan.' : 'Batas bawaan dikembalikan.');
  renderDone(a);
}

function renderBar(a) {
  renderThresholdBar($('threshold-bar'), { thresholds: a.thresholds ?? {}, classes: barClasses(a),
    editable: isPro() && mine(), numbers: isPro(), onApply: patchBounds, onReset: () => patchBounds(null) });
}

// ---- fallback (pct-only) and CycleGAN run ----

async function queueNew(body) {
  const q = await api('/api/analyses', { method: 'POST', body: { ndvi_source: S.a.ndvi_source, ...(S.a.image_id != null ? { image_id: S.a.image_id } : { orthomosaic_id: S.a.orthomosaic_id }), ...body } });
  toast('Analisis baru diantrekan.');
  location.assign(`/app/analisis/${q.id}`); // R69: a new analysis, inference runs again
  return q;
}

// The submit button is read before the await; msgEl shows the server error in place.
async function submitFallback(e, body, msgEl) {
  e.preventDefault();
  const btn = e.submitter ?? e.currentTarget.querySelector('button');
  if (btn.getAttribute('aria-disabled') === 'true') return;
  btn.setAttribute('aria-disabled', 'true');
  msgEl.hidden = true;
  try {
    await queueNew(body());
  } catch (err) {
    showAlert(msgEl, 'd', 'Analisis baru belum bisa diantrekan', err.message === 'luas' ? 'Isi luas lahan lebih dari 0 ha.' : apiErrorText(err));
    msgEl.focus();
    btn.removeAttribute('aria-disabled');
  }
}

async function renderFallback(a) {
  const show = Boolean(a.warning) && mine();
  $('fallback').hidden = !(a.warning);
  if (!a.warning) return;
  $('fallback-warn').replaceChildren(h('p', {}, a.warning),
    h('p', {}, 'Untuk luas dalam hektare, salin foto langsung dari kartu SD drone, atau pilih lahan / isi luasnya di bawah.'));
  for (const f of [$('fb-field-form'), $('fb-manual-form')]) f.hidden = !show;
  if (!show) return;
  if (S.fields) { $('fb-field-form').hidden = false; return; }
  const items = (await apiPage('/api/fields?limit=100').catch(() => ({ items: [] }))).items.filter((f) => f.coords?.length >= 3);
  if (!items.length) { // not cached, so a later render can try again
    $('fb-field-form').hidden = true;
    return;
  }
  S.fields = items;
  $('fb-field').replaceChildren(...S.fields.map((f) => h('option', { value: String(f.id) }, f.name)));
}

function setupFallback() {
  const msg = $('fb-msg');
  $('fb-field-form').onsubmit = (e) => submitFallback(e, () => ({ field_id: Number($('fb-field').value) }), msg);
  $('fb-manual-form').onsubmit = (e) => submitFallback(e, () => {
    const ha = $('manual_area_ha').valueAsNumber;
    if (!(ha >= 0.0001)) throw new Error('luas');
    return { manual_area_ha: ha, ...(S.a.field_id != null && { field_id: S.a.field_id }) };
  }, msg);
  $('cyclegan-btn').onclick = async (e) => {
    const btn = e.currentTarget;
    if (btn.getAttribute('aria-disabled') === 'true') return;
    btn.setAttribute('aria-disabled', 'true');
    $('cyclegan-msg').hidden = true;
    try {
      const q = await api('/api/analyses', { method: 'POST', body: { image_id: S.a.image_id, field_id: S.a.field_id, ndvi_source: 'synthetic_cyclegan' } });
      toast('Analisis pembanding diantrekan.');
      const link = h('a', { class: 'btn sec', href: `/app/analisis/${q.id}` }, `Lihat analisis pembanding #${q.id}`);
      btn.replaceWith(link);
      link.focus();
    } catch (err) {
      btn.removeAttribute('aria-disabled');
      showAlert($('cyclegan-msg'), 'd', 'Pembanding belum bisa dibuat', apiErrorText(err));
      $('cyclegan-msg').focus();
    }
  };
}

// ---- states ----

function renderDone(a) {
  S.a = a;
  $('result').hidden = false;
  renderReadout(a);
  renderBar(a);
  renderFallback(a);
  const cg = mine() && a.image_id != null && a.ndvi_source === 'synthetic_pix2pix';
  $('cyclegan-btn').hidden = !(cg && a.field_id != null);
  $('cyclegan-hint').hidden = !(cg && a.field_id == null);
  renderMap(a);
  renderMeta(a);
}

function render(a) {
  const changed = a.status !== S.status;
  const wasRunning = S.status === 'queued' || S.status === 'running';
  S.status = a.status;
  S.a = a;
  const done = OK.includes(a.status);
  $('progress').hidden = FINAL.includes(a.status);
  $('progress-h').textContent = a.status === 'queued' ? 'Analisis menunggu antrean' : 'Analisis sedang berjalan';
  $('failed').hidden = a.status !== 'failed';
  $('result').hidden = !done;
  if (!FINAL.includes(a.status)) {
    renderStages($('stages'), stageFor(a.status), { announce: false, currentHint: a.status === 'queued' ? ' (menunggu antrean)' : undefined });
    if (changed) $('an-live').textContent = a.status === 'running' ? 'Analisis sedang diproses.' : 'Analisis menunggu antrean.';
  }
  if (a.status === 'failed') {
    $('failed-msg').textContent = a.error_message ?? '';
    $('retry-btn').hidden = !a.can_retry;
    if (changed && wasRunning) $('an-live').textContent = 'Analisis gagal.';
  }
  if (done) {
    renderDone(a);
    if (changed && wasRunning) {
      $('an-live').textContent = 'Analisis selesai.';
      $('map-h').focus();
    }
  }
}

function onError(err, { fatal, exhausted }) {
  if (err.status === 401) return;
  if (!fatal) {
    if (S.errors++ === 0) $('an-live').textContent = 'Koneksi bermasalah. Mencoba lagi otomatis.';
    return;
  }
  $('an-body').hidden = true;
  $('an-state').replaceChildren(stateCard({ ...stateForError(err), action: exhausted
    ? { label: 'Coba lagi', onClick: () => { $('an-h').focus(); poller.resume(); } }
    : { label: 'Kembali ke Riwayat Analisis', href: '/app/analisis' } }));
}

function onData(a) {
  if (S.errors) $('an-live').textContent = 'Koneksi pulih.';
  S.errors = 0;
  $('an-state').replaceChildren();
  $('an-body').hidden = false;
  render(a);
}

const poller = createPoller({
  fetch: () => api(`/api/analyses/${id}`), onData, onError,
  isHidden: () => document.hidden, isFinished: () => FINAL.includes(S.a?.status),
});

async function onRetry(e) {
  const btn = e.currentTarget;
  if (btn.getAttribute('aria-disabled') === 'true') return;
  btn.setAttribute('aria-disabled', 'true');
  $('retry-msg').hidden = true;
  try {
    await api(`/api/analyses/${id}/retry`, { method: 'POST' });
  } catch (err) {
    btn.removeAttribute('aria-disabled');
    showAlert($('retry-msg'), 'd', 'Belum bisa mengulang analisis', apiErrorText(err));
    $('retry-msg').focus();
    return;
  }
  btn.removeAttribute('aria-disabled');
  S.status = null;
  $('an-h').focus();
  await poller.resume();
}

async function main() {
  setBreadcrumb([{ label: 'Dasbor', href: '/app/dasbor' }, { label: 'Riwayat Analisis', href: '/app/analisis' }, { label: `Analisis #${id}` }]);
  document.title = `Analisis #${id} · Sawahku`;
  S.me = await ready.catch(() => null);
  S.health = await api('/api/health-classes').catch(() => null);
  setupFallback();
  $('retry-btn').addEventListener('click', onRetry);
  document.addEventListener('visibilitychange', () => poller.visibility());
  document.addEventListener('sawahku:mode', () => { if (S.a && OK.includes(S.a.status)) { renderBar(S.a); renderHotspots(S.a, Boolean(S.a.overlay?.bounds && S.map)); } });
  await poller.start();
}

if (typeof document !== 'undefined') main();
