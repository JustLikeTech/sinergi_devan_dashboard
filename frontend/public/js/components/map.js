// Leaflet map helpers. Uses the global `L` (vendored, loaded with defer before page modules).
import { api } from '../lib/api.js';
import { h } from '../lib/ui.js';

const TILE_NOTICE = 'Citra satelit tidak dapat dimuat. Batas lahan tetap tampil.';
const JEMBER = [-8.17, 113.70];
let tilesPromise = null;

export const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

// One request per page; a failure is cached as null so the map still opens without a base layer.
const loadTiles = () => (tilesPromise ??= api('/api/map-tiles').catch(() => null));

const tileLayer = (t) => L.tileLayer(t.url, { attribution: t.attribution, maxZoom: t.maxZoom });

export async function createMap(el, { label } = {}) {
  el.setAttribute('role', 'region');
  if (label) el.setAttribute('aria-label', label);
  const map = L.map(el, { zoomControl: false }).setView(JEMBER, 12);
  L.control.zoom({ zoomInTitle: 'Perbesar', zoomOutTitle: 'Perkecil' }).addTo(map);
  L.control.scale({ imperial: false }).addTo(map);
  const tiles = await loadTiles();
  let notice = null;
  const showNotice = () => {
    if (notice) return;
    notice = h('p', { class: 'map-note', role: 'status' }, TILE_NOTICE);
    el.after(notice);
  };
  if (!tiles) {
    showNotice();
    return map;
  }
  const satelit = tileLayer(tiles.default);
  const jalan = tileLayer(tiles.osm);
  for (const layer of [satelit, jalan]) layer.on('tileerror', showNotice);
  satelit.addTo(map);
  L.control.layers({ Satelit: satelit, 'Peta jalan': jalan }).addTo(map);
  return map;
}

export function fieldPolygon(coords, { color, name, label }) {
  const style = color
    ? { color: cssVar('--c-ink'), weight: 2, fillColor: color, fillOpacity: 0.55 }
    : { color: cssVar('--c-ink'), weight: 2, dashArray: '6 6', fillOpacity: 0 };
  return L.polygon(coords, style).bindTooltip(label ? `${name} · ${label}` : name);
}

export const overlay = ({ url, bounds }) => L.imageOverlay(url, bounds);

export const hotspotRect = (bounds, { color, label }) =>
  L.rectangle(bounds, { color, weight: 3, fill: false }).bindTooltip(label);
