// Lahan detail panel (inside #detail): info, latest result, children, zones and trend.
import { api } from '../lib/api.js';
import { h, toast, stateCard, openDialog, setBusy, isBusy, apiErrorText } from '../lib/ui.js';
import { stateForError, canEdit, failText } from '../lib/view-state.js';
import { setBreadcrumb } from '../shell.js';
import { cssVar, overlay, hotspotRect } from '../components/map.js';
import { lineChart } from '../components/chart.js';
import { ringProblem, approxAreaHa } from '../lib/geo.js';
import { formatDecimal, formatDateWib } from '../lib/format.js';
import { SOURCE_LABEL, damagedCodes } from '../lib/labels.js';
import { compareRows, driftRows, hotspotItems, isDone } from '../lib/analysis-flow.js';
import { infoRows, latestModel, classRows, zoneText, trendModel } from '../lib/detail-flow.js';
import { openFieldDialog } from './lahan-edit.js';

const $ = (id) => document.getElementById(id);
const body = (id) => $(id).querySelector('[data-body]');
const isPro = () => document.documentElement.dataset.mode === 'professional';
const LIST_TITLE = 'Lahan & Petak · Sawahku';

// id: the open field; zoneDraw: the active drawing while the zone form is open.
const cur = { id: null, seq: 0, ctx: null, field: null, zones: null, points: null, layer: null, zoneLayer: null, zoneDraw: null, zoneActive: false, bound: false, runs: null, runsSeq: null, damagedColor: null, driftLayer: null };

const swatch = (color) => {
  const el = h('span', { class: 'swatch', 'aria-hidden': 'true' });
  if (color) el.style.backgroundColor = color;
  return el;
};
const note = (text, err = false) => h('p', { class: err ? 'help err' : 'help' }, text);
const idFromPath = () => {
  const m = /^\/app\/lahan\/(\d+)$/.exec(location.pathname);
  return m ? Number(m[1]) : null;
};
const editable = () => cur.field != null && canEdit(cur.field, cur.ctx.me);

// ---- sections ----

function renderInfo(f) {
  const group = cur.ctx.groups.find((g) => g.id === f.farmer_group_id)?.name;
  body('detail-info').replaceChildren(...infoRows(f, group).map(([k, v]) => h('p', {}, k === 'Tanam' ? v : `${k}: ${v}`)));
  $('detail-edit').hidden = !editable();
  $('detail-upload').hidden = !editable();
  $('detail-upload').href = `/app/unggah?lahan=${f.id}`;
}

function renderLatest(f) {
  const el = body('detail-latest');
  if (!f.latest) {
    el.replaceChildren(h('p', {}, 'Belum ada analisis untuk lahan ini.'),
      editable() && h('a', { class: 'btn', href: `/app/unggah?lahan=${f.id}` }, 'Unggah Foto Baru'));
    return;
  }
  const m = latestModel(f.latest);
  el.replaceChildren(
    h('p', { class: 'latest-label' }, swatch(m.color), m.label),
    h('p', {}, `Padi sehat ${m.sehat}`), h('p', {}, m.rusak), m.source && h('p', { class: 'help' }, m.source),
    h('a', { class: 'btn sec', href: m.href }, 'Lihat hasil'));
}

function renderChildren(f) {
  $('detail-children').hidden = !f.summary;
  if (!f.summary) return;
  const kids = [...cur.ctx.fields.values()].filter((k) => k.parent_field_id === f.id);
  body('detail-children').replaceChildren(
    h('p', {}, `${f.summary.field_count} petak`),
    h('ul', { class: 'class-rows' }, classRows(f.summary).map((r) => h('li', {}, swatch(r.color), h('span', {}, r.label), h('span', {}, `${r.pct} · ${r.ha}`)))),
    kids.length > 0 && h('ul', { class: 'child-list' }, kids.map((k) => h('li', {}, h('a', {
      href: `/app/lahan/${k.id}`,
      onclick: (e) => {
        if (e.ctrlKey || e.metaKey || e.shiftKey) return;
        e.preventDefault();
        cur.ctx.select(k.id);
      },
    }, k.name)))));
}

