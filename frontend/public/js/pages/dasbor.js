// Dasbor: overview cards, health map, alerts and latest uploads.
import { ready, setBreadcrumb } from '../shell.js';
import { api } from '../lib/api.js';
import { h, stateCard, setBusy, isBusy } from '../lib/ui.js';
import { stateForError } from '../lib/view-state.js';
import { STATUS_LABEL, damagedCodes } from '../lib/labels.js';
import { formatDateWib, formatPct, formatHa, formatDecimal } from '../lib/format.js';
import { greeting, overviewCards, toLatLng, rangeText, petakRows, mapNote } from '../lib/dashboard-flow.js';
import { createMap, fieldPolygon, overlay } from '../components/map.js';

const $ = (id) => document.getElementById(id);
const NO_FIELD = 'Belum ditautkan';

function swatch(color) {
  const el = h('span', { class: 'swatch', 'aria-hidden': 'true' });
  el.style.backgroundColor = color; // CSSOM, not a style attribute
  return el;
}

function popup(p) {
  return h('div', { class: 'popup' },
    h('strong', {}, p.name), h('br'),
    p.label, h('br'),
    `${formatPct(p.damaged_pct, 1, '–')} rusak`, h('br'),
    `Foto terakhir: ${p.photo_date ? formatDateWib(p.photo_date) : '–'}`, h('br'),
    h('a', { href: `/app/lahan/${p.id}` }, 'Lihat lahan'));
}

function renderAlerts(alerts) {
  $('alerts').replaceChildren(...(alerts.length
    ? alerts.map((a) => h('li', {}, h('span', {}, a.message, ' '), a.link?.field_id != null && h('a', { href: `/app/lahan/${a.link.field_id}` }, 'Periksa')))
    : [h('li', {}, 'Tidak ada petak yang perlu dicek.')]));
}

function renderFeed(items, names) {
  $('feed').replaceChildren(...(items.length
    ? items.map((a) => h('li', {},
      h('span', {}, `${formatDateWib(a.finished_at || a.queued_at)} · ${names.get(a.field_id) ?? NO_FIELD} · ${STATUS_LABEL[a.status] ?? a.status} `),
      h('a', { href: `/app/analisis/${a.id}` }, 'Lihat hasil')))
    : [h('li', {}, 'Belum ada unggahan.')]));
}

function renderLegend(classes) {
  $('legend').replaceChildren(...classes.map((c) => h('li', {},
    swatch(c.color_hex), c.label_id, h('span', { class: 'only-pro help' }, ` ${rangeText(c)}`))));
}

function renderPro(ov) {
  $('class-table').tBodies[0].replaceChildren(...ov.classes.map((c) => h('tr', {},
    h('td', {}, swatch(c.color), ` ${c.label}`), h('td', {}, formatPct(c.pct, 1, '–')), h('td', {}, formatHa(c.ha)))));
  const notes = [];
  if (ov.estimated_harvest_t != null) notes.push(`Perkiraan panen: ${formatDecimal(ov.estimated_harvest_t)} ton`);
  if (ov.pct_only_count > 0) notes.push(`${ov.pct_only_count} petak hanya punya persentase (metadata foto tidak lengkap)`);
  $('pro-notes').textContent = notes.join('. ');
}

function renderPetak(features) {
  const rows = petakRows(features);
  $('petak-empty').hidden = rows.length > 0;
  $('petak-table').hidden = rows.length === 0;
  $('petak-table').tBodies[0].replaceChildren(...rows.map((r) => h('tr', {},
    h('th', { scope: 'row' }, r.name), h('td', {}, r.label), h('td', {}, r.damaged), h('td', {}, r.photo),
    h('td', {}, h('a', { href: r.href }, 'Lihat lahan', h('span', { class: 'visually-hidden' }, ` ${r.name}`))))));
}

let map = null;
let mapReady = null; // one createMap per page, even when a reload overlaps the first load
let group = null;
let drawn = []; // [{poly, feature, extra: ImageOverlay|null per layer}]

function applyLayer() {
  const mode = document.querySelector('input[name=layer]:checked').value;
  group.clearLayers();
  for (const d of drawn) {
    const img = mode === 'ndvi' ? d.ndvi : mode === 'real' ? d.real : null;
    d.poly.setStyle({ fillOpacity: mode === 'health' ? d.fillOpacity : 0 });
    if (img) group.addLayer(img);
    group.addLayer(d.poly);
  }
}

