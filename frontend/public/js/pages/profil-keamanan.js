// Profil > Keamanan & Login: change password, delete-account request. Data export is a plain same-origin link.
import { api, ApiError } from '../lib/api.js';
import { passwordMismatch } from '../lib/profile-flow.js';
import { enhancePasswordField } from '../components/password-field.js';
import { h, showApiError, showFieldErrors, clearFieldErrors, setBusy, toast, apiErrorText } from '../lib/ui.js';

function confirmDelete(opener) {
  const err = h('div', { class: 'modal-err', hidden: true });
  const yes = h('button', { type: 'button', class: 'btn danger' }, 'Ya, kirim permintaan');
  const no = h('button', { type: 'button', class: 'btn sec' }, 'Batal');
  const dialog = h('dialog', { class: 'modal', 'aria-labelledby': 'del-title', 'aria-describedby': 'del-desc' },
    h('h2', { id: 'del-title' }, 'Minta hapus akun?'),
    h('p', { id: 'del-desc' }, 'Admin akan menghapus akun dan data Anda. Permintaan ini tidak bisa dibatalkan lewat situs.'),
    err, h('div', { class: 'row-actions' }, yes, no));
  document.body.append(dialog);
  no.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => { dialog.remove(); opener.focus(); });
  yes.addEventListener('click', async () => {
    err.hidden = true;
    setBusy(yes, true);
    try {
      const res = await api('/api/me/delete-request', { method: 'POST' });
      dialog.close();
      toast(res.detail);
    } catch (e) {
      err.replaceChildren(h('p', { role: 'alert' }, apiErrorText(e)));
      err.hidden = false;
    } finally {
      setBusy(yes, false);
    }
  });
  dialog.showModal();
  no.focus(); // safe default for a destructive prompt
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

  panel.querySelector('#delete-open').addEventListener('click', (e) => confirmDelete(e.currentTarget));
}
