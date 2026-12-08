// Entry for Beranda and the legal pages.
import '../lib/consent.js';
import { toast } from '../lib/ui.js';

export function verifyToast(search) {
  const v = new URLSearchParams(search).get('email_verified');
  if (v === '1') return { message: 'Email berhasil diverifikasi.', kind: 'ok' };
  if (v === '0') return { message: 'Tautan verifikasi tidak valid atau sudah kedaluwarsa.', kind: 'd' };
  return null;
}

if (typeof document !== 'undefined') {
  const t = verifyToast(location.search);
  if (t) {
    toast(t.message, t.kind);
    const params = new URLSearchParams(location.search);
    params.delete('email_verified');
    const q = params.toString();
    history.replaceState(null, '', location.pathname + (q ? '?' + q : '') + location.hash);
  }
}
