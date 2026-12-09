// Show/hide toggle, strength meter and live rule list for a password input (R57).
import { passwordRules, passwordStrength } from '../lib/validate.js';
import { h, icon } from '../lib/ui.js';

const RULES = [
  ['length', 'Minimal 8 karakter'],
  ['upper', 'Huruf besar (A–Z)'],
  ['lower', 'Huruf kecil (a–z)'],
  ['digit', 'Angka (0–9)'],
  ['symbol', 'Simbol (mis. # ! @)'],
];
const LEVEL = { lemah: 'Lemah', sedang: 'Sedang', kuat: 'Kuat' };

export function enhancePasswordField(input, { rules = true } = {}) {
  const box = input.closest('.inp');
  const toggle = h('button', { type: 'button', class: 'btn', 'aria-controls': input.id }, 'Tampilkan');
  box.append(toggle);
  toggle.addEventListener('click', () => {
    const show = input.type === 'password';
    input.type = show ? 'text' : 'password';
    toggle.textContent = show ? 'Sembunyikan' : 'Tampilkan';
  });
  if (!rules) return;

  const meter = h('p', { id: `${input.id}-meter`, class: 'pw-meter', 'aria-live': 'polite' });
  const bar = h('span', { class: 'pw-bar', 'aria-hidden': 'true' }, h('i'), h('i'), h('i'));
  const items = RULES.map(([key, label]) => h('li', { 'data-key': key }, icon('x'), label, h('span', { class: 'visually-hidden' })));
  const list = h('ul', { id: `${input.id}-rules`, class: 'pw-rules' }, items);
  box.after(meter, bar, list);

  const ids = new Set((input.getAttribute('aria-describedby') || '').split(' ').filter(Boolean));
  ids.add(meter.id).add(list.id);
  input.setAttribute('aria-describedby', [...ids].join(' '));

  const render = () => {
    const level = passwordStrength(input.value);
    const ok = passwordRules(input.value);
    meter.hidden = bar.hidden = !input.value;
    meter.textContent = `Kekuatan kata sandi: ${LEVEL[level]}`;
    bar.dataset.level = level;
    for (const li of items) {
      const met = ok[li.dataset.key];
      li.dataset.ok = String(met);
      li.lastChild.textContent = met ? ' (terpenuhi)' : ' (belum terpenuhi)';
      li.firstChild.firstChild.setAttribute('href', `/img/icons.svg#${met ? 'check' : 'x'}`);
    }
  };
  input.addEventListener('input', render);
  render();
}
