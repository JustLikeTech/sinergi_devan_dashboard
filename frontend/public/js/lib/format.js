const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'Mei', 'Jun', 'Jul', 'Agu', 'Sep', 'Okt', 'Nov', 'Des'];
const pad = (n) => String(n).padStart(2, '0');

// UTC + 7 h by arithmetic: Indonesia has no DST, and Intl time-zone data is not guaranteed.
export function formatDateWib(iso) {
  if (iso == null || Number.isNaN(new Date(iso).getTime())) return '';
  const d = new Date(new Date(iso).getTime() + 7 * 3600 * 1000);
  return `${pad(d.getUTCDate())} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}, ${pad(d.getUTCHours())}.${pad(d.getUTCMinutes())} WIB`;
}

export const formatDecimal = (x, digits = 2) => Number.isFinite(x) ? x.toFixed(digits).replace('.', ',') : '';
export const formatPct = (x, digits = 1) => (Number.isFinite(x) ? `${formatDecimal(x, digits)}%` : '');

export function formatCountdown(seconds) {
  const s = Number.isFinite(seconds) ? Math.max(0, Math.floor(seconds)) : 0;
  return `${pad(Math.floor(s / 60))}:${pad(s % 60)}`;
}
