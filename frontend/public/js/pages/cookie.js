// Cookie page: status line and the switches form.
import { api, ApiError } from '../lib/api.js';
import { buildConsentSwitches, consentLabel, saveConsent } from '../lib/consent.js';
import { formatDateWib } from '../lib/format.js';
import { h, toast, setBusy } from '../lib/ui.js';

export const statusText = (c) => c?.choice
  ? `Pilihan Anda: ${consentLabel(c.choice)} · disimpan ${formatDateWib(c.date)}`
  : 'Pilihan Anda: belum memilih';

if (typeof document !== 'undefined') {
  const status = document.getElementById('consent-status');
  const slot = document.getElementById('consent-form');
  const render = (c) => {
    status.textContent = statusText(c);
    const sw = buildConsentSwitches(c ?? {});
    const save = h('button', { type: 'submit', class: 'btn' }, 'Simpan Preferensi');
    const form = h('form', { onsubmit: async (e) => {
      e.preventDefault();
      setBusy(save, true);
      try {
        await saveConsent('custom', sw.flags());
        toast('Pilihan cookie disimpan.');
      } catch (err) {
        toast(err instanceof ApiError ? err.detail : 'Pilihan cookie gagal disimpan. Coba lagi.', 'd');
      } finally { setBusy(save, false); }
    } }, sw.node, save);
    slot.replaceChildren(form);
  };
  document.addEventListener('sawahku:consent', (e) => render(e.detail));
  api('/api/consents/cookies').then(render, (err) => {
    status.textContent = err instanceof ApiError ? err.detail : 'Pilihan Anda tidak dapat dimuat.';
  });
}
