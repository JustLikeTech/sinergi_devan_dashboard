// Accessibility preferences (R46): device copy in localStorage 'sawahku_prefs', account copy in users.preferences.
export const DEFAULT_PREFS = { text_scale: 100, high_contrast: false, cursor: 'normal', reduce_motion: false };

const SCALES = [100, 112, 125, 150]; // same set as the backend PreferencesIn
const CURSORS = ['normal', 'large', 'xlarge'];
const KEY = 'sawahku_prefs';

export function normalizePrefs(obj) {
  const o = obj && typeof obj === 'object' ? obj : {};
  return {
    text_scale: SCALES.includes(o.text_scale) ? o.text_scale : DEFAULT_PREFS.text_scale,
    high_contrast: typeof o.high_contrast === 'boolean' ? o.high_contrast : DEFAULT_PREFS.high_contrast,
    cursor: CURSORS.includes(o.cursor) ? o.cursor : DEFAULT_PREFS.cursor,
    reduce_motion: typeof o.reduce_motion === 'boolean' ? o.reduce_motion : DEFAULT_PREFS.reduce_motion,
  };
}

const isComplete = (s) => !!s && Object.keys(DEFAULT_PREFS).every((k) => k in s);

export function mergePrefs(server, local) {
  if (isComplete(server)) return { prefs: normalizePrefs(server), push: false };
  const prefs = normalizePrefs(local);
  return { prefs, push: JSON.stringify(prefs) !== JSON.stringify(DEFAULT_PREFS) };
}

export function loadPrefs() {
  try {
    return normalizePrefs(JSON.parse(localStorage.getItem(KEY)));
  } catch {
    return { ...DEFAULT_PREFS };
  }
}

export function savePrefs(p) {
  const prefs = normalizePrefs(p);
  try {
    localStorage.setItem(KEY, JSON.stringify(prefs));
  } catch { /* private mode: the page still applies them for this visit */ }
  if (typeof window !== 'undefined' && window.sawahkuApplyPrefs) window.sawahkuApplyPrefs(prefs);
}

export function applyMode(mode) {
  const m = mode === 'professional' ? 'professional' : 'amateur';
  if (typeof document !== 'undefined') document.documentElement.dataset.mode = m;
  try {
    localStorage.setItem('sawahku_mode', m);
  } catch { /* ignore */ }
}
