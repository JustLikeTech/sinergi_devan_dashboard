// Pure logic for Profil Publik (no DOM, tested in Node): payload diff, Role / Mitra rules, avatar checks, contact rows.
export const AVATAR_MAX_BYTES = 2 * 1024 * 1024;
export const AVATAR_TYPES = ['image/jpeg', 'image/png', 'image/webp'];
export const MITRA = 'mitra_industri';

const TEXT = ['nickname', 'domicile', 'bio', 'company_name'];

export const formValues = (p) => ({
  full_name: p.full_name ?? '', username: p.username ?? '', nickname: p.nickname ?? '', domicile: p.domicile ?? '',
  bio: p.bio ?? '', user_type: p.user_type, company_name: p.company_name ?? '',
});

// Normalised value as the backend stores it: trimmed, username lower-cased, empty optional text -> null.
function clean(key, value) {
  const v = String(value ?? '').trim();
  if (key === 'username') return v.toLowerCase();
  if (key === 'user_type') return value;
  return TEXT.includes(key) ? v || null : v;
}

export function profileDiff(loaded, current) {
  const before = formValues(loaded);
  const out = {};
  for (const key of Object.keys(before)) {
    if (key === 'company_name' && current.user_type !== MITRA) continue;
    const next = clean(key, current[key]);
    if (next !== clean(key, before[key])) out[key] = next;
  }
  return out;
}

// null | 'needs_contact' | 'company_required' (only when switching to Mitra Industri).
export function roleProblem(loaded, current) {
  if (current.user_type !== MITRA) return null;
  if (loaded.user_type !== MITRA && !(loaded.email_verified && loaded.phone_verified)) return 'needs_contact';
  if (!String(current.company_name ?? '').trim()) return 'company_required';
  return null;
}

const EXT_TYPES = { jpg: 'image/jpeg', jpeg: 'image/jpeg', png: 'image/png', webp: 'image/webp' };

// Some phones leave file.type empty: fall back to the extension.
export function checkAvatarFile(file) {
  const type = file.type || EXT_TYPES[String(file.name ?? '').split('.').pop().toLowerCase()];
  if (!AVATAR_TYPES.includes(type)) return 'Foto harus berformat JPG, PNG, atau WebP';
  if (file.size > AVATAR_MAX_BYTES) return 'Ukuran foto maksimal 2 MB';
  return null;
}

export function contactRows(p) {
  const row = (kind, label, value, verified) => ({
    kind, label, value: value || 'Belum diisi', verified: Boolean(value) && verified,
    action: !value ? 'add' : verified ? 'change' : 'verify',
  });
  return [row('email', 'Email', p.email, p.email_verified), row('phone', 'WhatsApp', p.masked_phone, p.phone_verified)];
}

export const contactDone = (kind) => (kind === 'email' ? 'Email terverifikasi.' : 'Nomor WhatsApp terverifikasi.');

export const PASSWORD_MISMATCH = 'Kata sandi baru tidak sama. Ketik ulang di kedua kolom.';
export const passwordMismatch = (a, b) => (a === b ? null : PASSWORD_MISMATCH);
