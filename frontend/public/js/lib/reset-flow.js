// Pure logic for Lupa / Atur Ulang Kata Sandi (no DOM, tested in Node).
export const RESET_KEY = 'sawahku_reset_identifier';
export const RESET_MASK_KEY = 'sawahku_reset_masked';

// Same answer shape for known and unknown users: the backend never says whether the account exists.
export function forgotOutcome(res) {
  if (res?.sent === 'whatsapp') return { kind: 'code', masked: res.masked ?? '' };
  if (res?.sent === 'email') {
    return { kind: 'link', message: `Tautan untuk mengatur ulang kata sandi dikirim ke ${res.masked}. Tautan berlaku 30 menit.` };
  }
  return { kind: 'admin', message: res?.detail ?? '' };
}

export const resetStart = (search, storedIdentifier) => ({
  token: new URLSearchParams(search).get('token') ?? '',
  identifier: storedIdentifier ?? '',
});

export function resetPayload({ identifier, new_password, code, token }) {
  const base = { identifier: identifier.trim(), new_password };
  return token ? { ...base, token } : { ...base, code };
}
