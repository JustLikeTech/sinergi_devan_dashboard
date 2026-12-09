// Pure logic for Lupa / Atur Ulang Kata Sandi (no DOM, tested in Node).
export const RESET_KEY = 'sawahku_reset_identifier';
export const RESET_MASK_KEY = 'sawahku_reset_masked';

// One answer for every account: the backend never says whether the account exists or where the code went.
export const resetNext = (res) => ({ kind: 'maybe', message: res?.detail ?? '' });

export const resetStart = (search, storedIdentifier) => ({
  token: new URLSearchParams(search).get('token') ?? '',
  identifier: storedIdentifier ?? '',
});

export function resetPayload({ identifier, new_password, code, token }) {
  const base = { identifier: identifier.trim(), new_password };
  return token ? { ...base, token } : { ...base, code };
}
