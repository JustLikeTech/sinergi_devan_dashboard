import { test } from 'node:test';
import assert from 'node:assert/strict';
import { USERNAME_RE, normalizePhone, passwordRules, passwordStrength, parseCode, safeNext } from '../public/js/lib/validate.js';

test('USERNAME_RE', () => {
  for (const ok of ['budi_01', 'pak.tris']) assert.ok(USERNAME_RE.test(ok), ok);
  for (const bad of ['Bu', 'budi!', 'a'.repeat(21)]) assert.ok(!USERNAME_RE.test(bad), bad);
});

test('normalizePhone', () => {
  for (const ok of ['0812-3456-7890', '+62 812 3456 7890', '6281234567890']) assert.equal(normalizePhone(ok), '+6281234567890');
  for (const bad of ['08123', '+6208123456789', 'abc']) assert.equal(normalizePhone(bad), null);
});

test('passwordRules and strength', () => {
  assert.deepEqual(passwordRules('Rahasia#123'), { length: true, upper: true, lower: true, digit: true, symbol: true });
  assert.deepEqual(passwordRules('abc'), { length: false, upper: false, lower: true, digit: false, symbol: false });
  assert.equal(passwordStrength('abc'), 'lemah');
  assert.equal(passwordStrength('rahasia#12345'), 'lemah');
  assert.equal(passwordStrength('Rahasia#123'), 'sedang');
  assert.equal(passwordStrength('Rahasia#12345'), 'kuat');
});

test('parseCode', () => {
  for (const ok of ['123456', ' 123 456 ', '123-456']) assert.equal(parseCode(ok), '123456');
  for (const bad of ['12345', '12a456', '1234567']) assert.equal(parseCode(bad), null);
});

test('safeNext accepts /admin paths only when well formed', () => {
  assert.equal(safeNext('/admin/users?role=admin'), '/admin/users?role=admin');
  assert.equal(safeNext('/admin/users/5'), '/admin/users/5');
  for (const bad of ['/adminx', '/admin/../app', '//evil.example/admin/']) assert.equal(safeNext(bad), '/app/dasbor', bad);
});

test('safeNext rejects external and non-app targets', () => {
  assert.equal(safeNext('/app/profil#keamanan'), '/app/profil#keamanan');
  assert.equal(safeNext('/app/lahan?x=1'), '/app/lahan?x=1');
  for (const bad of [null, '', '//evil.example', 'https://evil.example', '/\\evil', '/app/../auth/login', '/auth/login', '/app', '/app/'])
    assert.equal(safeNext(bad), '/app/dasbor', String(bad));
});