function renderZones() {
  const el = body('detail-zones');
  if (!cur.zones) return;
  el.replaceChildren(cur.zones.length
    ? h('ul', { class: 'zone-rows' }, cur.zones.map((z) => h('li', {}, h('span', {}, zoneText(z, isPro())),
      editable() && h('button', { type: 'button', class: 'btn sec', 'aria-label': `Hapus ${z.plot_id}`, onclick: () => deleteZone(z) }, 'Hapus'))))
    : note('Belum ada zona di lahan ini.'));
  $('zone-draw').hidden = !editable();
}

function renderTrend() {
  const el = body('detail-trend');
  if (!cur.points) return;
  const pro = isPro();
  const t = trendModel(cur.points, pro);
  if (!t.labels.length) { el.replaceChildren(note('Belum ada hasil analisis untuk melihat tren.')); return; }
  const series = t.series.map((s, i) => ({ ...s, color: cssVar(i ? '--c-info' : '--c-primary') || undefined, dash: i ? '6 4' : '' }));
  const chart = pro ? lineChart({ series, labels: t.labels, yLabel: 'NDVI rata-rata', min: 0, max: 1 })
    : lineChart({ series, labels: t.labels, yLabel: '% padi sehat', min: 0, max: 100 });
  el.replaceChildren(t.sentence && h('p', {}, t.sentence), chart,
    pro && h('div', { class: 'table-wrap' }, h('table', { class: 'data' },
      h('thead', {}, h('tr', {}, ['Tanggal', 'Sumber', 'Model', 'NDVI rata-rata', 'Rusak (%)', 'Rusak (ha)'].map((c) => h('th', { scope: 'col' }, c)))),
      h('tbody', {}, t.rows.map((r) => h('tr', {}, r.map((c) => h('td', {}, c))))))));
}

// ---- map ----

function outline(f) {
  if (!cur.ctx.map || !f.coords || f.coords.length < 3) return;
  cur.layer = L.featureGroup().addTo(cur.ctx.map);
  const poly = L.polygon(f.coords, { color: cssVar('--c-ink'), weight: 3, fill: false }).addTo(cur.layer);
  cur.ctx.map.fitBounds(poly.getBounds(), { padding: [20, 20] });
}

function drawZones() {
  if (!cur.layer || !cur.zones) return;
  cur.zoneLayer?.remove();
  cur.zoneLayer = L.featureGroup(cur.zones.filter((z) => z.coords?.length >= 3).map((z) => L.polygon(z.coords, {
    color: cssVar('--c-primary'), weight: 2, dashArray: '6 4', fill: false,
  }).bindTooltip(z.plot_id))).addTo(cur.layer);
}

async function loadOverlay(f, seq) {
  if (!f.latest || !cur.layer) return;
  try {
    const a = await api(`/api/analyses/${f.latest.analysis_id}`);
    if (seq !== cur.seq || !a.overlay?.bounds || !cur.layer) return;
    overlay({ url: a.overlay.url, bounds: a.overlay.bounds }).addTo(cur.layer).bringToBack();
  } catch { /* the map still shows the outline */ }
}

// ---- zones ----

async function loadZones(id, seq) {
  try {
    const zones = await api(`/api/fields/${id}/subplots`);
    if (seq !== cur.seq) return;
    cur.zones = zones;
    renderZones();
    drawZones();
  } catch (err) {
    if (seq === cur.seq) body('detail-zones').replaceChildren(note(failText(err), true));
  }
}

function deleteZone(z) {
  openDialog({
    title: `Hapus zona ${z.plot_id}?`, body: h('p', {}, 'Zona ini dihapus dari daftar. Foto dan hasil analisis tetap tersimpan.'),
    actions: [
      {
        label: 'Ya, hapus', kind: 'danger',
        async onClick(d) {
          d.setError(null);
          d.setBusy(true);
          try {
            await api(`/api/subplots/${z.id}`, { method: 'DELETE' });
          } catch (err) {
            d.setBusy(false);
            d.setError(err);
            return;
          }
          d.setBusy(false);
          d.close();
          toast('Zona dihapus.');
          await loadZones(cur.id, cur.seq);
          $('detail-title').focus();
        },
      },
      { label: 'Batal', kind: 'sec', onClick: (d) => d.close() },
    ],
  });
}

// Runs whenever the zone draw session ends, however it ends (Batal, save, another tool, another field).
function zoneEnded() {
  cur.zoneActive = false;
  cur.zoneDraw = null;
  $('zone-form').hidden = true;
}

function endZone() {
  if (cur.zoneActive) cur.ctx.zoneTool.end(); // ends the session, which calls zoneEnded
}

