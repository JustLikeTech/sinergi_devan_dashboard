import { test } from 'node:test';
import assert from 'node:assert/strict';

// Minimal DOM stand-in: just what enhancePasswordField and ui.h touch.
class El {
  constructor(tag) { this.tag = tag; this.kids = []; this.attrs = {}; this.dataset = {}; this.listeners = {}; this.hidden = false; this.parent = null; this.textContent = ''; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  getAttribute(k) { return this.attrs[k] ?? null; }
  addEventListener(t, f) { this.listeners[t] = f; }
  append(...n) { for (const c of n) { if (c instanceof El) c.parent = this; this.kids.push(c); } }
  after(...n) { const i = this.parent.kids.indexOf(this); this.parent.kids.splice(i + 1, 0, ...n); }
  closest() { return this.parent; }
  get firstChild() { return this.kids[0]; }
  get lastChild() { return this.kids[this.kids.length - 1]; }
}
globalThis.document = { body: { prepend() {}, append() {} }, addEventListener() {}, createElement: (t) => new El(t), createElementNS: (_n, t) => new El(t), createTextNode: (t) => ({ text: t }) };
globalThis.window = { addEventListener() {} };
const { enhancePasswordField } = await import('../public/js/components/password-field.js');

test('strength text and bar stay hidden until the field has input', () => {
  const root = new El('div');
  const box = new El('div');
  const input = new El('input');
  input.id = 'pw'; input.value = '';
  box.append(input);
  root.append(box);
  enhancePasswordField(input);
  const [, meter, bar] = root.kids;
  assert.equal(meter.hidden, true);
  assert.equal(bar.hidden, true);
  input.value = 'a';
  input.listeners.input();
  assert.equal(meter.hidden, false);
  assert.equal(bar.hidden, false);
  assert.match(meter.textContent, /Lemah/);
  input.value = '';
  input.listeners.input();
  assert.equal(meter.hidden, true);
  assert.equal(bar.hidden, true);
});
