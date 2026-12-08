import { test } from 'node:test';
import assert from 'node:assert/strict';
import { verifyToast } from '../public/js/pages/public.js';

test('verifyToast maps email_verified to a message and kind', () => {
  assert.deepEqual(verifyToast('?email_verified=1'), { message: 'Email berhasil diverifikasi.', kind: 'ok' });
  assert.deepEqual(verifyToast('?email_verified=0'), { message: 'Tautan verifikasi tidak valid atau sudah kedaluwarsa.', kind: 'd' });
  assert.equal(verifyToast('?email_verified=2'), null);
  assert.equal(verifyToast(''), null);
});
