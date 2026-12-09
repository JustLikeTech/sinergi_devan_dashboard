import { ApiError, SERVER_MSG } from './api.js';

const SVG_NS = 'http://www.w3.org/2000/svg';

export function h(tag, attrs = {}, ...children) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === false || v == null) continue;
    if (k.startsWith('on') && typeof v === 'function') el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === 'class') el.className = v;
    else if (k === 'text') el.textContent = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) {
    if (c == null || c === false) continue;
    el.append(typeof c === 'string' || typeof c === 'number' ? document.createTextNode(String(c)) : c);
  }
  return el;
}

export function icon(name) {
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('class', 'ic');
  svg.setAttribute('aria-hidden', 'true');
  svg.setAttribute('focusable', 'false');
  const use = document.createElementNS(SVG_NS, 'use');
  use.setAttribute('href', `/img/icons.svg#${name}`);
  svg.append(use);
  return svg;
}

let toastTimer = null;
export function toast(message, kind = 'ok') {
  let el = document.getElementById('toast');
  if (!el) {
    el = h('div', { id: 'toast', role: 'status', 'aria-live': 'polite' });
    document.body.append(el);
  }
  el.className = `toast toast-${kind}`;
  el.textContent = message;
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, 4000);
}

function errorFor(input) {
  return document.getElementById(`${input.id}-error`);
}

export function clearFieldErrors(form) {
  form.querySelector('.error-summary')?.remove();
  for (const input of form.querySelectorAll('[aria-invalid]')) {
    input.removeAttribute('aria-invalid');
    const err = errorFor(input);
    if (err) {
      err.textContent = '';
      err.hidden = true;
      const ids = (input.getAttribute('aria-describedby') || '').split(' ').filter((i) => i && i !== err.id);
      if (ids.length) input.setAttribute('aria-describedby', ids.join(' '));
      else input.removeAttribute('aria-describedby');
    }
  }
}

export function showFieldErrors(form, errors, fieldMap = {}) {
  clearFieldErrors(form);
  const links = [];
  let first = null;
  for (const e of errors || []) {
    const name = fieldMap[e.field] || e.field;
    const input = form.querySelector(`[name="${CSS.escape(name)}"]`);
    if (!input) continue;
    input.setAttribute('aria-invalid', 'true');
    const err = errorFor(input);
    if (err) {
      err.textContent = e.detail;
      err.hidden = false;
      const ids = new Set((input.getAttribute('aria-describedby') || '').split(' ').filter(Boolean));
      ids.add(err.id);
      input.setAttribute('aria-describedby', [...ids].join(' '));
    }
    links.push(h('li', {}, h('a', { href: `#${input.id}` }, e.detail)));
    first ||= input;
  }
  if (!first) return 0;
  form.prepend(h('div', { class: 'error-summary alert alert-d', role: 'alert', tabindex: '-1' },
    h('p', {}, h('strong', {}, 'Ada kolom yang perlu diperbaiki')), h('ul', {}, links)));
  first.focus();
  return links.length;
}

export const apiErrorText = (err) => (err instanceof ApiError ? err.detail : SERVER_MSG);

// Field errors when every one maps to an input; otherwise one alert with the message, so the user never sees nothing.
export function showApiError(form, err, fieldMap = {}) {
  clearFieldErrors(form); // a resubmit starts clean
  let el = form.querySelector('[data-form-alert]');
  if (el) el.hidden = true;
  const n = err instanceof ApiError && err.errors?.length ? showFieldErrors(form, err.errors, fieldMap) : 0;
  if (n > 0 && n === err.errors.length) return;
  if (!el) {
    el = h('div', { 'data-form-alert': true, hidden: true });
    form.prepend(el);
  }
  showAlert(el, 'd', apiErrorText(err));
}

export function showAlert(el, kind, title, body = '') {
  el.className = `alert alert-${kind}`;
  el.replaceChildren(h('p', {}, h('strong', {}, title)), ...(body ? [h('p', {}, body)] : []));
  el.setAttribute('role', kind === 'd' ? 'alert' : 'status');
  el.hidden = false;
}

// aria-disabled, not disabled: the focused button keeps focus. It does not stop clicks: callers start with `if (isBusy(btn)) return;`.
export const isBusy = (button) => button.getAttribute('aria-busy') === 'true';

