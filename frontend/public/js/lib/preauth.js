const KEY = 'sawahku_preauth';
const TTL_MS = 300_000;

export function savePreauth(data) {
  sessionStorage.setItem(KEY, JSON.stringify({ ...data, issued_at: Date.now(), sent_at: Date.now() }));
}

// Updates stored fields; issued_at (the code TTL start) never moves, a resend only patches sent_at.
export function patchPreauth(patch) {
  const p = loadPreauth();
  if (p) sessionStorage.setItem(KEY, JSON.stringify({ ...p, ...patch }));
}

export function clearPreauth() {
  sessionStorage.removeItem(KEY);
}

export function loadPreauth() {
  let data = null;
  try {
    data = JSON.parse(sessionStorage.getItem(KEY));
  } catch {
    data = null;
  }
  if (!data || typeof data !== 'object' || !(Date.now() - (data.issued_at ?? data.sent_at) <= TTL_MS)) {
    clearPreauth();
    return null;
  }
  return data;
}
