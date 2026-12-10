// Logged-in app shell: sidebar (>= 1024 px), drawer (below), mode toggle, logout, session-expiry redirect.
import './lib/consent.js';
import { api, setUnauthorizedHandler } from './lib/api.js';
import { applyMode, loadPrefs, mergePrefs, savePrefs } from './lib/prefs.js';
import { clearPreauth } from './lib/preauth.js';
import { RESET_KEY, RESET_MASK_KEY } from './lib/reset-flow.js';
import { apiErrorText, h, icon, suspendLeaveGuards, toast } from './lib/ui.js';

export const NAV_ITEMS = [
  { key: 'dasbor', href: '/app/dasbor', label: 'Dasbor', icon: 'home' },
  { key: 'lahan', href: '/app/lahan', label: 'Lahan & Petak', icon: 'map' },
  { key: 'unggah', href: '/app/unggah', label: 'Unggah Foto Drone', icon: 'upload' },
  { key: 'analisis', href: '/app/analisis', label: 'Riwayat Analisis', icon: 'clock' },
  { key: 'kelompok', href: '/app/kelompok', label: 'Kelompok Tani', icon: 'users' },
  { key: 'profil', href: '/app/profil', label: 'Profil & Pengaturan', icon: 'user' },
];

export const ADMIN_NAV_ITEMS = [
  { key: 'users', href: '/admin/users', label: 'Pengguna', icon: 'users' },
  { key: 'content', href: '/admin/content', label: 'Konten & Pengaturan', icon: 'shield' },
  { key: 'reports', href: '/admin/reports', label: 'Laporan', icon: 'chart' },
  { key: 'audit-log', href: '/admin/audit-log', label: 'Log Audit', icon: 'clock' },
  { key: 'back', href: '/app/dasbor', label: 'Kembali ke Aplikasi', icon: 'home' },
];
export const ADMIN_LINK = { key: 'admin', href: '/admin/users', label: 'Admin', icon: 'shield' };
export const isAdminArea = (pathname) => /^\/admin(\/|$)/.test(pathname);

export function activeItem(pathname) {
  const m = /^\/(app|admin)\/([^/]+)(?:\/|$)/.exec(pathname);
  const items = m?.[1] === 'admin' ? ADMIN_NAV_ITEMS.filter((i) => i.key !== 'back') : NAV_ITEMS;
  return items.find((i) => i.key === m?.[2])?.key ?? null;
}

export function navItemsFor(pathname, role) {
  if (isAdminArea(pathname)) return ADMIN_NAV_ITEMS;
  if (role !== 'admin') return NAV_ITEMS;
  return [...NAV_ITEMS.slice(0, -1), ADMIN_LINK, NAV_ITEMS.at(-1)]; // 'profil' stays last
}

export const modeMessage = (mode) => `Mode ${mode === 'professional' ? 'Profesional' : 'Amatir'} aktif.`;

const MODES = [['amateur', 'Amatir'], ['professional', 'Profesional']];
const currentMode = () => document.documentElement.dataset.mode;

function notifyMode(mode) {
  applyMode(mode);
  document.dispatchEvent(new CustomEvent('sawahku:mode', { detail: { mode } }));
}

let saving = false;
export async function setMode(mode) {
  const prev = currentMode();
  if (mode === prev || saving) return; // one save at a time, so a failed revert cannot desync the toggle
  saving = true;
  document.dispatchEvent(new CustomEvent('sawahku:mode', { detail: { mode: prev } })); // refresh disabled state
  notifyMode(mode);
  try {
    await api('/api/me', { method: 'PATCH', json: { ui_mode: mode } });
    toast(modeMessage(mode));
  } catch (err) {
    notifyMode(prev);
    toast(apiErrorText(err), 'd');
  } finally {
    saving = false;
    document.dispatchEvent(new CustomEvent('sawahku:mode', { detail: { mode: currentMode() } }));
  }
}

async function logout(button) {
  button.disabled = true;
  try {
    await api('/api/auth/logout', { method: 'POST' });
  } catch (err) {
    button.disabled = false;
    button.closest('dialog')?.close(); // the modal drawer would hide the toast
    toast(apiErrorText(err), 'd');
    return;
  }
  clearPreauth();
  sessionStorage.removeItem(RESET_KEY);
  sessionStorage.removeItem(RESET_MASK_KEY);
  location.assign('/auth/login');
}

const HOME_CRUMB = { label: 'Dasbor', href: '/app/dasbor' };
export const crumbItems = (items) => (['Dasbor', 'Admin'].includes(items[0]?.label) ? items : [HOME_CRUMB, ...items]);

// First child of #main; pages render into their own containers and never replace #main's children.
export function setBreadcrumb(items) {
  const all = crumbItems(items);
  const last = all.length - 1;
  const nav = h('nav', { class: 'crumbs', 'aria-label': 'Lokasi halaman' }, h('ol', {}, all.map((it, i) =>
    h('li', {}, i === last || !it.href ? h('span', { 'aria-current': i === last ? 'page' : false }, it.label)
      : h('a', { href: it.href }, it.label)))));
  const main = document.getElementById('main');
  main.querySelector(':scope > nav.crumbs')?.remove();
  main.prepend(nav);
}

const navList = (active, items) => h('ul', { class: 'nav-list' }, items.map((i) =>
  h('li', {}, h('a', { href: i.href, 'aria-current': i.key === active ? 'page' : false }, icon(i.icon), i.label))));

