import { test } from 'node:test';
import assert from 'node:assert/strict';
import { setBusy, isBusy } from '../public/js/lib/ui.js';

const button = (text) => {
  const attrs = {};
  return {
    textContent: text, dataset: {}, attrs, disabled: false,
    getAttribute: (k) => attrs[k] ?? null,
    setAttribute: (k, v) => { attrs[k] = String(v); },
  };
};

test('setBusy uses aria-disabled and aria-busy, never disabled (focus stays)', () => {
  const b = button('Simpan');
  setBusy(b, true);
  assert.equal(b.disabled, false);
  assert.deepEqual([b.attrs['aria-disabled'], b.attrs['aria-busy'], b.textContent], ['true', 'true', 'Memproses…']);
  assert.equal(isBusy(b), true);
  setBusy(b, true); // re-entry keeps the original label
  setBusy(b, false);
  assert.deepEqual([b.attrs['aria-disabled'], b.textContent, isBusy(b)], ['false', 'Simpan', false]);
});
