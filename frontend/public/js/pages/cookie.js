// Cookie page: status line and the switches form.
import { api } from '../lib/api.js';
import { buildConsentSwitches, consentLabel, saveConsent } from '../lib/consent.js';
import { formatDateWib } from '../lib/format.js';
import { h, toast, setBusy, isBusy, apiErrorText } from '../lib/ui.js';

export const statusText = (c) => c?.choice
  ? `Pilihan Anda: ${consentLabel(c.choice)} · disimpan ${formatDateWib(c.date)}`
  : 'Pilihan Anda: belum memilih';

if (typeof document !== 'undefined') {
  const status = document.getElementById('consent-status');
  const slot = document.getElementById('consent-form');
  let refocus = false; // the re-render after a save replaces the button that had focus
  const render = (c) => {
    const had = refocus || slot.contains(document.activeElement);
    refocus = false;
    status.textContent = statusText(c);
    const sw = buildConsentSwitches(c ?? {});
    const save = h('button', { type: 'submit', class: 'btn' }, 'Simpan Preferensi');
    const form = h('form', { onsubmit: async (e) => {
      e.preventDefault();
      if (isBusy(save)) return;
      refocus = true;
      setBusy(save, true);
      try {
        await saveConsent('custom', sw.flags());
        toast('Pilihan cookie disimpan.');
      } catch (err) {
        toast(apiErrorText(err), 'd');
      } finally { refocus = false; setBusy(save, false); save.focus(); }
    } }, sw.node, save);
    slot.replaceChildren(form);
    if (had) save.focus();
  };
  document.addEventListener('sawahku:consent', (e) => render(e.detail));
  api('/api/consents/cookies').then(render, (err) => {
    status.textContent = apiErrorText(err);
  });
}
