// Profil & Pengaturan: tabs, Profil Publik (data diri, foto, kontak); Keamanan and Preferensi live in their own modules.
import { ready, updateProfileUi, initials } from '../shell.js';
import { api, ApiError } from '../lib/api.js';
import { normalizePhone } from '../lib/validate.js';
import { formatCountdown } from '../lib/format.js';
import { secondsUntil, RESEND_MS } from '../lib/auth-flow.js';
import {
  MITRA, formValues, profileDiff, roleProblem, checkAvatarFile, contactRows, contactDone,
} from '../lib/profile-flow.js';
import { init as initKeamanan } from './profil-keamanan.js';
import { init as initPreferensi } from './profil-preferensi.js';
import { initTabs } from '../components/tabs.js';
import { cropAvatar } from '../components/crop-dialog.js';
import { createOtpInput } from '../components/otp-input.js';
import {
  h, showAlert, showApiError, showFieldErrors, clearFieldErrors, setBusy, isBusy, toast, confirmLeave, apiErrorText,
} from '../lib/ui.js';

const NEEDS_CONTACT = 'Untuk menjadi Mitra Industri, tambahkan dan verifikasi email serta nomor WhatsApp di bagian Kontak terlebih dahulu.';
const EDIT_FIELDS = ['full_name', 'username', 'nickname', 'domicile', 'bio', 'user_type', 'company_name'];

