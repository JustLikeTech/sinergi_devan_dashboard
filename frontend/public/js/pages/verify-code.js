// Verifikasi Kode: six-digit WhatsApp code after login or registration.
import '../lib/consent.js';
import { api, ApiError } from '../lib/api.js';
import { safeNext } from '../lib/validate.js';
import { loadPreauth, patchPreauth, clearPreauth } from '../lib/preauth.js';
import { formatCountdown } from '../lib/format.js';
import { verifyView, verifyRequest, secondsUntil, RESEND_MS } from '../lib/auth-flow.js';
import { createOtpInput } from '../components/otp-input.js';
import { showAlert, showApiError, toast, setBusy, isBusy } from '../lib/ui.js';

if (typeof document !== 'undefined') {
  const $ = (id) => document.getElementById(id);
  const form = $('verify-form');
  const alertEl = form.querySelector('[data-form-alert]');
  const submit = $('submit');
  const resend = $('resend');
  const resendEmail = $('resend-email');
  let p = loadPreauth();
  let tick = null;

  const expire = () => {
    clearInterval(tick);
    clearPreauth();
    $('verify-box').hidden = true;
    $('expired').hidden = false;
  };

  const view = verifyView(p);
  if (!view) {
    expire();
  } else {
    $('verify-box').hidden = false;
    $('sent-to').textContent = view.sentTo;
    if (view.who) { $('who').textContent = view.who; $('who').hidden = false; }
    $('trust-row').hidden = !view.login;
    resendEmail.hidden = !view.login;
    if (p.just_registered) { // once only: a reload must not repeat it
      toast('Akun dibuat. Kode verifikasi dikirim ke nomor HP Anda.');
      patchPreauth({ just_registered: false });
    }

    const otp = createOtpInput($('otp'), { onComplete: () => form.requestSubmit(), submitOnType: false });
    otp.focus();

    const renderResend = () => {
      const left = secondsUntil(p.sent_at + RESEND_MS, Date.now());
      resend.textContent = left > 0 ? `Kirim ulang (${formatCountdown(left)})` : 'Kirim ulang';
      resend.disabled = left > 0;
      resendEmail.disabled = left > 0;
      if (left === 0) clearInterval(tick);
    };
    const startCountdown = () => { clearInterval(tick); renderResend(); tick = setInterval(renderResend, 1000); };
    startCountdown();

    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      if (isBusy(submit)) return; // a request is already running
      alertEl.hidden = true;
      const code = otp.value();
      if (code.length < 6) {
        showAlert(alertEl, 'd', 'Kode belum lengkap. Isi keenam angka kode, lalu tekan Verifikasi.');
        return;
      }
      const r = verifyRequest(p, code, $('trust').checked);
      setBusy(submit, true);
      try {
        await api(r.path, { method: 'POST', json: r.json, token: r.token });
        clearPreauth();
        location.assign(safeNext(p.next));
      } catch (err) {
        setBusy(submit, false);
        if (err instanceof ApiError && err.status === 401) { expire(); return; }
        showApiError(form, err);
        if (err instanceof ApiError && err.code?.startsWith('code_')) { otp.clear(); otp.focus(); }
      }
    });

    const send = (channel) => async () => {
      alertEl.hidden = true;
      const btn = channel === 'email' ? resendEmail : resend;
      let sent = false;
      if (isBusy(btn)) return;
      setBusy(btn, true);
      try {
        const res = await api('/api/auth/code/resend', { method: 'POST', json: { channel }, token: p.token });
        toast(`Kode terkirim ke ${res.destination}`);
        sent = true;
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) { expire(); return; }
        showApiError(form, err);
      } finally {
        setBusy(btn, false);
      }
      if (sent) {
        patchPreauth({ sent_at: Date.now() });
        p = loadPreauth() ?? { ...p, sent_at: Date.now() };
        startCountdown();
      }
    };
    resend.addEventListener('click', send('whatsapp'));
    resendEmail.addEventListener('click', send('email'));
    $('not-me').addEventListener('click', () => { clearPreauth(); location.assign('/auth/login'); });
  }
}
