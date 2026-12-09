// Pure helpers for the admin screens: queries, permitted actions, setting forms, labels for rows.
import { ApiError } from './api.js';
import { formatDateWib } from './format.js';
import { AUDIT_ACTION_LABEL, ENTITY_LABEL, ROLE_LABEL, STATUS_LABEL, USER_STATUS_LABEL, USER_TYPE_LABEL } from './labels.js';
import { stateForError } from './view-state.js';

export const ADMIN_FORBIDDEN = { kind: 'forbidden', title: 'Akses ditolak', body: 'Halaman ini hanya untuk admin.' };
export const adminState = (err) => (err instanceof ApiError && err.status === 403 ? ADMIN_FORBIDDEN : stateForError(err));

const query = (page, limit, params) => {
  const p = new URLSearchParams({ page, limit });
  for (const [k, v] of Object.entries(params)) if (v !== '' && v != null) p.set(k, v);
  return `?${p}`;
};
export const userQuery = ({ q, status, user_type, role }, page, limit) => query(page, limit, { q, status, user_type, role });
export const auditQuery = ({ action, actor_id }, page, limit) => query(page, limit, { action, actor_id });

export function filtersFromSearch(search) {
  const p = new URLSearchParams(search);
  const pick = (key, allowed) => (Object.hasOwn(allowed, p.get(key)) ? p.get(key) : '');
  return { q: p.get('q') ?? '', status: pick('status', USER_STATUS_LABEL), user_type: pick('user_type', USER_TYPE_LABEL),
    role: pick('role', ROLE_LABEL) };
}

export function userActions(user, me) {
  const other = user.id !== me.id;
  return {
    suspend: user.status !== 'suspended' && other,
    restore: user.status === 'suspended' && other,
    reset: user.role !== 'admin',
    promote: user.role === 'user' && user.status === 'active' && other,
    demote: user.role === 'admin' && other,
  };
}

export const USER_COLUMNS = ['Nama', 'Nama pengguna', 'Peran', 'Akses', 'Status', 'Kontak', 'Terakhir masuk', 'Aksi'];
export const userRow = (u) => ({
  id: u.id,
  cells: [u.full_name || '–', u.username || '–', USER_TYPE_LABEL[u.user_type] ?? u.user_type, ROLE_LABEL[u.role] ?? u.role,
    USER_STATUS_LABEL[u.status] ?? u.status, u.email || u.phone || '–', formatDateWib(u.last_login_at) || 'Belum pernah', ''],
});

const num = (name, label, min, max) => ({ name, label, type: 'number', min, max });
const int = (name, label, min, max) => ({ name, label, type: 'int', min, max });
export const SETTING_FORMS = [ // order = order on the page; keys must stay within backend SETTING_RULES (R97)
  { key: 'dashboard_alert_rules', title: 'Aturan peringatan dasbor', fields: [
    num('damaged_pct_above', 'Peringatkan bila luas rusak di atas (%)', 0, 100),
    num('damaged_pct_increase', 'Peringatkan bila luas rusak naik lebih dari (poin %)', 0, 100)] },
  { key: 'max_upload_mb', title: 'Batas ukuran foto JPEG', fields: [int(null, 'Ukuran maksimal (MB)', 1, 30)] },
  { key: 'max_batch_files', title: 'Batas foto per batch', fields: [int(null, 'Jumlah foto maksimal', 1, 50)] },
  { key: 'default_tile_overlap_px', title: 'Tumpang tindih tile bawaan', fields: [int(null, 'Tumpang tindih (px)', 0, 128)] },
  { key: 'lockout', title: 'Penguncian akun', fields: [
    int('max_failures', 'Gagal masuk sebelum dikunci', 1, 20),
    int('window_minutes', 'Jendela hitung (menit)', 1, 1440),
    int('lock_minutes', 'Lama penguncian (menit)', 1, 1440)] },
  { key: 'otp', title: 'Kode verifikasi WhatsApp', fields: [
    int('ttl_seconds', 'Masa berlaku kode (detik)', 60, 900),
    int('resend_seconds', 'Jeda kirim ulang (detik)', 30, 600),
    int('max_sends_per_hour', 'Pengiriman maksimal per jam', 1, 20)] },
  { key: 'trusted_device_days', title: 'Perangkat tepercaya', fields: [int(null, 'Lama percaya (hari)', 1, 90)] },
];
export const READONLY_SETTINGS = ['legal_versions', 'map_tile_url'];

