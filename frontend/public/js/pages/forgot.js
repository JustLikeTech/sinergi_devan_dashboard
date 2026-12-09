// Lupa Kata Sandi: ask for a WhatsApp code or an email link; the answer never reveals whether the account exists.
import '../lib/consent.js';
import { api } from '../lib/api.js';
import { forgotOutcome, RESET_KEY, RESET_MASK_KEY } from '../lib/reset-flow.js';
import { showFieldErrors, showAlert, showApiError, setBusy, isBusy } from '../lib/ui.js';

if (typeof document !== 'undefined') {
  const form = document.getElementById('forgot-form');
  const alertEl = form.querySelector('[data-form-alert]');
  const submit = document.getElementById('submit');

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (isBusy(submit)) return;
    alertEl.hidden = true;
    sessionStorage.removeItem(RESET_KEY); // a new attempt must not leave an older identifier behind
    sessionStorage.removeItem(RESET_MASK_KEY);
    const identifier = form.identifier.value.trim();
    if (!identifier) {
      showFieldErrors(form, [{ field: 'identifier', detail: 'Kolom wajib diisi' }]);
      return;
    }
    setBusy(submit, true);
    try {
      const out = forgotOutcome(await api('/api/auth/password/forgot', { method: 'POST', json: { identifier } }));
      if (out.kind === 'code') {
        sessionStorage.setItem(RESET_KEY, identifier);
        sessionStorage.setItem(RESET_MASK_KEY, out.masked);
        location.assign('/auth/reset-password');
        return; // leaving the page: keep the button busy
      }
      setBusy(submit, false);
      showAlert(alertEl, out.kind === 'link' ? 's' : 'i', out.message);
    } catch (err) {
      setBusy(submit, false);
      showApiError(form, err);
    }
  });
}
