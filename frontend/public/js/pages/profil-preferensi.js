// Profil > Preferensi & Tampilan: device + account accessibility prefs applied live; mode shares users.ui_mode (R45).
import { api } from '../lib/api.js';
import { DEFAULT_PREFS, loadPrefs, normalizePrefs, savePrefs } from '../lib/prefs.js';
import { setMode } from '../shell.js';
import { toast } from '../lib/ui.js';

export function init(panel) {
  const form = panel.querySelector('#prefs-form');
  const status = panel.querySelector('#prefs-status');
  const mode = () => document.documentElement.dataset.mode;

  const fill = (p) => {
    form.elements.text_scale.value = String(p.text_scale);
    form.elements.cursor.value = p.cursor;
    form.elements.high_contrast.checked = p.high_contrast;
    form.elements.reduce_motion.checked = p.reduce_motion;
  };
  const syncMode = () => { form.elements.ui_mode.value = mode(); };
  fill(loadPrefs());
  syncMode();
  document.addEventListener('sawahku:mode', syncMode); // top-bar toggle or a failed save changes it

  // One PUT at a time, newest value last: overlapping requests could finish out of order and leave the account on an older value.
  let sending = false;
  let latest = null;
  async function flush() {
    if (sending) return;
    sending = true;
    while (latest) {
      const prefs = latest;
      latest = null;
      try {
        await api('/api/me/preferences', { method: 'PUT', json: prefs });
        if (!latest) status.textContent = 'Pengaturan tersimpan.';
      } catch {
        toast('Tersimpan di perangkat ini, belum tersimpan ke akun.', 'w');
      }
    }
    sending = false;
  }
  function apply(raw) {
    latest = normalizePrefs(raw);
    savePrefs(latest);
    status.textContent = '';
    return flush();
  }

  form.addEventListener('change', (e) => {
    if (e.target.name === 'ui_mode') { setMode(e.target.value); return; }
    apply({
      text_scale: Number(form.elements.text_scale.value), cursor: form.elements.cursor.value,
      high_contrast: form.elements.high_contrast.checked, reduce_motion: form.elements.reduce_motion.checked,
    });
  });
  form.addEventListener('submit', (e) => e.preventDefault());
  panel.querySelector('#prefs-reset').addEventListener('click', () => { fill(DEFAULT_PREFS); apply(DEFAULT_PREFS); }); // mode stays
}
