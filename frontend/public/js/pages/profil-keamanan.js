// Profil > Keamanan & Login: change password, data export, delete-account request.
import { api, ApiError } from '../lib/api.js';
import { downloadFile } from '../lib/download.js';
import { passwordMismatch } from '../lib/profile-flow.js';
import { enhancePasswordField } from '../components/password-field.js';
import { h, showApiError, showFieldErrors, clearFieldErrors, setBusy, isBusy, toast, apiErrorText, openDialog } from '../lib/ui.js';

function confirmDelete(onSent) {
  openDialog({
    title: 'Minta hapus akun?',
    body: h('p', {}, 'Admin akan menghapus akun dan data Anda. Permintaan ini tidak bisa dibatalkan lewat situs.'),
    actions: [
      { label: 'Ya, kirim permintaan', kind: 'danger', async onClick(ctx) {
        ctx.setError(null);
        ctx.setBusy(true);
        try {
          const res = await api('/api/me/delete-request', { method: 'POST' });
          ctx.setBusy(false);
          ctx.close();
          onSent();
          toast(res.detail);
        } catch (e) {
          ctx.setBusy(false);
          ctx.setError(e);
        }
      } },
      { label: 'Batal', kind: 'sec', autofocus: true, onClick: (ctx) => ctx.close() }, // safe default for a destructive prompt
    ],
  });
}

export function init(panel) {
  const form = panel.querySelector('#password-form');
  const save = form.querySelector('#pw-save');
  enhancePasswordField(form.elements.current_password, { rules: false });
  enhancePasswordField(form.elements.new_password);
  enhancePasswordField(form.elements.confirm_password, { rules: false });

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (save.getAttribute('aria-busy') === 'true') return;
    clearFieldErrors(form);
    form.querySelector('[data-form-alert]').hidden = true;
    const { current_password, new_password, confirm_password } = form.elements;
    const mismatch = passwordMismatch(new_password.value, confirm_password.value);
    if (mismatch) { showFieldErrors(form, [{ field: 'confirm_password', detail: mismatch }]); return; }
    if (isBusy(save)) return;
    setBusy(save, true);
    try {
      await api('/api/me/password', { method: 'POST', json: { current_password: current_password.value, new_password: new_password.value } });
      for (const f of [current_password, new_password, confirm_password]) f.value = '';
      new_password.dispatchEvent(new Event('input')); // refresh the strength meter
      toast('Kata sandi diperbarui. Perangkat lain sudah dikeluarkan.'); // this device got a fresh cookie
    } catch (err) {
      if (err instanceof ApiError && err.code === 'wrong_password') showFieldErrors(form, [{ field: 'current_password', detail: err.detail }]);
      else showApiError(form, err);
    } finally {
      setBusy(save, false);
    }
  });

  const del = panel.querySelector('#delete-open');
  del.addEventListener('click', () => del.getAttribute('aria-disabled') === 'true' || confirmDelete(() => { del.setAttribute('aria-disabled', 'true'); }));

  // The href stays as the no-JS fallback; with JS the 401 redirect and error text are handled here.
  const exportLink = panel.querySelector('#export-link');
  const exportErr = panel.querySelector('#export-error');
  exportLink.addEventListener('click', async (e) => {
    e.preventDefault();
    if (exportLink.getAttribute('aria-busy') === 'true') return;
    exportErr.hidden = true;
    exportLink.setAttribute('aria-busy', 'true');
    try {
      await downloadFile('/api/me/export');
    } catch (err) {
      exportErr.textContent = apiErrorText(err); // a listed 401 code also redirects to login via api()
      exportErr.hidden = false;
    } finally {
      exportLink.removeAttribute('aria-busy');
    }
  });
}
