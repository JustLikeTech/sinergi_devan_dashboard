import { test } from 'node:test';
import assert from 'node:assert/strict';
import { parseConsentCookie, consentLabel } from '../public/js/lib/consent.js';

const FULL = { functional: false, analytics: false, marketing: false, choice: 'reject_non_essential', version: '2026-12-07', date: '2026-12-08T01:02:03+00:00' };

test('parseConsentCookie handles Starlette-quoted value', () => {
  const quoted = 'x=1; sawahku_consent="{\\"functional\\":false\\054\\"analytics\\":false\\054\\"marketing\\":false\\054\\"choice\\":\\"reject_non_essential\\"\\054\\"version\\":\\"2026-12-07\\"\\054\\"date\\":\\"2026-12-08T01:02:03+00:00\\"}"';
  assert.deepEqual(parseConsentCookie(quoted), FULL);
});

test('parseConsentCookie accepts plain JSON and rejects invalid input', () => {
  assert.deepEqual(parseConsentCookie('sawahku_consent=' + JSON.stringify(FULL)), FULL);
  const bad = (o) => parseConsentCookie('sawahku_consent=' + JSON.stringify(o));
  assert.equal(parseConsentCookie(''), null);
  assert.equal(parseConsentCookie('a=1'), null);
  assert.equal(parseConsentCookie('sawahku_consent={oops'), null);
  assert.equal(bad({ ...FULL, choice: 'maybe' }), null);
  assert.equal(bad({ ...FULL, analytics: 'ya' }), null);
  assert.equal(bad({ ...FULL, version: undefined }), null);
  assert.equal(bad({ ...FULL, version: 'x'.repeat(1030) }), null);
});

test('consentLabel', () => {
  assert.equal(consentLabel('accept_all'), 'Terima Semua');
  assert.equal(consentLabel('reject_non_essential'), 'Tolak Non-Esensial');
  assert.equal(consentLabel('custom'), 'Pilihan sendiri');
});
