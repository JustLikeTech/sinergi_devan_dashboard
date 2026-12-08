import { api, ApiError } from './api.js';
import { h, toast, showAlert } from './ui.js';

const NAME = 'sawahku_consent';
const CHOICES = ['accept_all', 'reject_non_essential', 'custom'];
const FLAGS = ['functional', 'analytics', 'marketing'];
const LABELS = { accept_all: 'Terima Semua', reject_non_essential: 'Tolak Non-Esensial', custom: 'Pilihan sendiri' };
export const CATEGORIES = [
  { key: 'functional', title: 'Fungsional & Preferensi', text: 'Mengingat ukuran huruf, kontras, dan mode tampilan Anda.' },
  { key: 'analytics', title: 'Analitik & Kinerja', text: 'Mengukur penggunaan dan kinerja situs (belum dipakai saat ini).' },
  { key: 'marketing', title: 'Pemasaran & Penargetan', text: 'Iklan yang disesuaikan (belum dipakai saat ini).' },
];

export const consentLabel = (choice) => LABELS[choice] ?? '';

// Same checks as consents._cookie_consent; undoes Starlette's quoting (\" and \ooo octal).
export function parseConsentCookie(cookieString) {
  const part = String(cookieString ?? '').split(';').map((s) => s.trim()).find((s) => s.startsWith(NAME + '='));
  if (!part) return null;
  let raw = part.slice(NAME.length + 1);
  if (raw.length > 1024) return null;
  if (raw.length >= 2 && raw.startsWith('"') && raw.endsWith('"')) {
    raw = raw.slice(1, -1).replace(/\\([0-7]{3})/g, (_, o) => String.fromCharCode(parseInt(o, 8))).replace(/\\(.)/g, '$1');
  }
  let d;
  try { d = JSON.parse(raw); } catch { return null; }
  if (!d || typeof d !== 'object' || Array.isArray(d) || !CHOICES.includes(d.choice)
    || !FLAGS.every((f) => typeof d[f] === 'boolean')
    || typeof d.version !== 'string' || typeof d.date !== 'string') return null;
  return { functional: d.functional, analytics: d.analytics, marketing: d.marketing, choice: d.choice, version: d.version, date: d.date };
}

export async function saveConsent(choice, flags = {}) {
  const result = await api('/api/consents/cookies', { method: 'PUT', json: { choice, ...flags } });
  document.dispatchEvent(new CustomEvent('sawahku:consent', { detail: result }));
  return result;
}

// Switch list shared by the modal and the cookie page.
let instances = 0;
export function buildConsentSwitches(initial = {}) {
  const inputs = {};
  const p = `ck${++instances}-`; // unique ids: the page form and the modal can coexist
  const row = (title, text, input, descId) => h('li', { class: 'consent-row' },
    h('div', {}, h('label', { for: input.id }, h('strong', {}, title)), h('p', { id: descId }, text)), input);
  const rows = [row('Wajib', 'Selalu Aktif: sesi masuk, keamanan, dan penyimpanan pilihan cookie.',
    h('input', { type: 'checkbox', class: 'switch', id: p + 'required', checked: true, disabled: true, 'aria-describedby': p + 'required-d' }), p + 'required-d')];
  for (const c of CATEGORIES) {
    inputs[c.key] = h('input', { type: 'checkbox', class: 'switch', id: p + c.key, checked: initial[c.key] === true, 'aria-describedby': `${p}${c.key}-d` });
    rows.push(row(c.title, c.text, inputs[c.key], `${p}${c.key}-d`));
  }
  return { node: h('ul', { class: 'consent-rows' }, rows), flags: () => Object.fromEntries(FLAGS.map((f) => [f, inputs[f].checked])) };
}

async function persist(choice, flags, onDone, onError) {
  try {
    await saveConsent(choice, flags);
  } catch (err) {
    const msg = err instanceof ApiError ? err.detail : 'Pilihan cookie gagal disimpan. Coba lagi.';
    if (onError) onError(msg); else toast(msg, 'd');
    return;
  }
  toast('Pilihan cookie disimpan.');
  onDone?.();
}