// Focus the draw button, or the zones heading when the button is hidden (read-only, Amatir).
function focusZones() {
  const b = $('zone-draw');
  (b.offsetParent !== null ? b : $('detail-title')).focus();
}

function startZone() {
  const ctx = cur.ctx;
  ctx.zoneTool.draw({
    kind: 'polygon', done: 'Selesai', onEnd: zoneEnded, onStart: () => { cur.zoneActive = true; }, // set after the old session ended
    hint: (n, area) => `Ketuk peta untuk menaruh titik zona. Titik: ${n} · ± ${formatDecimal(area, 2)} ha`,
    onDone(d) {
      const problem = ringProblem(d.points());
      if (problem) { ctx.zoneTool.hint(problem); return; }
      cur.zoneDraw = d;
      cur.zoneActive = true;
      $('zone-form').hidden = false;
      ctx.zoneTool.hint(`Zona ± ${formatDecimal(approxAreaHa(d.points()), 2)} ha. Isi nama zona, lalu tekan Simpan zona.`);
      $('zone-name').focus();
    },
  });
}

async function saveZone(e) {
  e.preventDefault();
  const form = e.currentTarget;
  const btn = form.querySelector('[type=submit]');
  const ctx = cur.ctx;
  const id = cur.id;
  const pts = cur.zoneDraw?.points() ?? [];
  const problem = ringProblem(pts);
  if (problem) { ctx.zoneTool.hint(problem); return; }
  const name = form.elements.plot_id.value.trim();
  const petak = form.elements.create_petak.checked;
  if (isBusy(btn)) return;
  setBusy(btn, true);
  try {
    await api(`/api/fields/${id}/subplots`, { method: 'POST', json: { ...(name && { plot_id: name }), coords: pts, create_petak: petak } });
  } catch (err) {
    setBusy(btn, false);
    ctx.zoneTool.hint(apiErrorText(err)); // outside_field and the rest: shown in the hint bar
    $('draw-hint').focus();
    return;
  }
  setBusy(btn, false);
  form.reset();
  endZone();
  toast('Zona disimpan.');
  if (petak) {
    try { await ctx.reload(); } catch { toast('Zona tersimpan, tetapi daftar belum bisa dimuat ulang. Muat ulang halaman.', 'd'); }
  } else {
    await loadZones(id, cur.seq);
  }
  focusZones();
}

// ---- compare and drift (Profesional) ----

const dateOf = (a) => formatDateWib(a.finished_at ?? a.queued_at);
const optText = (a) => `${dateOf(a)} · ${SOURCE_LABEL[a.ndvi_source] ?? a.ndvi_source}`;

const table = (head, rows) => h('div', { class: 'table-wrap' }, h('table', { class: 'data' },
  h('thead', {}, h('tr', {}, head.map((c) => h('th', { scope: 'col' }, c)))),
  h('tbody', {}, rows.map((r) => h('tr', {}, h('th', { scope: 'row' }, r.label), h('td', {}, r.a), h('td', {}, r.b), h('td', {}, r.delta))))));

const pick = (id, label, runs, value) => h('div', { class: 'fld' }, h('label', { class: 'f', for: id }, label),
  h('div', { class: 'inp' }, h('select', { id }, runs.map((a) => h('option', { value: a.id, selected: a.id === value }, optText(a))))));

// Both sections share one run list: done analyses, newest first.
function renderPickers() {
  const runs = cur.runs;
  const compare = body('detail-compare');
  const drift = body('detail-drift');
  if (!runs) return;
  if (runs.length < 2) {
    const msg = note('Butuh minimal dua analisis selesai untuk membandingkan.');
    compare.replaceChildren(msg);
    drift.replaceChildren(note('Butuh minimal dua analisis selesai untuk melihat perubahan.'));
    return;
  }
  const form = (kind, la, lb, btn, run) => h('form', { class: 'pick-form', novalidate: true, onsubmit: run },
    pick(`${kind}-a`, la, runs, runs[1].id), pick(`${kind}-b`, lb, runs, runs[0].id),
    h('button', { type: 'submit', class: 'btn sec' }, btn), h('div', { 'data-out': true, 'aria-live': 'polite' }));
  compare.replaceChildren(form('cmp', 'Analisis A', 'Analisis B', 'Bandingkan', runCompare));
  drift.replaceChildren(form('drf', 'Dari', 'Ke', 'Hitung perubahan', runDrift));
}

