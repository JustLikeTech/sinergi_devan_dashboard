// Pure logic for the Masuk and Verifikasi Kode pages (no DOM, tested in Node).
export const RESEND_MS = 60_000;

export const secondsUntil = (endMs, now) => Math.max(0, Math.ceil((endMs - now) / 1000));

export const loginOutcome = (res) => (res && res.pre_auth_token ? 'verify' : 'done');

export function loginFailure(err) {
  if (err?.code === 'account_locked') return { kind: 'locked', seconds: err.retryAfter ?? 0 };
  if (err?.code === 'account_pending') {
    return { kind: 'pending', token: err.body?.pre_auth_token, masked_phone: err.body?.masked_phone };
  }
  return { kind: 'other' };
}

export function verifyView(p) {
  if (!p) return null;
  const login = p.purpose === 'login';
  return {
    login,
    sentTo: p.masked_phone ? `Kode dikirim ke WhatsApp ${p.masked_phone}` : 'Kode dikirim ke WhatsApp Anda',
    who: login ? [p.full_name, p.email].filter(Boolean).join(' · ') : '',
  };
}

export function verifyRequest(p, code, trustDevice) {
  return p.purpose === 'login'
    ? { path: '/api/auth/login/verify', json: { code, trust_device: trustDevice }, token: p.token }
    : { path: '/api/auth/verify-phone', json: { code }, token: p.token };
}

// Digits of a pasted or autofilled string; letters, spaces and dashes are dropped.
export const otpDigits = (text) => String(text).replace(/\D/g, '').slice(0, 6);

// Attributes of OTP box i (0-5). Box 0 takes a whole autofilled code, so it allows 6 characters.
export const otpBoxAttrs = (i) => ({
  type: 'text',
  inputmode: 'numeric',
  maxlength: i === 0 ? 6 : 1,
  pattern: '[0-9]',
  class: 'otp-box',
  'aria-label': `Angka ke-${i + 1} dari 6`,
  autocomplete: i === 0 ? 'one-time-code' : 'off',
});
