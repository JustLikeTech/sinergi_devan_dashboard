// Atur Ulang Kata Sandi: new password with a WhatsApp/admin code or an email-link token.
import '../lib/consent.js';
import { api, ApiError } from '../lib/api.js';
import { parseCode } from '../lib/validate.js';
import { resetStart, resetPayload, RESET_KEY, RESET_MASK_KEY } from '../lib/reset-flow.js';
import { createOtpInput } from '../components/otp-input.js';
import { enhancePasswordField } from '../components/password-field.js';
import { showFieldErrors, showAlert, showApiError, clearFieldErrors, setBusy, isBusy } from '../lib/ui.js';

if (typeof document !== 'undefined') {
  const form = document.getElementById('reset-form');
  const alertEl = form.querySelector('[data-form-alert]');
  const submit = document.getElementById('submit');
  const { token, identifier } = resetStart(location.search, sessionStorage.getItem(RESET_KEY));
  // The token must not stay in the address bar or history (the page's no-referrer meta covers Referer).
  if (token) history.replaceState(null, '', location.pathname);

  form.identifier.value = identifier;
  enhancePasswordField(form.new_password);
  const otpRow = document.getElementById('otp-row');
  const otp = createOtpInput(document.getElementById('otp'), { onComplete: () => form.new_password.focus(), submitOnType: false });
  otpRow.hidden = Boolean(token);
  const $note = document.getElementById('sent-note');
  const masked = sessionStorage.getItem(RESET_MASK_KEY);
  if (masked && !token) {
    $note.textContent = `Kode dikirim ke ${masked}`;
    $note.hidden = false;
  }
  document.querySelector('a[href="/auth/forgot-password"]')?.addEventListener('click', () => sessionStorage.removeItem(RESET_MASK_KEY));
  form.identifier.addEventListener('input', () => { $note.hidden = true; }); // the note names the old account's number
  (identifier && !token ? form.new_password : form.identifier).focus();

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (isBusy(submit)) return;
    clearFieldErrors(form);
    alertEl.hidden = true;
    if (!form.identifier.value.trim()) {
      showFieldErrors(form, [{ field: 'identifier', detail: 'Kolom wajib diisi' }]);
      return;
    }
    const code = parseCode(otp.value());
    if (!token && !code) {
      showAlert(alertEl, 'd', 'Kode belum lengkap. Isi keenam angka kode, lalu tekan Simpan.');
      return;
    }
    const payload = resetPayload({ identifier: form.identifier.value, new_password: form.new_password.value, code, token });
    setBusy(submit, true);
    try {
      await api('/api/auth/password/reset', { method: 'POST', json: payload });
      sessionStorage.removeItem(RESET_KEY);
      sessionStorage.removeItem(RESET_MASK_KEY);
      location.assign('/auth/login?reset=1');
    } catch (err) {
      setBusy(submit, false);
      if (err instanceof ApiError && err.status === 400) {
        showAlert(alertEl, 'd', err.detail);
        if (!token) { otp.clear(); otp.focus(); }
      } else {
        showApiError(form, err);
      }
    }
  });
}
