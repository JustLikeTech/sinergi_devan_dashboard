const KEY = 'sawahku_preauth';
const TTL_MS = 300_000;

export function savePreauth(data) {
  sessionStorage.setItem(KEY, JSON.stringify({ ...data, sent_at: Date.now() }));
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
  if (!data || typeof data !== 'object' || !(Date.now() - data.sent_at <= TTL_MS)) {
    clearPreauth();
    return null;
  }
  return data;
}
