import { test } from 'node:test';
import assert from 'node:assert/strict';
import { savePreauth, loadPreauth, clearPreauth, patchPreauth } from '../public/js/lib/preauth.js';

const mem = () => {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: (k) => m.delete(k), m };
};

test('preauth round trip, expiry, corrupt', () => {
  const s = (globalThis.sessionStorage = mem());
  const realNow = Date.now;
  const t0 = 1_000_000;
  Date.now = () => t0;
  try {
    savePreauth({ token: 'tok', purpose: 'login', masked_phone: '0812 •••• 7890' });
    assert.deepEqual(loadPreauth(), { token: 'tok', purpose: 'login', masked_phone: '0812 •••• 7890', issued_at: t0, sent_at: t0 });
    Date.now = () => t0 + 300_000;
    assert.ok(loadPreauth());
    Date.now = () => t0 + 300_001;
    assert.equal(loadPreauth(), null);
    assert.equal(s.m.size, 0);
    s.setItem('sawahku_preauth', '{bad');
    assert.equal(loadPreauth(), null);
    assert.equal(s.m.size, 0);
    savePreauth({ token: 'x' });
    clearPreauth();
    assert.equal(loadPreauth(), null);
  } finally {
    Date.now = realNow;
  }
});

test('patchPreauth keeps sent_at', () => {
  globalThis.sessionStorage = mem();
  const realNow = Date.now;
  Date.now = () => 5000;
  try {
    savePreauth({ token: 't', just_registered: true });
    Date.now = () => 9000;
    patchPreauth({ just_registered: false });
    assert.deepEqual(loadPreauth(), { token: 't', just_registered: false, issued_at: 5000, sent_at: 5000 });
  } finally { Date.now = realNow; }
});

test('ttl counts from issued_at', () => {
  globalThis.sessionStorage = mem();
  const realNow = Date.now;
  const t0 = 1_000_000;
  Date.now = () => t0;
  try {
    savePreauth({ token: 't' });
    patchPreauth({ sent_at: t0 + 200_000 }); // resend
    Date.now = () => t0 + 301_000;
    assert.equal(loadPreauth(), null);
  } finally { Date.now = realNow; }
});