async function loadRuns(id, seq) {
  if (!isPro() || cur.runsSeq === seq) return; // a load for this open is already in flight (mode toggles call again)
  cur.runsSeq = seq;
  try {
    const r = await api(`/api/fields/${id}/analyses?limit=100`);
    if (seq !== cur.seq) return;
    cur.runs = r.items.filter((a) => isDone(a.status));
    renderPickers();
  } catch (err) {
    if (seq !== cur.seq) return;
    for (const s of ['detail-compare', 'detail-drift']) body(s).replaceChildren(note(failText(err), true));
  } finally {
    if (cur.runsSeq === seq) cur.runsSeq = null;
  }
}

const alertBox = (kind, text) => h('div', { class: `alert ${kind}`, role: kind === 'd' ? 'alert' : 'status' }, h('p', {}, text));

// Runs one request for a form and renders into its [data-out]; stale if the field changed meanwhile.
async function runPick(e, path, render, infoCodes = []) {
  e.preventDefault();
  const form = e.currentTarget;
  const btn = form.querySelector('[type=submit]');
  const out = form.querySelector('[data-out]');
  if (btn.getAttribute('aria-busy') === 'true') return;
  const [a, b] = [...form.querySelectorAll('select')].map((s) => s.value);
  const { id, seq } = cur;
  // Result boxes take focus on every outcome; aria-disabled keeps focus on the button while busy.
  const show = (...nodes) => {
    const box = h('div', { 'data-result': true, tabindex: '-1' }, nodes.filter(Boolean));
    out.replaceChildren(box);
    box.focus();
  };
  if (a === b) { show(alertBox('i', 'Pilih dua analisis yang berbeda.')); return; }
  const label = btn.textContent;
  btn.setAttribute('aria-busy', 'true');
  btn.setAttribute('aria-disabled', 'true');
  btn.textContent = 'Memproses…';
  out.replaceChildren(note('Memuat…'));
  const done = () => {
    btn.removeAttribute('aria-busy');
    btn.removeAttribute('aria-disabled');
    btn.textContent = label;
  };
  let nodes;
  try {
    const res = await api(`/api/fields/${id}/${path(a, b)}`);
    nodes = seq === cur.seq ? await render(res, seq) : null;
  } catch (err) {
    done();
    if (seq === cur.seq) show(alertBox(infoCodes.includes(err.code) ? 'i' : 'd', failText(err)));
    return;
  }
  done();
  if (seq === cur.seq && nodes) show(...nodes);
}

const runCompare = (e) => runPick(e, (a, b) => `compare?a=${a}&b=${b}`, (res) => [
  res.schemes_differ && alertBox('i', 'Kedua analisis memakai skema kelas berbeda; kelas yang tidak ada di salah satunya ditandai –.'),
  table(['Kelas', 'A', 'B', 'Selisih (poin)'], compareRows(res))]);

async function damagedColor() {
  if (cur.damagedColor == null) {
    const { classes } = await api('/api/health-classes');
    const code = damagedCodes({ classes })[0];
    cur.damagedColor = classes.find((c) => c.code === code)?.color_hex ?? '';
  }
  return cur.damagedColor;
}

function clearDrift() {
  cur.driftLayer?.remove();
  cur.driftLayer = null;
}

const runDrift = (e) => runPick(e, (a, b) => `drift?from=${a}&to=${b}`, async (d, seq) => {
  let color = '';
  try { color = await damagedColor(); } catch { /* hotspots are still listed */ }
  if (seq !== cur.seq) return null; // the field changed while the colour loaded
  clearDrift();
  const items = hotspotItems(d.hotspots);
  if (cur.layer && color) {
    cur.driftLayer = L.featureGroup(items.filter((i) => i.bounds).map((i) => hotspotRect(i.bounds, { color, label: i.label }))).addTo(cur.layer);
  }
  return [
    d.warning && alertBox('w', d.warning),
    h('p', {}, d.summary),
    h('p', {}, `Memburuk ${formatDecimal(d.degraded_pct, 1)}% · Membaik ${formatDecimal(d.improved_pct, 1)}%`),
    table(['Kelas', 'Dari', 'Ke', 'Selisih (poin)'], driftRows(d)),
    items.length ? h('ul', { class: 'zone-rows' }, items.map((i) => h('li', {}, i.text))) : note('Tidak ada titik perubahan yang menonjol.')];
}, ['drift_needs_two']);

