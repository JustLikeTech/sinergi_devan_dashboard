// Six-box one-time code input. Paste, autofill ("123 456", "123-456") and typing all end in the same six digits.
import { h } from '../lib/ui.js';
import { otpDigits, otpBoxAttrs } from '../lib/auth-flow.js';

// onComplete fires on paste/autofill always, and on typing the 6th digit unless submitOnType is false.
export function createOtpInput(container, { onComplete, submitOnType = true } = {}) {
  const boxes = Array.from({ length: 6 }, (_, i) => h('input', otpBoxAttrs(i)));
  const value = () => boxes.map((b) => b.value).join('');
  const done = () => { if (value().length === 6) onComplete?.(value()); };
  const fill = (text) => {
    const d = otpDigits(text);
    if (!d) return; // letters only: keep what is typed
    boxes.forEach((b, i) => { b.value = d[i] ?? ''; });
    boxes[Math.min(d.length, 5)].focus();
    done();
  };

  boxes.forEach((b, i) => {
    b.addEventListener('input', () => {
      if (b.value.length > 1) { // autofill delivers the whole code at once
        const whole = b.value;
        if (!otpDigits(whole)) b.value = '';
        else fill(whole);
        return;
      }
      b.value = otpDigits(b.value);
      if (b.value && i < 5) boxes[i + 1].focus();
      if (submitOnType) done();
    });
    b.addEventListener('paste', (e) => { e.preventDefault(); fill(e.clipboardData?.getData('text') ?? ''); });
    b.addEventListener('focus', () => b.select());
    // Android Gboard sends key "Unidentified" for Backspace; only beforeinput tells it was a delete.
    b.addEventListener('beforeinput', (e) => {
      if (e.inputType === 'deleteContentBackward' && !b.value && i > 0) { e.preventDefault(); boxes[i - 1].value = ''; boxes[i - 1].focus(); }
    });
    b.addEventListener('keydown', (e) => {
      if (e.key === 'Backspace' && !b.value && i > 0) { e.preventDefault(); boxes[i - 1].value = ''; boxes[i - 1].focus(); }
      else if (e.key === 'ArrowLeft' && i > 0) { e.preventDefault(); boxes[i - 1].focus(); }
      else if (e.key === 'ArrowRight' && i < 5) { e.preventDefault(); boxes[i + 1].focus(); }
    });
  });

  container.replaceChildren(h('fieldset', { class: 'otp' }, h('legend', {}, 'Kode verifikasi (6 angka)'), h('div', { class: 'otp-row' }, boxes)));
  return {
    value,
    clear() { boxes.forEach((b) => { b.value = ''; }); },
    focus() { boxes[0].focus(); },
  };
}
