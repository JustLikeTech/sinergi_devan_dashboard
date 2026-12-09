// Registrasi Akun: role-dependent fields, live validation, hand-off to the code page.
import '../lib/consent.js';
import { api, ApiError } from '../lib/api.js';
import { savePreauth } from '../lib/preauth.js';
import { fieldsFor, liveError, validateRegister, registerPayload, registerOutcome, takenField } from '../lib/register-flow.js';
import { enhancePasswordField } from '../components/password-field.js';
import { h, showFieldErrors, clearFieldErrors, showApiError, setBusy, isBusy, confirmLeave } from '../lib/ui.js';

if (typeof document !== 'undefined') {
  const form = document.getElementById('register-form');
  const submit = document.getElementById('submit');
  const ALL = ['username', 'email', 'phone', 'company_name'];
  let submitted = false;

  const userType = () => form.querySelector('[name=user_type]:checked').value;
  const values = () => ({
    user_type: userType(),
    ...Object.fromEntries([...ALL, 'full_name', 'password'].map((n) => [n, form[n].value])),
    age_confirmed: form.age_confirmed.checked,
  });

  function setError(input, message) {
    const err = document.getElementById(`${input.id}-error`);
    const ids = new Set((input.getAttribute('aria-describedby') || '').split(' ').filter(Boolean));
    if (message) {
      input.setAttribute('aria-invalid', 'true');
      err.textContent = message;
      ids.add(err.id);
    } else {
      input.removeAttribute('aria-invalid');
      err.textContent = '';
      ids.delete(err.id);
    }
    err.hidden = !message;
    if (ids.size) input.setAttribute('aria-describedby', [...ids].join(' '));
    else input.removeAttribute('aria-describedby');
  }

  function applyRole() {
    const shown = fieldsFor(userType());
    for (const name of ALL) {
      const on = shown.includes(name);
      form[name].disabled = !on;
      document.getElementById(`g-${name}`).hidden = !on;
      if (!on) setError(form[name], '');
    }
  }
  form.addEventListener('change', (e) => { if (e.target.name === 'user_type') applyRole(); });
  applyRole();

  enhancePasswordField(form.password);

  const touched = new Set();
  const live = (input, blur) => {
    const msg = liveError(input.name, input.value, input.validity.valid,
      { touched: touched.has(input.name), blur, invalid: input.hasAttribute('aria-invalid') });
    if (msg !== undefined) setError(input, msg);
  };
  for (const name of [...ALL, 'full_name', 'password']) {
    const input = form[name];
    let t = null;
    input.addEventListener('input', () => { clearTimeout(t); t = setTimeout(() => live(input, false), 300); });
    input.addEventListener('blur', () => {
      clearTimeout(t);
      touched.add(name);
      if (name === 'username') input.value = input.value.trim().toLowerCase();
      live(input, true);
    });
  }
  form.age_confirmed.addEventListener('change', () => { if (form.age_confirmed.checked) setError(form.age_confirmed, ''); });

  form.addEventListener('submit', async (e) => {
    e.preventDefault();
    if (isBusy(submit)) return;
    clearFieldErrors(form);
    form.querySelector('[data-form-alert]').hidden = true;
    const v = values();
    const errors = validateRegister(v, { email: form.email.validity.valid });
    if (errors.length) { showFieldErrors(form, errors); return; }
    setBusy(submit, true);
    try {
      const res = await api('/api/auth/register', { method: 'POST', json: registerPayload(v) });
      submitted = true;
      const out = registerOutcome(res);
      if (out.kind === 'verify') {
        savePreauth(out.preauth);
        location.assign('/auth/verify-code');
      } else {
        location.assign('/app/dasbor');
      }
    } catch (err) {
      setBusy(submit, false);
      const field = err instanceof ApiError ? takenField(err) : null;
      if (field) {
        showFieldErrors(form, [{ field, detail: err.detail }]);
        document.getElementById(`${field}-error`).append(' ', h('a', { href: '/auth/login' }, 'Masuk'));
      } else {
        showApiError(form, err);
      }
    }
  });

  confirmLeave(() => !submitted && [...form.querySelectorAll('input:not([type=radio]):not([type=checkbox])')].some((i) => i.value !== ''));
}