async function main() {
  const $ = (id) => document.getElementById(id);
  const form = $('profil-form');
  const roleAlert = $('role-alert');
  let profile;

  initTabs(document.querySelector('.tabs'));
  // Before the first await: a submit while loading (or after a failed load) must never fall back to a native POST.
  let loaded = false;
  for (const f of document.querySelectorAll('form[method=post]')) {
    f.addEventListener('submit', (e) => {
      e.preventDefault();
      if (!loaded) showAlert(f.querySelector('[data-form-alert]'), 'd', 'Halaman belum termuat sempurna.', 'Muat ulang halaman, lalu coba lagi.');
    });
  }
  try {
    profile = await ready;
  } catch (err) {
    showAlert(form.querySelector('[data-form-alert]'), 'd', apiErrorText(err));
    return;
  }
  loaded = true;

  const current = () => Object.fromEntries(EDIT_FIELDS.map((k) => [k, form.elements[k].value]));
  const dirty = () => Object.keys(profileDiff(profile, current())).length > 0;
  confirmLeave(dirty);

  // ---- Role / Mitra Industri ----
  function syncRole() {
    const cur = current();
    $('g-company_name').hidden = cur.user_type !== MITRA;
    if (roleProblem(profile, cur) === 'needs_contact') showAlert(roleAlert, 'w', NEEDS_CONTACT);
    else roleAlert.hidden = true;
  }

  // ---- Form ----
  const countBio = () => { $('bio-count').textContent = `${form.elements.bio.value.length}/160`; };
  function fill() {
    const v = formValues(profile);
    for (const k of EDIT_FIELDS) form.elements[k].value = v[k];
    clearFieldErrors(form);
    form.querySelector('[data-form-alert]').hidden = true;
    countBio();
    syncRole();
  }

  form.addEventListener('input', (e) => {
    if (e.target.name === 'bio') countBio();
    if (e.target.name === 'company_name') syncRole();
  });
  form.elements.user_type.addEventListener('change', syncRole);
  $('reset').addEventListener('click', fill);

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    const save = $('save');
    if (save.getAttribute('aria-busy') === 'true') return;
    const cur = current();
    const problem = roleProblem(profile, cur);
    if (problem === 'needs_contact') { syncRole(); roleAlert.scrollIntoView({ block: 'center' }); return; }
    if (problem === 'company_required') {
      showFieldErrors(form, [{ field: 'company_name', detail: 'Nama perusahaan wajib diisi' }]);
      return;
    }
    const diff = profileDiff(profile, cur);
    if (!Object.keys(diff).length) { toast('Tidak ada perubahan.', 'i'); return; }
    form.querySelector('[data-form-alert]').hidden = true;
    clearFieldErrors(form);
    if (isBusy(save)) return;
    setBusy(save, true);
    let saved = false;
    try {
      profile = await api('/api/me', { method: 'PATCH', json: diff });
      updateProfileUi(profile);
      fill();
      toast('Profil disimpan.');
      saved = true;
    } catch (err) {
      if (err instanceof ApiError && err.code === 'mitra_needs_contact') showAlert(roleAlert, 'd', err.detail);
      else if (err instanceof ApiError && err.code === 'username_taken') showFieldErrors(form, [{ field: 'username', detail: err.detail }]);
      else showApiError(form, err);
    } finally {
      setBusy(save, false);
      if (saved) save.focus(); // the disabled button dropped focus to the page body (D2)
    }
  });

  // ---- Avatar ----
  const avatarError = $('avatar-error');
  const renderAvatar = () => {
    $('avatar-preview').replaceChildren(profile.avatar_url
      ? h('img', { src: profile.avatar_url, alt: 'Foto profil Anda', width: 96, height: 96 })
      : h('span', { 'aria-hidden': 'true' }, initials(profile.full_name)));
    $('avatar-remove').hidden = !profile.avatar_url;
  };
  const avatarFail = (msg) => { avatarError.textContent = msg; avatarError.hidden = false; };
  const setAvatar = (url) => { profile = { ...profile, avatar_url: url }; updateProfileUi(profile); renderAvatar(); };

  $('avatar-file').addEventListener('change', async (e) => {
    const input = e.target;
    const file = input.files[0];
    avatarError.hidden = true;
    if (!file) return;
    const bad = checkAvatarFile(file);
    if (bad) { avatarFail(bad); input.value = ''; return; }
    try {
      const blob = await cropAvatar(file).catch(() => { throw new Error('Foto tidak bisa dibaca. Pilih foto JPG, PNG, atau WebP lain.'); });
      if (!blob) return;
      const fd = new FormData();
      fd.append('file', blob, 'avatar.jpg');
      input.disabled = true;
      const res = await api('/api/me/avatar', { method: 'POST', form: fd });
      setAvatar(res.avatar_url);
      toast('Foto profil disimpan.');
    } catch (err) {
      avatarFail(err instanceof ApiError ? err.detail : err.message);
    } finally {
      input.disabled = false;
      input.value = '';
      input.focus();
    }
  });
  $('avatar-remove').addEventListener('click', async (e) => {
    const btn = e.currentTarget; // null after the first await
    avatarError.hidden = true;
    if (isBusy(btn)) return;
    setBusy(btn, true);
    try {
      await api('/api/me/avatar', { method: 'DELETE' });
      setAvatar(null);
      toast('Foto profil dihapus.');
    } catch (err) {
      avatarFail(apiErrorText(err));
    } finally {
      setBusy(btn, false);
      btn.hidden = !profile.avatar_url;
    }
  });

  // ---- Kontak ----
  const list = $('kontak-list');
  function renderContacts() {
    list.replaceChildren(...contactRows(profile).map((r) => {
      const label = { verify: 'Verifikasi sekarang', change: 'Ubah', add: 'Tambah' }[r.action];
      const li = h('li', { id: `kontak-${r.kind}` });
      const btn = h('button', { type: 'button', class: 'btn sec', 'aria-label': `${label} ${r.label}`, onclick: () => openEditor(li, r) }, label);
      li.append(h('div', { class: 'contact-head' }, h('strong', {}, r.label), h('span', {}, r.value),
        r.action !== 'add' && h('span', { class: `badge ${r.verified ? 'ok' : 'no'}` }, r.verified ? 'Terverifikasi' : 'Belum diverifikasi'), btn));
      return li;
    }));
  }

  function openEditor(li, row) {
    li.querySelector('.contact-edit')?.remove();
    const { kind } = row;
    const id = `contact-${kind}`;
    const input = h('input', {
      id, name: kind, type: kind === 'email' ? 'email' : 'tel', autocomplete: kind === 'email' ? 'email' : 'tel',
      ...(kind === 'phone' && { inputmode: 'tel' }),
    });
    if (kind === 'email' && row.action === 'verify') input.value = profile.email; // phone is shown masked, so it is retyped
    const send = h('button', { type: 'submit', class: 'btn' }, 'Kirim kode');
    const close = h('button', { type: 'button', class: 'btn sec' }, 'Batal');
    const step2 = h('div', { hidden: true });
    const editor = h('form', { class: 'contact-edit', novalidate: true, 'aria-label': `${row.action === 'add' ? 'Tambah' : 'Ubah'} ${row.label}` },
      h('div', { 'data-form-alert': true, hidden: true }),
      h('div', { class: 'fld' }, h('label', { class: 'f', for: id }, kind === 'email' ? 'Alamat email' : 'Nomor WhatsApp'),
        h('div', { class: 'inp' }, input),
        kind === 'phone' && h('p', { class: 'help' }, 'Contoh: 0812 3456 7890'),
        h('p', { class: 'help err', id: `${id}-error`, hidden: true })),
      h('div', { class: 'row-actions' }, send, close), step2);
    li.append(editor);
    input.focus();

    let value = '';
    let sentAt = 0;
    let tick = null;
    let verifying = false;
    let verifyBtn = null;
    const closeEditor = () => { clearInterval(tick); editor.remove(); li.querySelector('button')?.focus(); };
    close.addEventListener('click', closeEditor);

    async function sendCode() {
      const raw = input.value.trim();
      value = kind === 'phone' ? normalizePhone(raw) : raw;
      if (!value) {
        showFieldErrors(editor, [{ field: kind, detail: kind === 'phone' ? 'Nomor telepon tidak valid' : 'Isi alamat email' }]);
        return false;
      }
      if (isBusy(send)) return false;
      setBusy(send, true);
      try {
        const res = await api('/api/me/contact', { method: 'POST', json: { [kind]: value } });
        clearFieldErrors(editor);
        editor.querySelector('[data-form-alert]').hidden = true;
        sentAt = Date.now();
        showStep2(res.masked);
        return true;
      } catch (err) {
        showApiError(editor, err);
        return false;
      } finally {
        setBusy(send, false);
      }
    }

    let step2Built = false;
    function showStep2(masked) {
      input.readOnly = true;
      send.hidden = true;
      if (!step2Built) buildStep2();
      step2.querySelector('[data-sent]').textContent = `Kode dikirim ke ${masked}`;
      step2.hidden = false;
      clearInterval(tick);
      tick = setInterval(renderResend, 1000);
      renderResend();
      step2.querySelector('input').focus();
    }
    let resend; let otp;
    function renderResend() {
      const left = secondsUntil(sentAt + RESEND_MS, Date.now());
      if (!editor.isConnected) { clearInterval(tick); return; } // the list was re-rendered or the editor replaced
      resend.textContent = left > 0 ? `Kirim ulang (${formatCountdown(left)})` : 'Kirim ulang';
      resend.disabled = left > 0;
      if (left === 0) clearInterval(tick);
    }
    function buildStep2() {
      step2Built = true;
      const otpBox = h('div');
      const verify = h('button', { type: 'button', class: 'btn' }, 'Verifikasi');
      verifyBtn = verify;
      resend = h('button', { type: 'button', class: 'btn sec' }, 'Kirim ulang');
      step2.append(h('p', { 'data-sent': true, role: 'status' }), otpBox, h('div', { class: 'row-actions' }, verify, resend));
      otp = createOtpInput(otpBox, { onComplete: () => submitCode(verify), submitOnType: false });
      verify.addEventListener('click', () => submitCode(verify));
      resend.addEventListener('click', () => { otp.clear(); sendCode(); });
    }
    async function submitCode(btn) {
      if (verifying) return;
      const code = otp.value();
      if (code.length < 6) { showAlert(editor.querySelector('[data-form-alert]'), 'd', 'Kode belum lengkap. Isi keenam angka kode, lalu tekan Verifikasi.'); return; }
      verifying = true;
      setBusy(btn, true);
      try {
        const res = await api('/api/me/contact/verify', { method: 'POST', json: { [kind]: value, code } });
        profile = { ...profile, email: res.email, email_verified: res.email_verified, phone_verified: res.phone_verified, masked_phone: res.masked_phone };
        clearInterval(tick);
        renderContacts();
        syncRole();
        document.querySelector(`#kontak-${kind} button`).focus();
        toast(contactDone(kind));
      } catch (err) {
        showApiError(editor, err);
        if (err instanceof ApiError && err.code?.startsWith('code_')) { otp.clear(); otp.focus(); }
      } finally {
        verifying = false;
        setBusy(btn, false);
      }
    }
    editor.addEventListener('submit', (e) => { e.preventDefault(); if (!send.hidden) { if (!send.disabled) sendCode(); } else if (verifyBtn) submitCode(verifyBtn); });
  }

  fill();
  renderAvatar();
  renderContacts();
  initKeamanan(document.getElementById('keamanan'), profile);
  initPreferensi(document.getElementById('preferensi'), profile);
}

if (typeof document !== 'undefined') main();
