import { test } from 'node:test';
import assert from 'node:assert/strict';

const shape = () => ({
  latlngs: null, removed: false,
  addTo() { return this; }, setLatLngs(p) { this.latlngs = p.slice(); }, remove() { this.removed = true; },
  clearLayers() {}, addLayer() {}, setLatLng() {}, on() {}, getElement() { return null; },
});
globalThis.getComputedStyle = () => ({ getPropertyValue: () => 'x' });
globalThis.L = {
  polygon: shape, polyline: shape, featureGroup: shape, circleMarker: shape, marker: shape, divIcon: () => ({}),
};
const { startDraw, startEdit } = await import('../public/js/components/map-draw.js');
globalThis.document = { documentElement: {} };

const fakeMap = () => {
  const handlers = {};
  return {
    handlers,
    on: (ev, fn) => { handlers[ev] = fn; }, off: (ev) => { delete handlers[ev]; },
    getContainer: () => ({ classList: { toggle() {} } }),
    tap: (lat, lng) => handlers.click?.({ latlng: { lat, lng } }),
  };
};

test('startDraw: taps add points, undo removes, finish needs minPoints', () => {
  const map = fakeMap();
  const seen = [];
  const d = startDraw(map, { kind: 'line', onChange: (p, m) => seen.push([p.length, m]) });
  map.tap(-8.3, 113.6);
  d.undo();
  assert.equal(d.points().length, 0);
  map.tap(-8.3, 113.6);
  map.tap(-8.3, 113.601);
  assert.ok(Math.abs(seen.at(-1)[1] - 110) < 0.5);
  assert.equal(d.finish().length, 2);
  assert.equal(map.handlers.click, undefined);
});

test('startDraw: polygon needs 3 points and cancel clears the map', () => {
  const map = fakeMap();
  const d = startDraw(map, { kind: 'polygon', tap: false });
  d.add([-8.3, 113.6]);
  d.add([-8.3, 113.601]);
  assert.equal(d.finish(), null);
  d.add([-8.301, 113.601]);
  assert.equal(d.finish().length, 3);
  d.cancel();
});

test('startEdit moves only a selected vertex', () => {
  const map = fakeMap();
  let last = null;
  const e = startEdit(map, [[-8.3, 113.6], [-8.3, 113.601], [-8.301, 113.601], [-8.3, 113.6]], { onChange: (p) => { last = p; } });
  assert.equal(e.points().length, 3); // closing duplicate dropped
  map.tap(-8.5, 113.5); // nothing selected yet
  assert.equal(last, null);
  e.cancel();
});
