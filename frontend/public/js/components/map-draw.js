// Drawing tools on plain Leaflet: tap to add a vertex, tap-then-tap to move one (dragging also works, never required).
import { cssVar } from './map.js';
import { approxAreaHa, pathLengthM } from '../lib/geo.js';

// While a tool is active, field polygons must not swallow the taps (they would also change the selection).
const lock = (map, on) => map.getContainer().classList.toggle('drawing', on);

const style = () => ({ color: cssVar('--c-primary'), weight: 3, fillOpacity: 0.15, interactive: false });
const ll = (p) => [p.lat, p.lng];

// onChange(points, measure): measure is the length in m (line) or the approximate area in ha (polygon).
export function startDraw(map, { kind, onChange, minPoints = kind === 'polygon' ? 3 : 2, tap = true }) {
  const pts = [];
  const shape = (kind === 'polygon' ? L.polygon : L.polyline)([], style()).addTo(map);
  const dots = L.featureGroup().addTo(map);
  const emit = () => {
    shape.setLatLngs(pts);
    dots.clearLayers();
    for (const p of pts) dots.addLayer(L.circleMarker(p, { radius: 5, color: cssVar('--c-ink'), fillColor: cssVar('--c-surface'), fillOpacity: 1, interactive: false }));
    onChange?.(pts.slice(), kind === 'polygon' ? approxAreaHa(pts) : pathLengthM(pts));
  };
  const click = (e) => { pts.push(ll(e.latlng)); emit(); };
  if (tap) map.on('click', click);
  lock(map, true);
  emit();
  return {
    points: () => pts.slice(),
    add(p) { pts.push(p); emit(); },
    undo() { pts.pop(); emit(); },
    // Stops taking taps and keeps the shape on the map; null while there are too few points.
    finish() {
      map.off('click', click);
      lock(map, false);
      return pts.length >= minPoints ? pts.slice() : null;
    },
    cancel() {
      map.off('click', click);
      lock(map, false);
      shape.remove();
      dots.remove();
    },
  };
}

// Vertex markers are 2.75rem (CSS .vertex). Tap a vertex to select it, then tap the map to move it there.
export function startEdit(map, coords, { onChange }) {
  const pts = coords.map(([lat, lng]) => [lat, lng]);
  const [f, l] = [pts[0], pts.at(-1)];
  if (pts.length > 3 && f[0] === l[0] && f[1] === l[1]) pts.pop(); // API rings may repeat the first point
  const poly = L.polygon(pts, style()).addTo(map);
  let sel = -1;
  const emit = () => { poly.setLatLngs(pts); onChange?.(pts.slice(), approxAreaHa(pts)); };
  const markers = pts.map((p, i) => {
    const m = L.marker(p, {
      icon: L.divIcon({ className: 'vertex', iconSize: null }), draggable: true, title: `Titik ${i + 1}`,
    }).addTo(map);
    m.on('click', () => {
      sel = i;
      markers.forEach((o, j) => {
        o.getElement()?.classList.toggle('sel', j === i);
        o.getElement()?.setAttribute('role', 'button');
        o.getElement()?.setAttribute('aria-pressed', String(j === i));
      });
    });
    m.on('drag', (e) => { pts[i] = ll(e.target.getLatLng()); emit(); });
    return m;
  });
  const click = (e) => {
    if (sel < 0) return;
    pts[sel] = ll(e.latlng);
    markers[sel].setLatLng(e.latlng);
    emit();
  };
  map.on('click', click);
  lock(map, true);
  return {
    points: () => pts.slice(),
    cancel() {
      map.off('click', click);
      lock(map, false);
      poly.remove();
      markers.forEach((m) => m.remove());
    },
  };
}