const comma = (x) => String(x).replace('.', ',');

export function settingValue(form, raw) {
  const out = {};
  for (const f of form.fields) {
    const s = String(raw[f.name ?? 'value'] ?? '').trim().replace(',', '.');
    const isInt = f.type === 'int';
    if (!(isInt ? /^\d+$/ : /^-?\d+(\.\d+)?$/).test(s)) {
      return { error: isInt && s !== '' && Number.isFinite(Number(s)) ? 'Isi dengan bilangan bulat.' : 'Isi dengan angka.', name: f.name };
    }
    const n = Number(s);
    if (n < f.min || n > f.max) return { error: `Nilai harus antara ${comma(f.min)} dan ${comma(f.max)}.`, name: f.name };
    out[f.name ?? 'value'] = n;
  }
  return { value: form.fields[0].name === null ? out.value : out };
}

export const settingInputs = (form, value) => form.fields.map((f) => ({
  id: `set-${form.key}-${f.name ?? 'value'}`, name: f.name, label: f.label,
  value: comma((f.name === null ? value : value?.[f.name]) ?? ''), min: f.min, max: f.max, step: f.type === 'int' ? '1' : '0.1',
}));

export const AUDIT_COLUMNS = ['Waktu', 'Pelaku', 'Aksi', 'Objek', 'Rincian', 'IP'];

export function auditDetailText(a) {
  const d = a.details;
  if (!d) return '';
  if (a.action === 'status_change') return `${USER_STATUS_LABEL[d.from] ?? d.from} → ${USER_STATUS_LABEL[d.to] ?? d.to}`;
  if (a.action === 'role_change') return `${ROLE_LABEL[d.from] ?? d.from} → ${ROLE_LABEL[d.to] ?? d.to}`;
  if (a.action === 'setting_change') return `${d.key}: ${JSON.stringify(d.from)} → ${JSON.stringify(d.to)}`;
  if (a.action === 'admin_view' && d.view === 'analyses') return 'daftar analisis';
  return '';
}

export const auditRow = (a) => ({
  id: a.id,
  cells: [formatDateWib(a.created_at) || '–',
    a.actor_username ? `@${a.actor_username}` : (a.actor_id ? `Pengguna #${a.actor_id}` : 'Sistem'),
    AUDIT_ACTION_LABEL[a.action] ?? a.action,
    a.entity ? `${ENTITY_LABEL[a.entity] ?? a.entity}${a.entity_id == null ? '' : ` #${a.entity_id}`}` : '–',
    auditDetailText(a) || '–', a.ip || '–'],
});

const rows = (labels, counts) => Object.entries(labels).map(([k, label]) => ({ label, value: String(counts?.[k] ?? 0) }));
export const reportSections = (s) => [
  { title: 'Pengguna', rows: [{ label: 'Total pengguna', value: String(s.users?.total ?? 0) },
    { label: 'Admin', value: String(s.users?.admins ?? 0) }, ...rows(USER_STATUS_LABEL, s.users?.by_status),
    ...rows(USER_TYPE_LABEL, s.users?.by_type)] },
  { title: 'Lahan', rows: [{ label: 'Lahan aktif', value: String(s.fields ?? 0) }] },
  { title: 'Analisis', rows: [...rows(STATUS_LABEL, s.analyses?.by_status),
    { label: 'Diantrekan 7 hari terakhir', value: String(s.analyses?.last_7_days ?? 0) }] },
  { title: 'Permintaan hapus akun', rows: [{ label: 'Permintaan terbuka', value: String(s.delete_requests ?? 0) }] },
];