// ---- trend ----

async function loadTrend(id, seq) {
  try {
    const r = await api(`/api/fields/${id}/timeseries`);
    if (seq !== cur.seq) return;
    cur.points = r.points;
    renderTrend();
  } catch (err) {
    if (seq === cur.seq) body('detail-trend').replaceChildren(note(failText(err), true));
  }
}

// ---- open / close ----

function bindOnce() {
  if (cur.bound) return;
  cur.bound = true;
  $('detail-close').addEventListener('click', () => {
    const id = cur.id;
    history.pushState({}, '', '/app/lahan');
    cur.ctx.onSelect?.();
    closeDetail(cur.ctx, { focusId: id });
  });
  $('detail-edit').addEventListener('click', () => openFieldDialog(cur.ctx, { field: cur.field }));
  $('zone-draw').addEventListener('click', startZone);
  $('zone-form').addEventListener('submit', saveZone);
  $('zone-cancel').addEventListener('click', () => { endZone(); focusZones(); });
  document.addEventListener('sawahku:mode', () => { if (cur.id != null) { renderZones(); renderTrend(); if (!cur.runs) loadRuns(cur.id, cur.seq); } });
}

function clearMap() {
  cur.layer?.remove();
  cur.layer = null;
  cur.driftLayer = null;
  cur.zoneLayer = null;
}

export async function openDetail(id, ctx, { focus = true } = {}) {
  cur.ctx = ctx;
  bindOnce();
  cur.seq += 1;
  const seq = cur.seq;
  if (cur.id !== id) {
    cur.zones = null;
    cur.points = null;
    cur.runs = null;
    body('detail-compare').replaceChildren(note('Memuat analisis…'));
    body('detail-drift').replaceChildren(note('Memuat analisis…'));
    body('detail-zones').replaceChildren(note('Memuat zona…'));
    body('detail-trend').replaceChildren(note('Memuat tren…'));
  }
  cur.id = id;
  endZone();
  clearMap();
  $('detail').hidden = false;
  $('panel').classList.add('has-detail');
  if (focus) {
    $('detail-body').hidden = true;
    $('detail-state').replaceChildren(note('Memuat data lahan…'));
  }
  let f;
  try {
    f = await api(`/api/fields/${id}`);
  } catch (err) {
    if (seq !== cur.seq) return;
    cur.field = null;
    $('detail-body').hidden = true;
    $('detail-state').replaceChildren(stateCard(stateForError(err)));
    setBreadcrumb([{ label: 'Dasbor', href: '/app/dasbor' }, { label: 'Lahan & Petak', href: '/app/lahan' }, { label: 'Detail lahan' }]);
    if (focus) $('detail-title').focus();
    return;
  }
  if (seq !== cur.seq) return;
  cur.field = f;
  $('detail-state').replaceChildren();
  $('detail-body').hidden = false;
  $('detail-title').textContent = f.name;
  document.title = `${f.name} · Sawahku`;
  setBreadcrumb([{ label: 'Dasbor', href: '/app/dasbor' }, { label: 'Lahan & Petak', href: '/app/lahan' }, { label: f.name }]);
  renderInfo(f);
  renderLatest(f);
  renderChildren(f);
  renderZones();
  renderTrend();
  outline(f);
  drawZones();
  if (focus) $('detail-title').focus();
  await Promise.all([loadOverlay(f, seq), loadZones(id, seq), loadTrend(id, seq), loadRuns(id, seq)]);
}

// Re-render after the field lists were reloaded (an edit, a new petak, a delete).
export async function refreshDetail(ctx) {
  if (cur.id == null) return;
  const id = idFromPath();
  if (id === cur.id) await openDetail(id, ctx, { focus: false });
  else closeDetail(ctx, { focus: false });
}

export function closeDetail(ctx, { focus = true, focusId = null } = {}) {
  cur.seq += 1;
  cur.id = null;
  cur.field = null;
  endZone();
  clearMap();
  $('detail').hidden = true;
  $('panel').classList.remove('has-detail');
  setBreadcrumb([{ label: 'Lahan & Petak' }]);
  document.title = LIST_TITLE;
  if (!focus) return;
  const link = focusId != null && [...document.querySelectorAll(`[data-field-id="${focusId}"]`)].find((e) => e.offsetParent !== null)?.querySelector('a');
  (link || $('peta')).focus();
}
