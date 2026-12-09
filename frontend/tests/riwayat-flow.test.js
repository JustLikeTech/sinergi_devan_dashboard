import test from 'node:test';
import assert from 'node:assert/strict';
import { areaText, listQuery, badgeClass, statusText } from '../public/js/lib/riwayat-flow.js';

test('areaText: Hanya % only for completed_pct_only', () => {
  assert.equal(areaText({ status: 'completed_pct_only', total_area_ha: null }), 'Hanya %');
  for (const status of ['queued', 'running', 'failed', 'completed']) assert.equal(areaText({ status, total_area_ha: null }), '–');
  assert.equal(areaText({ status: 'completed', total_area_ha: 1.25 }), '1,25 ha');
});

test('listQuery drops empty filters', () => {
  assert.equal(listQuery({ field_id: '', status: '' }, 1, 20), '?page=1&limit=20');
  assert.equal(listQuery({ field_id: '7', status: 'failed' }, 2, 20), '?page=2&limit=20&field_id=7&status=failed');
});

test('badge and status fallbacks', () => {
  assert.equal(badgeClass('queued'), 'badge');
  assert.equal(badgeClass('failed'), 'badge no');
  assert.equal(statusText('zzz'), 'Status tidak dikenal');
});
