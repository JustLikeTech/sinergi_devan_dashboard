import { test } from 'node:test';
import assert from 'node:assert/strict';
import { cropRect } from '../public/js/components/crop-dialog.js';

test('cropRect centres and zooms', () => {
  assert.deepEqual(cropRect(1000, 500, 1, 0, 0), { sx: 250, sy: 0, size: 500 });
  assert.deepEqual(cropRect(1000, 500, 2, 0, 0), { sx: 375, sy: 125, size: 250 });
});

test('cropRect pans to the edges', () => {
  assert.deepEqual(cropRect(1000, 500, 1, 1, 0), { sx: 500, sy: 0, size: 500 });
  assert.deepEqual(cropRect(1000, 500, 2, -1, -1), { sx: 0, sy: 0, size: 250 });
});

test('cropRect clamps zoom and pan', () => {
  assert.deepEqual(cropRect(1000, 500, 9, 5, 0), cropRect(1000, 500, 3, 1, 0));
  assert.deepEqual(cropRect(1000, 500, 0.2, -5, 5), cropRect(1000, 500, 1, -1, 1));
});
