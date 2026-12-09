import { test } from 'node:test';
import assert from 'node:assert/strict';
import { pollDelay, doneCount, progressText, stageNote, summaryText } from '../public/js/lib/batch-flow.js';

test('pollDelay: 4 s, doubles per consecutive error, capped at 60 s', () => {
  assert.equal(pollDelay(0), 4000);
  assert.equal(pollDelay(1), 8000);
  assert.equal(pollDelay(2), 16000);
  assert.equal(pollDelay(10), 60000);
});

test('doneCount / progressText count finished photos', () => {
  const files = [{ analysis_status: 'completed' }, { analysis_status: 'completed_pct_only' }, { analysis_status: 'failed' }, { analysis_status: 'running' }, { analysis_status: null }];
  assert.equal(doneCount(files), 2);
  assert.equal(progressText(files), '2 dari 5 foto selesai');
});

test('stageNote names the stage once, with a finished message', () => {
  assert.equal(stageNote('inferensi'), 'Tahap sekarang: Inferensi Pix2Pix.');
  assert.equal(stageNote('selesai'), 'Pemrosesan batch selesai.');
});

test('summaryText follows the brief', () => {
  const s = { files: 3, total_mb: 12.5, coverage_ha: 1.25, estimated_seconds: 120 };
  assert.equal(summaryText(s), '3 file · 12,5 MB · cakupan 1,25 ha · perkiraan sekitar 2 menit');
});
