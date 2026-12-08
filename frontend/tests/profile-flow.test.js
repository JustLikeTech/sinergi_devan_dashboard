import { test } from 'node:test';
import assert from 'node:assert/strict';
import {
  formValues, profileDiff, roleProblem, checkAvatarFile, contactRows, contactDone, AVATAR_MAX_BYTES,
} from '../public/js/lib/profile-flow.js';
import { tabFromHash } from '../public/js/components/tabs.js';

const base = {
  full_name: 'Sari Dewi', username: 'sari', nickname: null, domicile: 'Jember', bio: null, user_type: 'petani',
  company_name: null, email: null, email_verified: false, phone_verified: false, masked_phone: null,
};

test('formValues turns null into empty strings', () => {
  assert.deepEqual(formValues(base), {
    full_name: 'Sari Dewi', username: 'sari', nickname: '', domicile: 'Jember', bio: '', user_type: 'petani', company_name: '',
  });
});

test('profileDiff sends only changed keys, empty optional text as null', () => {
  const v = formValues(base);
  assert.deepEqual(profileDiff(base, v), {});
  assert.deepEqual(profileDiff(base, { ...v, nickname: ' Sari ', domicile: '' }), { nickname: 'Sari', domicile: null });
  assert.deepEqual(profileDiff(base, { ...v, username: ' SARI ' }), {});
  assert.deepEqual(profileDiff(base, { ...v, username: 'Sari_2' }), { username: 'sari_2' });
});

test('profileDiff drops company_name unless the role is Mitra Industri', () => {
  const v = { ...formValues(base), company_name: 'PT Padi' };
  assert.deepEqual(profileDiff(base, v), {});
  assert.deepEqual(profileDiff(base, { ...v, user_type: 'mitra_industri' }), { user_type: 'mitra_industri', company_name: 'PT Padi' });
});

test('roleProblem blocks a switch to Mitra without verified contact or company', () => {
  const mitra = { ...formValues(base), user_type: 'mitra_industri', company_name: 'PT Padi' };
  assert.equal(roleProblem(base, mitra), 'needs_contact');
  assert.equal(roleProblem({ ...base, email_verified: true }, mitra), 'needs_contact');
  const ok = { ...base, email_verified: true, phone_verified: true };
  assert.equal(roleProblem(ok, mitra), null);
  assert.equal(roleProblem(ok, { ...mitra, company_name: '  ' }), 'company_required');
  assert.equal(roleProblem(base, formValues(base)), null);
  // already Mitra: unrelated edits are not blocked
  assert.equal(roleProblem({ ...base, user_type: 'mitra_industri', company_name: 'X' }, { ...mitra, company_name: 'X' }), null);
});

test('checkAvatarFile enforces type and size with the backend messages', () => {
  assert.equal(checkAvatarFile({ type: 'image/png', size: 100 }), null);
  assert.equal(checkAvatarFile({ type: 'image/webp', size: AVATAR_MAX_BYTES }), null);
  assert.equal(checkAvatarFile({ type: '', name: 'Foto.JPG', size: 100 }), null);
  assert.equal(checkAvatarFile({ type: '', name: 'x.gif', size: 100 }), 'Foto harus berformat JPG, PNG, atau WebP');
  assert.equal(checkAvatarFile({ type: 'image/gif', size: 100 }), 'Foto harus berformat JPG, PNG, atau WebP');
  assert.equal(checkAvatarFile({ type: 'image/jpeg', size: AVATAR_MAX_BYTES + 1 }), 'Ukuran foto maksimal 2 MB');
});

test('contactRows describe email and WhatsApp state', () => {
  const rows = contactRows({ ...base, email: 'a@b.id', email_verified: false, masked_phone: '+62 8** 1234', phone_verified: true });
  assert.deepEqual(rows.map((r) => [r.kind, r.label, r.value, r.verified, r.action]), [
    ['email', 'Email', 'a@b.id', false, 'verify'],
    ['phone', 'WhatsApp', '+62 8** 1234', true, 'change'],
  ]);
  const empty = contactRows(base);
  assert.deepEqual(empty.map((r) => [r.value, r.action]), [['Belum diisi', 'add'], ['Belum diisi', 'add']]);
});

test('contactDone toast text', () => {
  assert.equal(contactDone('email'), 'Email terverifikasi.');
  assert.equal(contactDone('phone'), 'Nomor WhatsApp terverifikasi.');
});

test('tabFromHash picks a known tab or the first', () => {
  const ids = ['profil-publik', 'keamanan', 'preferensi'];
  assert.equal(tabFromHash('#keamanan', ids), 'keamanan');
  assert.equal(tabFromHash('#nada', ids), 'profil-publik');
  assert.equal(tabFromHash('', ids), 'profil-publik');
});

test('passwordMismatch compares new and confirm', async () => {
  const { passwordMismatch, PASSWORD_MISMATCH } = await import('../public/js/lib/profile-flow.js');
  assert.equal(passwordMismatch('Abc#1234', 'Abc#1234'), null);
  assert.equal(passwordMismatch('Abc#1234', 'Abc#12345'), PASSWORD_MISMATCH);
  assert.equal(PASSWORD_MISMATCH, 'Kata sandi baru tidak sama. Ketik ulang di kedua kolom.');
});
