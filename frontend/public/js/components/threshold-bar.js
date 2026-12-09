// NDVI range bar: class names always in text; Profesional adds boundary numbers and editable lower bounds.
// Fills the markup of #threshold-bar (segments ol, form with #th-inputs, #th-msg alert); rebuilt on every call.
import { h, showAlert, apiErrorText } from '../lib/ui.js';
import { formatDecimal } from '../lib/format.js';
import { barSegments, thresholdInputs, checkBounds } from '../lib/thresholds.js';

// numbers: show boundary numbers (Profesional); editable: also the inputs. classes: [{code, label_id, color_hex, ndvi_min}] high -> low. onApply(lowerBounds) / onReset() return promises.
export function renderThresholdBar(container, { thresholds, classes, editable, numbers = editable, onApply, onReset }) {
  const q = (sel) => container.querySelector(sel);
  const msg = q('#th-msg');
  msg.hidden = true;
  q('#th-segs').replaceChildren(...barSegments(thresholds, classes).map((s) => {
    const fill = h('div', { class: 'th-fill' });
    fill.style.backgroundColor = s.color;
    const li = h('li', {}, fill, h('span', {}, s.label),
      numbers && h('span', { class: 'th-num' }, `mulai ${formatDecimal(thresholds[s.code], 2)}`));
    li.style.flex = `${s.widthPct} 1 0`;
    return li;
  }));
  const form = q('#th-form');
  form.hidden = !editable;
  if (!editable) return;
  const specs = thresholdInputs(classes);
  q('#th-inputs').replaceChildren(...specs.map((sp) => h('div', { class: 'fld' },
    h('label', { for: sp.name }, `Batas bawah ${sp.label}`),
    h('input', { id: sp.name, name: sp.name, type: 'number', step: sp.step, min: sp.min, max: sp.max, value: sp.value, inputmode: 'decimal' }))));

  async function run(e, job) {
    const btn = e.currentTarget; // before any await
    if (btn.getAttribute('aria-disabled') === 'true') return;
    btn.setAttribute('aria-disabled', 'true');
    msg.hidden = true;
    try {
      await job();
      btn.focus(); // inputs were rebuilt; keep focus on the control just used
    } catch (err) {
      showAlert(msg, 'd', 'Batas belum bisa diterapkan', apiErrorText(err));
      msg.focus();
    } finally {
      btn.removeAttribute('aria-disabled');
    }
  }
  form.onsubmit = (e) => {
    e.preventDefault();
    const entries = specs.map((sp) => ({ code: sp.name.slice(3), lo: form.elements[sp.name].valueAsNumber }));
    const problem = checkBounds(entries);
    if (problem) { // same message the server would send; nothing is requested
      showAlert(msg, 'd', 'Batas belum bisa diterapkan', problem);
      msg.focus();
      return;
    }
    return run({ currentTarget: q('#th-apply') }, () => onApply(Object.fromEntries(entries.map((x) => [x.code, x.lo]))));
  };
  q('#th-reset').onclick = (e) => run(e, onReset);
}
