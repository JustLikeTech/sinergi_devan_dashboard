import { test } from 'node:test';
import assert from 'node:assert/strict';
import { createPoller } from '../public/js/lib/poller.js';

function rig(over = {}) {
  const r = { calls: 0, max: 0, active: 0, data: [], errs: [], timers: [], hidden: false, finished: false, results: [] };
  r.fetch = async () => {
    r.calls += 1; r.active += 1; r.max = Math.max(r.max, r.active);
    await Promise.resolve();
    r.active -= 1;
    const next = r.results.shift();
    if (next instanceof Error) throw next;
    return next ?? { n: r.calls };
  };
  r.poller = createPoller({
    fetch: r.fetch, onData: (d) => r.data.push(d), onError: (e, o) => r.errs.push([e.status, o.fatal, o.exhausted]),
    isHidden: () => r.hidden, isFinished: () => r.finished,
    setTimer: (fn, ms) => { const t = { fn, ms, live: true }; r.timers.push(t); return t; },
    clearTimer: (t) => { if (t) t.live = false; },
    ...over,
  });
  r.live = () => r.timers.filter((t) => t.live);
  r.fire = async () => { const t = r.live().at(-1); t.live = false; t.fn(); await new Promise((res) => setTimeout(res, 0)); };
  return r;
}
const err = (status) => Object.assign(new Error('x'), { status });
const flush = () => new Promise((res) => setTimeout(res, 0));

test('schedules the next poll only after the request resolved, one timer at a time', async () => {
  const r = rig();
  const p = r.poller.start();
  assert.equal(r.live().length, 0);
  await p;
  assert.equal(r.live().length, 1);
  assert.equal(r.live()[0].ms, 4000);
});

test('overlapping triggers reuse the in-flight request', async () => {
  const r = rig();
  const a = r.poller.start();
  const b = r.poller.now();
  r.poller.visibility();
  await Promise.all([a, b]);
  assert.equal(r.calls, 1);
  assert.equal(r.max, 1);
});

test('fresh trigger during a request queues exactly one follow-up', async () => {
  const r = rig();
  const a = r.poller.start();
  r.poller.now({ fresh: true });
  r.poller.now({ fresh: true });
  await a;
  assert.equal(r.calls, 2);
  assert.equal(r.max, 1);
  assert.equal(r.live().length, 1);
});

test('401, 403 and 404 stop at once; resume restarts', async () => {
  for (const s of [401, 403, 404]) {
    const r = rig();
    r.results = [err(s)];
    await r.poller.start();
    assert.deepEqual(r.errs, [[s, true, false]]);
    assert.equal(r.live().length, 0);
  }
  const r = rig();
  r.results = [err(401)];
  await r.poller.start();
  await r.poller.resume();
  assert.equal(r.data.length, 1);
  assert.equal(r.live().length, 1);
});

test('transient errors back off, give up after 3 in a row, then resume', async () => {
  const r = rig();
  r.results = [err(0), err(500), err(0), err(0)];
  await r.poller.start();
  assert.equal(r.live()[0].ms, 8000);
  await r.fire();
  assert.equal(r.live().at(-1).ms, 16000);
  await r.fire();
  assert.equal(r.live().at(-1).ms, 32000);
  await r.fire();
  assert.deepEqual(r.errs.at(-1), [0, true, true]);
  assert.equal(r.live().length, 0);
  await r.poller.resume();
  assert.equal(r.data.length, 1);
  assert.equal(r.live()[0].ms, 4000);
});

test('a success resets the error count', async () => {
  const r = rig();
  r.results = [err(0), { ok: 1 }];
  await r.poller.start();
  await r.fire();
  assert.equal(r.live().at(-1).ms, 4000);
});

test('pauses while hidden and polls at once when visible again', async () => {
  const r = rig();
  await r.poller.start();
  r.hidden = true;
  r.poller.visibility();
  assert.equal(r.live().length, 0);
  r.hidden = false;
  r.poller.visibility();
  await flush();
  assert.equal(r.calls, 2);
  assert.equal(r.live().length, 1);
});

test('hiding during a request does not reschedule; finished batch does not poll again', async () => {
  const r = rig();
  const p = r.poller.start();
  r.hidden = true;
  await p;
  assert.equal(r.live().length, 0);
  r.hidden = false;
  r.finished = true;
  await r.poller.now();
  assert.equal(r.live().length, 0);
});

test('stop drops a response that arrives later', async () => {
  const r = rig();
  const p = r.poller.start();
  r.poller.stop();
  await p;
  assert.equal(r.data.length, 0);
  assert.equal(r.live().length, 0);
});
