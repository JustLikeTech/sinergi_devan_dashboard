import { test } from 'node:test';
import assert from 'node:assert/strict';
import { DEFAULT_PREFS, normalizePrefs, mergePrefs, loadPrefs } from '../public/js/lib/prefs.js';

const local150 = { text_scale: 150, high_contrast: false, cursor: 'normal', reduce_motion: false };

test('normalizePrefs keeps valid values', () => {
  const p = { text_scale: 125, high_contrast: true, cursor: 'large', reduce_motion: true };
  assert.deepEqual(normalizePrefs(p), p);
});

test('normalizePrefs falls back per key and drops extras', () => {
  assert.deepEqual(normalizePrefs({ text_scale: 130, cursor: 'huge', x: 1 }), DEFAULT_PREFS);
  assert.deepEqual(normalizePrefs(null), DEFAULT_PREFS);
});

test('mergePrefs: server wins when complete, else local is pushed', () => {
  assert.deepEqual(mergePrefs({}, local150), { prefs: local150, push: true });
  const full = { text_scale: 125, high_contrast: true, cursor: 'large', reduce_motion: true };
  assert.deepEqual(mergePrefs(full, local150), { prefs: full, push: false });
  assert.equal(mergePrefs({}, DEFAULT_PREFS).push, false);
});

test('loadPrefs survives bad JSON', () => {
  globalThis.localStorage = { getItem: () => '{bad' };
  assert.deepEqual(loadPrefs(), DEFAULT_PREFS);
  delete globalThis.localStorage;
});

test('normalizePrefs accepts the backend text scales 112, rejects 175', () => {
  assert.equal(normalizePrefs({ text_scale: 112 }).text_scale, 112);
  assert.equal(normalizePrefs({ text_scale: 175 }).text_scale, 100);
});
