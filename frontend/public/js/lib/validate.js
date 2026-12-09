export const USERNAME_RE = /^[a-z0-9._]{3,20}$/;

export function normalizePhone(raw) {
  let d = String(raw).replace(/[\s-]/g, '');
  if (d.startsWith('+62')) d = d.slice(1);
  else if (d.startsWith('0')) d = `62${d.slice(1)}`;
  return /^62[1-9][0-9]{7,12}$/.test(d) ? `+${d}` : null;
}

export function passwordRules(pw) {
  return {
    length: pw.length >= 8,
    upper: /[A-Z]/.test(pw),
    lower: /[a-z]/.test(pw),
    digit: /[0-9]/.test(pw),
    symbol: /[!-/:-@[-`{-~]/.test(pw), // ASCII punctuation, as Python string.punctuation
  };
}

export function passwordStrength(pw) {
  if (!Object.values(passwordRules(pw)).every(Boolean)) return 'lemah';
  return pw.length >= 12 ? 'kuat' : 'sedang';
}

export function parseCode(text) {
  const s = String(text).replace(/[\s-]/g, '');
  return /^[0-9]{6}$/.test(s) ? s : null;
}

export function safeNext(next) {
  const ok = typeof next === 'string' && /^\/(app|admin)\/[A-Za-z0-9\-_/#?=&.%]+$/.test(next)
    && !next.includes('//') && !next.includes('\\') && !next.includes('..');
  return ok ? next : '/app/dasbor';
}
