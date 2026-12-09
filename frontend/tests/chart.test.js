import { test } from 'node:test';
import assert from 'node:assert/strict';
import { chartPath } from '../public/js/components/chart.js';
import { pageCount } from '../public/js/components/pager.js';

const box = { w: 100, h: 50, min: 0, max: 1 };

test('chartPath', () => {
  assert.equal(chartPath([0, 0.5, 1], box), 'M0,50 L50,25 L100,0');
  assert.equal(chartPath([0, null, 1], box), 'M0,50 M100,0');
  assert.equal(chartPath([0.5], box), 'M0,25');
  assert.equal(chartPath([null, null], box), '');
});

test('pageCount', () => {
  assert.equal(pageCount(0, 20), 1);
  assert.equal(pageCount(41, 20), 3);
});

test('pagerState', async () => {
  const { pagerState } = await import('../public/js/components/pager.js');
  assert.deepEqual(pagerState(1, 41, 20), { prevDisabled: true, nextDisabled: false, label: 'Halaman 1 dari 3' });
  assert.equal(pagerState(2, 41, 20).prevDisabled, false);
  assert.equal(pagerState(2, 41, 20).nextDisabled, false);
  assert.equal(pagerState(3, 41, 20).nextDisabled, true);
  assert.equal(pagerState(1, 0, 20).nextDisabled, true);
});
