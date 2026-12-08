import { test } from 'node:test';
import assert from 'node:assert/strict';
import { fieldsFor, validateField, liveError, validateRegister, registerPayload, registerOutcome, takenField } from '../public/js/lib/register-flow.js';

const farmer = { user_type: 'petani', username: 'budi_01', full_name: 'Budi', password: 'Rahasia#123', age_confirmed: true };
const mitra = { user_type: 'mitra_industri', email: 'a@b.id', phone: '0812 3456 7890', company_name: 'PT Padi', full_name: 'Sari', password: 'Rahasia#123', age_confirmed: true };

test('fieldsFor shows username for farmers, contact fields for mitra', () => {
  assert.deepEqual(fieldsFor('petani'), ['username']);
  assert.deepEqual(fieldsFor('kelompok_tani'), ['username']);
  assert.deepEqual(fieldsFor('mitra_industri'), ['email', 'phone', 'company_name']);
});

test('validateField messages', () => {
  assert.match(validateField('username', 'Bu'), /Nama pengguna 3-20 karakter/);
  assert.equal(validateField('username', 'Budi_01'), null); // lower-cased on blur
  assert.equal(validateField('phone', '08123'), 'Nomor telepon tidak valid');
  assert.equal(validateField('phone', '0812 3456 7890'), null);
  assert.equal(validateField('full_name', '  '), 'Kolom wajib diisi');
  assert.equal(validateField('company_name', ''), 'Kolom wajib diisi');
  assert.equal(validateField('email', 'x', false), 'Alamat email tidak valid'); // validity flag from the input
  assert.equal(validateField('email', 'a@b.id', true), null);
});

test('validateRegister lists only visible fields, age last', () => {
  assert.deepEqual(validateRegister(farmer), []);
  assert.deepEqual(validateRegister(mitra, { email: true }), []);
  const errs = validateRegister({ ...farmer, username: '', full_name: '', password: 'abc', age_confirmed: false });
  assert.deepEqual(errs.map((e) => e.field), ['username', 'full_name', 'password', 'age_confirmed']);
  assert.equal(errs[3].detail, 'Anda harus menyatakan berusia 21 tahun atau lebih');
  assert.ok(!validateRegister({ ...mitra, username: '' }, { email: true }).some((e) => e.field === 'username'));
});

test('registerPayload sends only visible fields', () => {
  assert.deepEqual(registerPayload({ ...farmer, username: ' Budi_01 ', email: 'x@y.id' }), {
    user_type: 'petani', full_name: 'Budi', password: 'Rahasia#123', age_confirmed: true, username: 'budi_01' });
  assert.deepEqual(registerPayload({ ...mitra, username: 'zzz' }), {
    user_type: 'mitra_industri', full_name: 'Sari', password: 'Rahasia#123', age_confirmed: true,
    email: 'a@b.id', phone: '0812 3456 7890', company_name: 'PT Padi' });
});

test('registerOutcome and takenField', () => {
  assert.deepEqual(registerOutcome({ access_token: 'x' }), { kind: 'done' });
  assert.deepEqual(registerOutcome({ pre_auth_token: 't', masked_phone: '+62 8** 7890', email: 'a@b.id' }),
    { kind: 'verify', preauth: { token: 't', purpose: 'verify_phone', masked_phone: '+62 8** 7890', email: 'a@b.id', just_registered: true } });
  assert.equal(takenField({ code: 'username_taken' }), 'username');
  assert.equal(takenField({ code: 'email_taken' }), 'email');
  assert.equal(takenField({ code: 'phone_taken' }), 'phone');
  assert.equal(takenField({ code: 'conflict' }), null);
});

test('liveError: blur validates empty required fields, typing never nags an untouched field', () => {
  assert.equal(liveError('full_name', '', true, { touched: false, blur: true }), 'Kolom wajib diisi');
  assert.match(liveError('username', '', true, { touched: false, blur: true }), /Nama pengguna/);
  assert.equal(liveError('full_name', '', true, { touched: false, blur: false }), undefined);
  assert.equal(liveError('full_name', '', true, { touched: true, blur: false }), 'Kolom wajib diisi'); // cleared after touch
  assert.equal(liveError('full_name', 'Budi', true, { touched: true, blur: true }), null);
  assert.equal(liveError('full_name', 'Budi', true, { touched: true, blur: false, invalid: true }), null); // error clears
  assert.equal(liveError('password', 'abc', true, { touched: true, blur: false, invalid: true }), 'Kata sandi belum memenuhi semua syarat');
});