async function renderMap(features) {
  mapReady ??= createMap($('peta'), { label: 'Peta interaktif kesehatan sawah' }).catch((err) => { mapReady = null; throw err; }); // a failed createMap is retried by the next load
  map = await mapReady;
  group ??= L.featureGroup().addTo(map);
  drawn = features.map((f) => {
    const p = f.properties;
    const poly = fieldPolygon(toLatLng(f.geometry.coordinates), { color: p.color, name: p.name, label: p.label }).bindPopup(popup(p));
    return {
      poly, fillOpacity: poly.options.fillOpacity,
      ndvi: p.overlay ? overlay(p.overlay) : null, real: p.real_overlay ? overlay(p.real_overlay) : null,
    };
  });
  const hasReal = drawn.some((d) => d.real);
  document.querySelector('input[name=layer][value=real]').setAttribute('aria-disabled', String(!hasReal));
  $('real-note').textContent = hasReal ? '' : '(belum ada data)';
  if (!hasReal && document.querySelector('input[name=layer]:checked').value === 'real') {
    document.querySelector('input[name=layer][value=health]').checked = true;
  }
  $('map-note').textContent = mapNote(features);
  applyLayer();
  map.invalidateSize();
  if (drawn.length) map.fitBounds(group.getBounds(), { padding: [20, 20] });
}

const stamp = () => { $('updated').textContent = `Diperbarui ${formatDateWib(new Date().toISOString()).split(', ')[1]}`; };

async function load() {
  const me = await ready;
  const [ov, geo, classes, analyses] = await Promise.all([
    api('/api/dashboard/overview'), api('/api/dashboard/map'), api('/api/health-classes'), api('/api/analyses?limit=5'),
  ]);
  $('dash-state').replaceChildren();
  $('greeting').textContent = `${greeting()}, ${me.nickname || me.full_name}`;
  if (ov.field_count === 0) {
    $('dash-body').hidden = true;
    $('dash-state').append(stateCard({
      kind: 'empty', title: 'Belum ada data pemantauan', body: 'Unggah foto drone pertama Anda, atau tambahkan lahan dulu.',
      action: { label: 'Unggah Foto Drone', href: '/app/unggah' },
    }), h('p', {}, h('a', { class: 'btn sec', href: '/app/lahan#tambah' }, 'Tambah Lahan')));
    stamp();
    return;
  }
  $('dash-body').hidden = false; // before the map: Leaflet measures a visible container
  $('stat-cards').replaceChildren(...overviewCards(ov, damagedCodes(classes)).map((c) => h('div', { class: 'stat' },
    h('span', {}, c.label), h('b', {}, c.value), h('small', {}, c.note))));
  renderLegend([...classes.classes].sort((a, b) => a.sort_order - b.sort_order));
  renderPro(ov);
  renderAlerts(ov.alerts);
  const names = new Map(geo.features.map((f) => [f.properties.id, f.properties.name]));
  renderFeed(analyses, names);
  renderPetak(geo.features);
  await renderMap(geo.features);
  stamp();
}

async function main() {
  setBreadcrumb([{ label: 'Dasbor' }]);
  const show = async (fn) => {
    try {
      await fn();
    } catch (err) {
      $('dash-body').hidden = true;
      $('dash-state').replaceChildren(stateCard(stateForError(err)));
    }
  };
  $('reload').addEventListener('click', async (e) => {
    const btn = e.currentTarget;
    if (isBusy(btn)) return;
    setBusy(btn, true);
    await show(load);
    setBusy(btn, false);
  });
  document.addEventListener('sawahku:mode', () => {
    if (!map || document.documentElement.dataset.mode === 'professional') return;
    document.querySelector('input[name=layer][value=health]').checked = true; // the switch is hidden in Amatir
    applyLayer();
  });
  for (const r of document.querySelectorAll('input[name=layer]')) {
    r.addEventListener('change', () => {
      if (r.getAttribute('aria-disabled') === 'true') document.querySelector('input[name=layer][value=health]').checked = true;
      if (map) applyLayer();
    });
  }
  await show(load);
}

if (typeof document !== 'undefined') main();
