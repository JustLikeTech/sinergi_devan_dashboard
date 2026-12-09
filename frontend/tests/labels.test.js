import { test } from 'node:test';
import assert from 'node:assert/strict';
import { STAGES, STATUS_LABEL, HEALTHY, damagedCodes, USER_STATUS_LABEL, ROLE_LABEL, AUDIT_ACTION_LABEL } from '../public/js/lib/labels.js';

test('STAGES are the five TRD 6C names', () => {
  assert.deepEqual(STAGES, ['Unggah', 'Validasi metadata', 'Inferensi Pix2Pix', 'Klasifikasi NDVI', 'Hitung luas']);
});

test('STATUS_LABEL keys are analysis statuses', () => {
  const ok = ['queued', 'running', 'completed', 'completed_pct_only', 'failed'];
  assert.ok(Object.keys(STATUS_LABEL).every((k) => ok.includes(k)));
});

test('HEALTHY and damagedCodes', () => {
  assert.deepEqual(HEALTHY, ['sangat_sehat', 'sehat']);
  assert.deepEqual(damagedCodes({ classes: [{ code: 'sehat', is_damaged: false }, { code: 'rusak', is_damaged: true }] }), ['rusak']);
});

test('admin label maps', () => {
  assert.deepEqual(Object.keys(USER_STATUS_LABEL), ['pending', 'active', 'suspended']);
  assert.equal(ROLE_LABEL.admin, 'Admin');
  assert.equal(Object.keys(AUDIT_ACTION_LABEL).length, 21);
  assert.ok(Object.values(AUDIT_ACTION_LABEL).every((v) => v));
});