const logoutButton = () => h('button', { type: 'button', class: 'nav-out', onclick: (e) => logout(e.currentTarget) },
  icon('logout'), 'Keluar');

const logo = () => h('a', { class: 'logo', href: '/app/dasbor' },
  h('img', { src: '/img/logo.svg', alt: '', width: 32, height: 32 }), 'Sawahku');

function buildNav(active, items) {
  const side = document.getElementById('shell-nav');
  side.className = 'side on-dark';
  side.append(logo(), h('nav', { 'aria-label': 'Menu aplikasi' }, navList(active, items)), logoutButton());
}

function buildDrawer(active, items, toggle) {
  const close = h('button', { type: 'button', class: 'drawer-close' }, icon('x'), 'Tutup menu');
  const drawer = h('dialog', { class: 'drawer on-dark', id: 'drawer', 'aria-label': 'Menu aplikasi' },
    h('div', { class: 'drawer-body' }, close, h('nav', { 'aria-label': 'Menu aplikasi' }, navList(active, items)), logoutButton()));
  close.addEventListener('click', () => drawer.close());
  drawer.addEventListener('click', (e) => { if (e.target === drawer || e.target.closest('a')) drawer.close(); });
  drawer.addEventListener('close', () => {
    toggle.setAttribute('aria-expanded', 'false');
    toggle.focus();
    if (document.activeElement !== toggle) document.getElementById('main').focus(); // toggle is hidden at >= 1024 px
  });
  toggle.addEventListener('click', () => {
    toggle.setAttribute('aria-expanded', 'true');
    drawer.showModal();
  });
  // The sidebar replaces the drawer from 1024 px; do not leave a modal open behind it.
  matchMedia('(min-width: 64em)').addEventListener('change', (e) => { if (e.matches && drawer.open) drawer.close(); });
  document.body.append(drawer);
}

function modeGroup() {
  const group = h('div', { class: 'mode', role: 'group', 'aria-label': 'Mode tampilan' }, MODES.map(([mode, label]) =>
    h('button', { type: 'button', 'data-mode': mode, onclick: () => setMode(mode) }, label)));
  const sync = () => {
    for (const b of group.children) {
      b.setAttribute('aria-pressed', String(b.dataset.mode === currentMode()));
      b.setAttribute('aria-disabled', String(saving)); // stays focusable; setMode ignores clicks while saving
    }
  };
  document.addEventListener('sawahku:mode', sync);
  sync();
  return group;
}

export const initials = (name) =>
  (name || '').split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0].toUpperCase()).join('') || '?';

export function updateProfileUi(profile) {
  const av = document.getElementById('shell-avatar');
  if (!av) return;
  const name = profile.nickname || profile.full_name || '';
  // name from content (WCAG 2.5.3): an aria-label would not contain the visible initials
  av.removeAttribute('aria-label');
  av.replaceChildren(
    profile.avatar_url
      ? h('img', { src: profile.avatar_url, alt: '', width: 44, height: 44 })
      : h('span', { class: 'av-ini', 'aria-hidden': 'true' }, initials(profile.full_name)),
    h('span', { class: 'av-name' }, name),
    h('span', { class: 'visually-hidden' }, name ? ', Profil & Pengaturan' : 'Profil & Pengaturan'));
}

function buildTop(active, items, withMode) {
  const label = items.find((i) => i.key === active)?.label ?? '';
  const title = document.body.dataset.title || label;
  const toggle = h('button', { type: 'button', class: 'menu-btn', 'aria-expanded': 'false', 'aria-controls': 'drawer' },
    icon('menu'), 'Menu');
  const top = document.getElementById('shell-top');
  top.className = 'top';
  top.append(toggle, h('h1', {}, title), ...(withMode ? [modeGroup()] : []),
    h('a', { id: 'shell-avatar', class: 'av', href: '/app/profil', 'aria-label': 'Profil & Pengaturan' }, icon('user')));
  if (title) document.title = `${title} · Sawahku`;
  buildDrawer(active, items, toggle);
}

async function load() {
  const me = await api('/api/me');
  updateProfileUi(me);
  notifyMode(me.ui_mode);
  const { prefs, push } = mergePrefs(me.preferences, loadPrefs());
  savePrefs(prefs);
  if (push) api('/api/me/preferences', { method: 'PUT', json: prefs }).catch(() => {}); // device copy still applies
  return me;
}

function init() {
  const active = activeItem(location.pathname);
  setUnauthorizedHandler(() => {
    suspendLeaveGuards();
    location.assign(`/auth/login?next=${encodeURIComponent(location.pathname + location.search + location.hash)}&sesi=habis`);
  });
  const admin = isAdminArea(location.pathname);
  const items = navItemsFor(location.pathname, null);
  buildNav(active, items);
  buildTop(active, items, !admin); // AFD 5: the mode toggle lives on /app screens only
  const me = load();
  if (!admin) {
    me.then((m) => {
      if (m.role !== 'admin') return;
      const list = navList(active, navItemsFor(location.pathname, m.role));
      for (const old of document.querySelectorAll('.nav-list')) old.replaceWith(list.cloneNode(true));
    }, () => {});
  }
  me.catch((err) => toast(apiErrorText(err), 'd'));
  return me;
}

export const ready = typeof document === 'undefined' ? undefined : init();
