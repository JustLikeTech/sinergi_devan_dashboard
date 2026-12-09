import { test } from 'node:test';
import assert from 'node:assert/strict';

// Own file: map.js caches the tile request per module instance, and this one exercises the failure path.
const attrs = {};
const el = { setAttribute: (k, v) => { attrs[k] = v; }, after(n) { this.next = n; } };
const mk = (tag) => ({ tag, text: '', attrs: {}, setAttribute(k, v) { this.attrs[k] = v; }, addEventListener() {}, append() {} });
const chain = (o) => new Proxy(o, { get: (t, k) => (k === 'then' ? undefined : k in t ? t[k] : () => chain(t)) });
let tileCalls = 0;
globalThis.document = { createElement: mk, createTextNode: (t) => ({ t }), documentElement: {}, addEventListener() {} };
globalThis.window = { addEventListener() {} };
globalThis.fetch = async () => { tileCalls += 1; throw new TypeError('offline'); };
globalThis.L = {
  map: () => chain({ kind: 'map' }),
  control: { zoom: () => chain({}), scale: () => chain({}), layers: () => chain({}) },
  tileLayer: () => { throw new Error('no tiles expected'); },
};
const { createMap } = await import('../public/js/components/map.js');

test('createMap survives a tile settings failure and shows one notice', async () => {
  const map = await createMap(el, { label: 'Peta' });
  assert.equal(map.kind, 'map');
  assert.equal(attrs['aria-label'], 'Peta');
  assert.equal(el.next.attrs.role, 'status');
  assert.equal(tileCalls, 1);
});

test('createMap without opts does not throw', async () => {
  const e2 = { setAttribute() {}, after() {} };
  await createMap(e2);
  assert.equal(tileCalls, 1); // cached failure, no second request
});
