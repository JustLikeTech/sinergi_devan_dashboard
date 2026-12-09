import { test } from 'node:test';
import assert from 'node:assert/strict';
import { failNote, classifyFiles, canStart, stageIndex, estimateText, settingsPayload } from '../public/js/lib/upload-flow.js';

const MB = 1048576;
const jpg = (name = 'a.jpg', size = 5e6, type = 'image/jpeg') => ({ name, size, type });
const msgs = (r) => r.errors.map((e) => e.message);

test('classifyFiles: JPEGs by extension, no errors', () => {
  const r = classifyFiles([jpg('DJI_0001.JPG'), { name: 'a.jpeg', size: 1, type: '' }]);
  assert.equal(r.kind, 'jpeg');
  assert.equal(r.files.length, 2);
  assert.deepEqual(r.errors, []);
});

test('classifyFiles: size and format errors name the file', () => {
  let r = classifyFiles([jpg('big.jpg', 31 * MB)]);
  assert.deepEqual(r.errors, [{ name: 'big.jpg', message: 'Ukuran foto maksimal 30 MB.' }]);
  assert.equal(r.files.length, 0);
  assert.equal(classifyFiles([jpg('ok.jpg', 30 * MB)]).errors.length, 0);
  r = classifyFiles([{ name: 'x.png', size: 1, type: 'image/png' }]);
  assert.deepEqual(msgs(r), ['Format tidak didukung. Pilih foto JPEG atau GeoTIFF.']);
});

test('classifyFiles: GeoTIFF rules', () => {
  let r = classifyFiles([{ name: 'ortho.tif', size: 2e8 }]);
  assert.equal(r.kind, 'tiff');
  assert.equal(r.files.length, 1);
  r = classifyFiles([{ name: 'a.tif', size: 1 }, { name: 'b.TIFF', size: 1 }]);
  assert.equal(r.kind, 'tiff');
  assert.equal(r.files.length, 1);
  assert.deepEqual(r.errors, [{ name: 'b.TIFF', message: 'Pilih satu GeoTIFF setiap kali unggah.' }]);
  r = classifyFiles([jpg(), { name: 'a.tif', size: 1 }]);
  assert.equal(r.kind, 'jpeg');
  assert.deepEqual(r.errors, [{ name: 'a.tif', message: 'Unggah GeoTIFF terpisah dari foto JPEG.' }]);
  assert.deepEqual(msgs(classifyFiles([{ name: 'a.tif', size: 1024 * MB + 1 }])), ['Ukuran GeoTIFF maksimal 1 GB.']);
});

test('classifyFiles: at most 50 JPEGs', () => {
  const r = classifyFiles(Array.from({ length: 51 }, (_, i) => jpg(`f${i}.jpg`)));
  assert.equal(r.files.length, 50);
  assert.deepEqual(r.errors, [{ name: 'f50.jpg', message: 'Maksimal 50 foto per unggahan.' }]);
});

test('canStart needs one done and nothing else', () => {
  assert.equal(canStart([{ state: 'done' }, { state: 'failed' }]), false);
  assert.equal(canStart([{ state: 'done' }, { state: 'uploading' }]), false);
  assert.equal(canStart([{ state: 'done' }]), true);
  assert.equal(canStart([]), false);
});

test('stageIndex and estimateText', () => {
  assert.equal(stageIndex('unggah'), 0);
  assert.equal(stageIndex('inferensi'), 2);
  assert.equal(stageIndex('selesai'), 5);
  assert.equal(estimateText(30), 'kurang dari 1 menit');
  assert.equal(estimateText(200), 'sekitar 4 menit');
});

const D = { sangat_sehat: 0.6, sehat: 0.4, kurang_sehat: 0.2, rusak: 0, non_vegetasi: -1 };
const vals = (sehat) => ({ model_version_id: '2', tile_size_px: '256', skip_without_gps: true, save_geotiff: false,
  thresholds: { sangat_sehat: '0.6', sehat, kurang_sehat: '0.2', rusak: '0' } });

test('settingsPayload: numbers, and thresholds only when changed on the active scheme', () => {
  assert.deepEqual(settingsPayload(vals('0.45'), true, D), {
    model_version_id: 2, tile_size_px: 256, skip_without_gps: true, save_geotiff: false,
    user_thresholds: { sangat_sehat: 0.6, sehat: 0.45, kurang_sehat: 0.2, rusak: 0 } });
  assert.equal(settingsPayload(vals('0.45'), false, D).user_thresholds, null);
  assert.equal(settingsPayload(vals('0.4'), true, D).user_thresholds, null);
});

test('failNote names the first failed row and clears when none is left', () => {
  const rows = [{ state: 'done', file: { name: 'a.jpg' } }, { state: 'failed', file: { name: 'b.jpg' }, detail: 'Terlalu besar' }];
  assert.equal(failNote(rows), 'Gagal mengunggah b.jpg: Terlalu besar');
  assert.equal(failNote(rows.slice(0, 1)), '');
  assert.equal(failNote([]), '');
});
