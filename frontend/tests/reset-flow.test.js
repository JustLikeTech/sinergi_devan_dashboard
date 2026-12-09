import { test } from 'node:test';
import assert from 'node:assert/strict';
import { resetNext, resetStart, resetPayload, RESET_KEY } from '../public/js/lib/reset-flow.js';

test('maybe -> code form + admin hint', () => {
  const detail = 'Bila akun ditemukan ... Akun tanpa WhatsApp atau email: hubungi admin atau ketua kelompok tani.';
  const out = resetNext({ sent: 'maybe', detail });
  assert.deepEqual(out, { kind: 'maybe', message: detail });
  assert.ok(out.message.includes('hubungi admin'));
});

test('resetStart reads the token from the query and the identifier from storage', () => {
  assert.deepEqual(resetStart('?token=abc', 'budi'), { token: 'abc', identifier: 'budi' });
  assert.deepEqual(resetStart('', null), { token: '', identifier: '' });
  assert.equal(RESET_KEY, 'sawahku_reset_identifier');
});

test('resetPayload sends the token or the code, never both', () => {
  assert.deepEqual(resetPayload({ identifier: ' budi ', new_password: 'X', code: '123456', token: '' }),
    { identifier: 'budi', new_password: 'X', code: '123456' });
  assert.deepEqual(resetPayload({ identifier: 'budi', new_password: 'X', code: '123456', token: 'tok' }),
    { identifier: 'budi', new_password: 'X', token: 'tok' });
});
