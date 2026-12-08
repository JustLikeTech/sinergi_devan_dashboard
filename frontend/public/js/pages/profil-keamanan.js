// Profil > Keamanan & Login: change password, data export, delete-account request.
import { api, ApiError } from '../lib/api.js';
import { passwordMismatch } from '../lib/profile-flow.js';
import { enhancePasswordField } from '../components/password-field.js';
import { h, showApiError, showFieldErrors, clearFieldErrors, setBusy, toast, apiErrorText } from '../lib/ui.js';

function confirmDelete(opener, onSent) {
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
      onSent();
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

  const del = panel.querySelector('#delete-open');
  del.addEventListener('click', (e) => del.getAttribute('aria-disabled') === 'true' || confirmDelete(e.currentTarget, () => { del.setAttribute('aria-disabled', 'true'); }));

  // The href stays as the no-JS fallback; with JS the 401 redirect and error text are handled here.
  const exportLink = panel.querySelector('#export-link');
  const exportErr = panel.querySelector('#export-error');
  exportLink.addEventListener('click', async (e) => {
    e.preventDefault();
    if (exportLink.getAttribute('aria-busy') === 'true') return;
    exportErr.hidden = true;
    exportLink.setAttribute('aria-busy', 'true');
    try {
      const data = await api('/api/me/export');
      const a = h('a', { href: URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })), download: 'sawahku-data-saya.json' });
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 0); // Safari may start the download after click() returns
    } catch (err) {
      exportErr.textContent = apiErrorText(err); // a listed 401 code also redirects to login via api()
      exportErr.hidden = false;
    } finally {
      exportLink.removeAttribute('aria-busy');
    }
  });
}