export function setBusy(button, busy) {
  if (busy && !isBusy(button)) {
    button.dataset.label = button.textContent;
    button.textContent = 'Memproses…';
  } else if (!busy && button.dataset.label !== undefined) {
    button.textContent = button.dataset.label;
  }
  button.setAttribute('aria-disabled', String(busy));
  button.setAttribute('aria-busy', String(busy));
}

let guardsSuspended = false;
export function confirmLeave(isDirty) {
  const handler = (e) => {
    if (!guardsSuspended && isDirty()) {
      e.preventDefault();
      e.returnValue = '';
    }
  };
  window.addEventListener('beforeunload', handler);
  return () => window.removeEventListener('beforeunload', handler);
}

// Called before a redirect the user did not ask for (session expiry), so no "Leave site?" prompt blocks it.
export function suspendLeaveGuards() {
  guardsSuspended = true;
}

export function stateCard({ kind, title, body = '', action = null }) {
  const act = action && (action.href
    ? h('a', { class: 'btn', href: action.href }, action.label)
    : h('button', { type: 'button', class: 'btn', onclick: action.onClick }, action.label));
  return h('section', { class: `state state-${kind}`, role: 'status' },
    icon(['forbidden', 'error', 'offline'].includes(kind) ? 'alert' : 'info'),
    h('h2', {}, title), body && h('p', {}, body), act);
}

// The one dialog pattern: native showModal() (focus trap and Esc by the browser), focus back to the opener on close.
export function openDialog({ title, body, actions, onClose }) {
  const opener = document.activeElement;
  const id = `dlg-${Math.random().toString(36).slice(2, 8)}`;
  const err = h('div', { class: 'modal-err', hidden: true });
  const buttons = actions.map((a) => h('button', {
    type: 'button', class: `btn ${a.kind || ''}`.trim(), autofocus: a.autofocus,
    onclick: (e) => { if (busy) return; active = e.currentTarget; a.onClick(ctx); },
  }, a.label));
  const dialog = h('dialog', { class: 'modal', 'aria-labelledby': `${id}-t` },
    h('h2', { id: `${id}-t` }, title), body, err, h('div', { class: 'row-actions' }, buttons));
  let busy = false;
  let active = null;
  const ctx = {
    dialog,
    close: () => { if (!busy) dialog.close(); },
    setError(e) {
      if (!e) { err.hidden = true; return; }
      err.replaceChildren(h('p', { role: 'alert' }, typeof e === 'string' ? e : apiErrorText(e)));
      err.hidden = false;
      (active || buttons[0])?.focus(); // after a failed action focus returns to its button
    },
    setBusy(b) {
      busy = b;
      // aria-disabled, not disabled: the focused button keeps focus (clicks are ignored while busy).
      for (const btn of buttons) btn.setAttribute('aria-disabled', String(b));
      if (active) {
        active.setAttribute('aria-busy', String(b));
        if (b) { active.dataset.label = active.textContent; active.textContent = 'Memproses…'; }
        else if (active.dataset.label !== undefined) active.textContent = active.dataset.label;
      }
    },
  };
  dialog.addEventListener('cancel', (e) => { if (busy) e.preventDefault(); });
  dialog.addEventListener('keydown', (e) => { if (busy && e.key === 'Escape') e.preventDefault(); });
  dialog.addEventListener('close', () => {
    if (busy) { dialog.showModal(); return; } // Chrome closes on a second Esc even when cancel was prevented
    dialog.remove();
    if (opener?.isConnected) opener.focus();
    onClose?.();
  });
  document.body.append(dialog);
  dialog.showModal();
  return ctx;
}

if (typeof document !== 'undefined') {
  const banner = h('div', { id: 'offline-banner', class: 'offline-banner', role: 'status', hidden: true },
    'Anda sedang offline. Sawahku butuh data seluler atau Wi-Fi.');
  const mount = () => document.body.prepend(banner);
  if (document.body) mount();
  else document.addEventListener('DOMContentLoaded', mount);
  banner.hidden = navigator.onLine !== false;
  window.addEventListener('offline', () => { banner.hidden = false; });
  window.addEventListener('online', () => { banner.hidden = true; });
}
