// Lupa Kata Sandi: ask for a WhatsApp code or an email link; the answer never reveals whether the account exists.
import '../lib/consent.js';
import { api } from '../lib/api.js';
import { resetNext, RESET_KEY } from '../lib/reset-flow.js';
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
    const identifier = form.identifier.value.trim();
    if (!identifier) {
      showFieldErrors(form, [{ field: 'identifier', detail: 'Kolom wajib diisi' }]);
      return;
    }
    setBusy(submit, true);
    try {
      const out = resetNext(await api('/api/auth/password/forgot', { method: 'POST', json: { identifier } }));
      sessionStorage.setItem(RESET_KEY, identifier);
      setBusy(submit, false);
      showAlert(alertEl, 'i', out.message);
      if (!form.querySelector('[data-have-code]')) {
        const link = document.createElement('a');
        link.className = 'btn full';
        link.href = '/auth/reset-password';
        link.dataset.haveCode = '';
        link.textContent = 'Saya sudah menerima kode';
        submit.after(link);
      }
    } catch (err) {
      setBusy(submit, false);
      showApiError(form, err);
    }
  });
}
