import { pollDelay } from './batch-flow.js';

export const MAX_RETRIES = 3; // transient errors in a row before the poller gives up (ruling against R66 "stop on any error")
const FATAL = [401, 403, 404];

// Single-flight poller: one request in flight, one timer. fetch/onData/onError and the timer functions are injected.
// onError(err, {fatal, exhausted}) is called for every failure; fatal means polling stopped (resume() restarts it).
export function createPoller({ fetch, onData, onError, isHidden = () => false, isFinished = () => false,
  setTimer = setTimeout, clearTimer = clearTimeout, delay = pollDelay }) {
  let timer = null;
  let inflight = null;
  let queued = false;
  let stopped = false;
  let errors = 0;
  let seq = 0;

  const clear = () => { clearTimer(timer); timer = null; };
  const schedule = () => {
    clear();
    if (stopped || isHidden() || isFinished()) return;
    timer = setTimer(() => { timer = null; tick(); }, delay(errors));
  };

  async function run() {
    const mine = ++seq;
    try {
      const data = await fetch();
      if (mine !== seq) return;
      errors = 0;
      onData(data);
    } catch (err) {
      if (mine !== seq) return;
      errors += 1;
      const exhausted = !FATAL.includes(err.status) && errors > MAX_RETRIES;
      const fatal = FATAL.includes(err.status) || exhausted;
      if (fatal) stopped = true;
      onError(err, { fatal, exhausted });
    }
    if (queued && !stopped) { queued = false; return run(); }
    queued = false;
    schedule();
  }

  // fresh: the caller changed something server-side, so a request already in flight is not enough; queue exactly one follow-up.
  function tick({ fresh = false } = {}) {
    clear();
    if (inflight) {
      if (fresh) queued = true;
      return inflight;
    }
    inflight = run().finally(() => { inflight = null; });
    return inflight;
  }

  return {
    start: () => tick(),
    now: (opts) => tick(opts),
    resume() { stopped = false; errors = 0; return tick(); },
    stop() { stopped = true; seq += 1; clear(); },
    // call from visibilitychange: hidden lets the current request finish without rescheduling; visible polls at once
    visibility() { clear(); if (!isHidden() && !stopped && !isFinished()) tick(); },
  };
}
