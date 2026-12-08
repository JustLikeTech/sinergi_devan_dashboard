import { test } from 'node:test';
import assert from 'node:assert/strict';
import { ApiError } from '../public/js/lib/api.js';
import {
  secondsUntil, loginOutcome, loginFailure, verifyView, verifyRequest, otpDigits, otpBoxAttrs, RESEND_MS,
} from '../public/js/lib/auth-flow.js';
import { apiErrorText } from '../public/js/lib/ui.js';

test('secondsUntil rounds up and never goes below 0', () => {
  assert.equal(secondsUntil(10_000, 0), 10);
  assert.equal(secondsUntil(10_000, 9_001), 1);
  assert.equal(secondsUntil(10_000, 10_000), 0);
  assert.equal(secondsUntil(10_000, 20_000), 0);
  assert.equal(RESEND_MS, 60_000);
});

test('loginOutcome', () => {
  assert.equal(loginOutcome({ pre_auth_token: 'x' }), 'verify');
  assert.equal(loginOutcome({ access_token: 'y' }), 'done');
  assert.equal(loginOutcome(null), 'done');
});

test('loginFailure maps locked, pending and other', () => {
  assert.deepEqual(loginFailure(new ApiError(423, 'account_locked', 'x', { retryAfter: 90 })), { kind: 'locked', seconds: 90 });
  assert.deepEqual(loginFailure(new ApiError(423, 'account_locked', 'x')), { kind: 'locked', seconds: 0 });
  const body = { pre_auth_token: 't', masked_phone: '+62 8** 1234' };
  assert.deepEqual(loginFailure(new ApiError(403, 'account_pending', 'x', { body })),
    { kind: 'pending', token: 't', masked_phone: '+62 8** 1234' });
  assert.deepEqual(loginFailure(new ApiError(401, 'invalid_credentials', 'x')), { kind: 'other' });
  assert.deepEqual(loginFailure(new Error('boom')), { kind: 'other' });
});

test('verifyView', () => {
  assert.equal(verifyView(null), null);
  const v = verifyView({ purpose: 'login', masked_phone: '+62 8** 1234', full_name: 'Sari', email: 'a@b.id' });
  assert.deepEqual(v, { login: true, sentTo: 'Kode dikirim ke WhatsApp +62 8** 1234', who: 'Sari · a@b.id' });
  const p = verifyView({ purpose: 'verify_phone', masked_phone: '+62 8** 1234', full_name: 'Sari' });
  assert.equal(verifyView({ purpose: 'login' }).sentTo, 'Kode dikirim ke WhatsApp Anda');
  assert.deepEqual(p, { login: false, sentTo: 'Kode dikirim ke WhatsApp +62 8** 1234', who: '' });
});

test('verifyRequest picks endpoint and body', () => {
  assert.deepEqual(verifyRequest({ purpose: 'login', token: 't' }, '123456', true),
    { path: '/api/auth/login/verify', json: { code: '123456', trust_device: true }, token: 't' });
  assert.deepEqual(verifyRequest({ purpose: 'verify_phone', token: 't' }, '123456', true),
    { path: '/api/auth/verify-phone', json: { code: '123456' }, token: 't' });
});

test('otpDigits strips non-digits and caps at 6', () => {
  assert.equal(otpDigits('123 456'), '123456');
  assert.equal(otpDigits('123-456'), '123456');
  assert.equal(otpDigits('ab1c2'), '12');
  assert.equal(otpDigits('12345678'), '123456');
  assert.equal(otpDigits('abc'), '');
});

test('apiErrorText: ApiError detail, anything else the generic server message', () => {
  assert.equal(apiErrorText(new ApiError(400, 'code_invalid', 'Kode salah')), 'Kode salah');
  assert.match(apiErrorText(new TypeError('x')), /^Terjadi kesalahan pada server/);
});

test('otpBoxAttrs pins the box attributes', () => {
  for (let i = 0; i < 6; i++) {
    const a = otpBoxAttrs(i);
    assert.equal(a.class, 'otp-box');
    assert.equal(a.pattern, '[0-9]');
    assert.equal(a.inputmode, 'numeric');
    assert.equal(a.type, 'text');
    assert.equal(a.maxlength, i === 0 ? 6 : 1);
    assert.equal(a.autocomplete, i === 0 ? 'one-time-code' : 'off');
    assert.equal(a['aria-label'], `Angka ke-${i + 1} dari 6`);
  }
});
