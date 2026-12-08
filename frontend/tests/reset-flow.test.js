import { test } from 'node:test';
import assert from 'node:assert/strict';
import { forgotOutcome, resetStart, resetPayload, RESET_KEY } from '../public/js/lib/reset-flow.js';

test('forgotOutcome maps the three answers', () => {
  assert.deepEqual(forgotOutcome({ sent: 'whatsapp', masked: '0812****90' }), { kind: 'code', masked: '0812****90' });
  const mail = forgotOutcome({ sent: 'email', masked: 'b***@x.id' });
  assert.equal(mail.kind, 'link');
  assert.equal(mail.message, 'Tautan untuk mengatur ulang kata sandi dikirim ke b***@x.id. Tautan berlaku 30 menit.');
  assert.deepEqual(forgotOutcome({ sent: null, detail: 'Hubungi admin' }), { kind: 'admin', message: 'Hubungi admin' });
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
