// Pure logic of the Registrasi Akun page (no DOM, tested in Node).
import { USERNAME_RE, normalizePhone, passwordRules } from './validate.js';

const REQUIRED = 'Kolom wajib diisi';
const MSG = {
  username: 'Nama pengguna 3-20 karakter: huruf kecil, angka, titik, atau garis bawah',
  phone: 'Nomor telepon tidak valid',
  email: 'Alamat email tidak valid',
  password: 'Kata sandi belum memenuhi semua syarat',
  age_confirmed: 'Anda harus menyatakan berusia 21 tahun atau lebih',
};

export const fieldsFor = (userType) => (userType === 'mitra_industri' ? ['email', 'phone', 'company_name'] : ['username']);

// emailValid: the input's own validity (input.validity.valid), because type=email rules live in the browser.
export function validateField(name, value, emailValid = true) {
  const v = String(value ?? '').trim();
  if (name === 'full_name' || name === 'company_name') return v ? null : REQUIRED;
  if (name === 'username') return USERNAME_RE.test(v.toLowerCase()) ? null : MSG.username;
  if (name === 'phone') return normalizePhone(v) ? null : MSG.phone;
  if (name === 'email') return v && emailValid ? null : MSG.email;
  if (name === 'password') return Object.values(passwordRules(String(value ?? ''))).every(Boolean) ? null : MSG.password;
  return null;
}

// Message to show while typing/leaving a field; undefined = leave the field alone (never touched, or a clean field while typing).
export function liveError(name, value, emailValid, { touched, blur, invalid }) {
  if (!touched && !blur) return undefined;
  const msg = validateField(name, value, emailValid);
  if (!blur && !msg && !invalid) return undefined;
  return msg;
}

export function validateRegister(v, validity = {}) {
  const names = [...fieldsFor(v.user_type), 'full_name', 'password'];
  const errors = [];
  for (const name of names) {
    const detail = validateField(name, v[name], validity[name] ?? true);
    if (detail) errors.push({ field: name, detail });
  }
  if (!v.age_confirmed) errors.push({ field: 'age_confirmed', detail: MSG.age_confirmed });
  return errors;
}

export function registerPayload(v) {
  const body = { user_type: v.user_type, full_name: v.full_name.trim(), password: v.password, age_confirmed: v.age_confirmed === true };
  for (const name of fieldsFor(v.user_type)) {
    const s = String(v[name] ?? '').trim();
    body[name] = name === 'username' ? s.toLowerCase() : s;
  }
  return body;
}

export function registerOutcome(res) {
  if (res?.pre_auth_token) {
    return { kind: 'verify', preauth: { token: res.pre_auth_token, purpose: 'verify_phone', masked_phone: res.masked_phone, email: res.email, just_registered: true } };
  }
  return { kind: 'done' };
}

export const takenField = (err) => ({ username_taken: 'username', email_taken: 'email', phone_taken: 'phone' })[err?.code] ?? null;
