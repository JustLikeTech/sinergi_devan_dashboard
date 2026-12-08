// Masuk: password login, lockout countdown, hand-off to the code page.
import '../lib/consent.js';
import { api } from '../lib/api.js';
import { safeNext } from '../lib/validate.js';
import { savePreauth } from '../lib/preauth.js';
import { formatCountdown } from '../lib/format.js';
import { loginOutcome, loginFailure, secondsUntil } from '../lib/auth-flow.js';
import { h, showAlert, showApiError, clearFieldErrors, setBusy } from '../lib/ui.js';

if (typeof document !== 'undefined') {
  const q = new URLSearchParams(location.search);
  const next = q.get('next');
  if (q.get('sesi') === 'habis') document.getElementById('flag-sesi').hidden = false;
  if (q.get('reset') === '1') document.getElementById('flag-reset').hidden = false;

  const form = document.getElementById('login-form');
  const alertEl = form.querySelector('[data-form-alert]');
  const submit = document.getElementById('submit');
  const pw = document.getElementById('password');
  const toggle = document.getElementById('toggle-pw');
  let lockTimer = null;

  toggle.addEventListener('click', () => {
    const show = pw.type === 'password';
    pw.type = show ? 'text' : 'password';
    toggle.textContent = show ? 'Sembunyikan' : 'Tampilkan';
    toggle.setAttribute('aria-pressed', String(show));
  });

  const goVerify = () => location.assign('/auth/verify-code');

  function lock(seconds) {
    clearInterval(lockTimer);
    const end = Date.now() + seconds * 1000;
    const sentence = (left) => `Terlalu banyak percobaan masuk. Coba lagi dalam ${formatCountdown(left)} menit, atau atur ulang kata sandi.`;
    const timer = h('span', { 'aria-hidden': 'true' }, sentence(seconds));
    const render = () => {
      const left = secondsUntil(end, Date.now());
      timer.textContent = sentence(left); // aria-hidden: the alert is announced once, not every second
      if (left === 0) { clearInterval(lockTimer); submit.disabled = false; }
    };
    showAlert(alertEl, 'd', 'Akun dikunci sementara');
    alertEl.append(h('p', {}, h('span', { class: 'visually-hidden' }, sentence(seconds)), timer, ' ',
      h('a', { href: '/auth/forgot-password' }, 'Atur ulang kata sandi')));
    submit.disabled = true;
    render();
    lockTimer = setInterval(render, 1000);
  }

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    clearFieldErrors(form);
    alertEl.hidden = true;
    const identifier = form.identifier.value.trim();
    const password = pw.value;
    if (!identifier || !password) {
      showAlert(alertEl, 'd', 'Nama pengguna/email atau kata sandi belum diisi', 'Isi keduanya, lalu tekan Masuk lagi.');
      return;
    }
    setBusy(submit, true);
    try {
      const res = await api('/api/auth/login', { method: 'POST', json: { identifier, password } });
      if (loginOutcome(res) === 'verify') {
        savePreauth({ token: res.pre_auth_token, purpose: 'login', masked_phone: res.masked_phone, full_name: res.full_name, email: res.email, next });
        goVerify();
      } else {
        location.assign(safeNext(next));
      }
      return; // leaving the page: keep the button busy
    } catch (err) {
      const f = loginFailure(err);
      if (f.kind === 'pending') {
        savePreauth({ token: f.token, purpose: 'verify_phone', masked_phone: f.masked_phone, next });
        goVerify();
        return;
      }
      setBusy(submit, false);
      if (f.kind === 'locked') lock(f.seconds);
      else showApiError(form, err);
    }
  });
}