let banner = null;
let observer = null;
function removeBanner() {
  observer?.disconnect();
  const hadFocus = banner?.contains(document.activeElement);
  banner?.remove();
  banner = null;
  document.body.style.paddingBottom = '';
  const main = document.getElementById('main');
  if (hadFocus && main) { main.setAttribute('tabindex', '-1'); main.focus(); } // focus would drop to body otherwise
}

export function openConsentModal() {
  const opener = document.activeElement;
  const sw = buildConsentSwitches(parseConsentCookie(document.cookie) ?? {});
  const close = () => {
    dlg.close();
    dlg.remove();
    // The opener may be gone (banner removed): fall back to the main content.
    const main = document.getElementById('main');
    if (opener?.isConnected) opener.focus();
    else if (main) { main.setAttribute('tabindex', '-1'); main.focus(); }
  };
  const err = h('div', { class: 'alert', hidden: true });
  const save = (choice, flags) => () => persist(choice, flags(), close, (m) => showAlert(err, 'd', m));
  const dlg = h('dialog', { class: 'modal', 'aria-modal': 'true', 'aria-labelledby': 'ck-title' },
    h('h2', { id: 'ck-title' }, 'Preferensi Cookie'),
    h('p', {}, 'Pilih cookie yang boleh dipakai Sawahku. Pilihan dapat diubah kapan saja.'),
    sw.node,
    err,
    h('div', { class: 'consent-acts' },
      h('button', { type: 'button', class: 'btn', onclick: save('custom', sw.flags) }, 'Simpan Preferensi'),
      h('button', { type: 'button', class: 'btn sec', onclick: save('accept_all', () => ({})) }, 'Terima Semua'),
      h('button', { type: 'button', class: 'btn sec', onclick: close }, 'Batal')));
  dlg.addEventListener('cancel', (e) => { e.preventDefault(); close(); });
  dlg.addEventListener('keydown', (e) => {
    if (e.key !== 'Tab') return;
    const f = [...dlg.querySelectorAll('input:not(:disabled), button')];
    const edge = e.shiftKey ? f[0] : f[f.length - 1];
    if (document.activeElement === edge) { e.preventDefault(); (e.shiftKey ? f[f.length - 1] : f[0]).focus(); }
  });
  document.body.append(dlg);
  dlg.showModal();
}

function showBanner() {
  const quick = (choice) => () => persist(choice, {});
  banner = h('section', { class: 'cookie-banner on-dark', role: 'region', 'aria-label': 'Persetujuan cookie' },
    h('p', {}, 'Sawahku memakai cookie wajib agar situs berjalan (sesi masuk dan pilihan tampilan). Cookie lain hanya dipakai bila Anda setuju. ',
      h('a', { href: '/legal/cookie' }, 'Preferensi Cookie')),
    h('div', { class: 'cookie-acts' },
      h('button', { type: 'button', class: 'btn', onclick: quick('accept_all') }, 'Terima Semua'),
      h('button', { type: 'button', class: 'btn', onclick: quick('reject_non_essential') }, 'Tolak Non-Esensial'),
      h('button', { type: 'button', class: 'btn', onclick: openConsentModal }, 'Atur Preferensi')));
  const skip = document.querySelector('.skip');
  if (skip) skip.after(banner); else document.body.prepend(banner);
  observer = new ResizeObserver(() => { document.body.style.paddingBottom = banner.offsetHeight + 'px'; });
  observer.observe(banner);
}

if (typeof document !== 'undefined') {
  document.addEventListener('sawahku:consent', removeBanner); // any save, from any control, clears the banner
  document.addEventListener('click', (e) => { if (e.target.closest?.('[data-open-consent]')) openConsentModal(); });
  if (parseConsentCookie(document.cookie) === null) showBanner();
}
