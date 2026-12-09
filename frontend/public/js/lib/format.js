const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des'];
const pad = (n) => String(n).padStart(2, '0');

// UTC + 7 h by arithmetic: Indonesia has no DST, and Intl time-zone data is not guaranteed.
export function formatDateWib(iso) {
  if (iso == null || Number.isNaN(new Date(iso).getTime())) return '';
  const d = new Date(new Date(iso).getTime() + 7 * 3600 * 1000);
  return `${pad(d.getUTCDate())} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}, ${pad(d.getUTCHours())}.${pad(d.getUTCMinutes())} WIB`;
}

export const formatDecimal = (x, digits = 2) => Number.isFinite(x) ? x.toFixed(digits).replace('.', ',') : '';
export const formatPct = (x, digits = 1, empty = '') => (Number.isFinite(x) ? `${formatDecimal(x, digits)}%` : empty);

export function formatCountdown(seconds) {
  const s = Number.isFinite(seconds) ? Math.max(0, Math.floor(seconds)) : 0;
  return `${pad(Math.floor(s / 60))}:${pad(s % 60)}`;
}

export const formatHa = (x, digits = 2) => (Number.isFinite(x) ? `${formatDecimal(x, digits)} ha` : '–');

const wibDay = (ms) => Math.floor((ms + 7 * 3600 * 1000) / 86400000);

// 'YYYY-MM-DD' has no time zone, so it is shown as is; a timestamp is shown as its WIB date.
export function formatDateOnly(value) {
  if (typeof value !== 'string') return '';
  const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (m) return `${m[3]} ${MONTHS[Number(m[2]) - 1]} ${m[1]}`;
  const t = new Date(value).getTime();
  if (Number.isNaN(t)) return '';
  const d = new Date(t + 7 * 3600 * 1000);
  return `${pad(d.getUTCDate())} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
}

export function formatBytes(n) {
  if (!Number.isFinite(n)) return '';
  return n >= 1048576 - 512 ? `${formatDecimal(n / 1048576, 1)} MB` : `${Math.round(n / 1024)} KB`;
}

export function relativeDays(iso, now = Date.now()) {
  const t = new Date(iso).getTime();
  if (iso == null || Number.isNaN(t)) return '';
  const days = Math.max(0, wibDay(now) - wibDay(t));
  return days === 0 ? 'hari ini' : days === 1 ? 'kemarin' : `${days} hari lalu`;
}
