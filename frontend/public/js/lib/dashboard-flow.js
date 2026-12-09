// Pure view models for Dasbor.
import { HEALTHY } from './labels.js';
import { formatDecimal, formatPct, formatHa, formatDateWib, relativeDays } from './format.js';

// WIB hour by arithmetic (no DST in Indonesia).
export function greeting(date = new Date()) {
  const hour = new Date(date.getTime() + 7 * 3600 * 1000).getUTCHours();
  if (hour >= 4 && hour <= 10) return 'Selamat pagi';
  if (hour >= 11 && hour <= 14) return 'Selamat siang';
  if (hour >= 15 && hour <= 17) return 'Selamat sore';
  return 'Selamat malam';
}

const pick = (classes, codes) => classes.filter((c) => codes.includes(c.class));

export function classPct(classes, codes) {
  const got = pick(classes, codes).filter((c) => Number.isFinite(c.pct));
  return got.length ? got.reduce((sum, c) => sum + c.pct, 0) : null;
}

const classHa = (classes, codes) => {
  const got = pick(classes, codes).filter((c) => Number.isFinite(c.ha));
  return got.length ? got.reduce((sum, c) => sum + c.ha, 0) : null;
};

export function overviewCards(ov, damaged, now = Date.now()) {
  const sehatHa = classHa(ov.classes, HEALTHY);
  const rusakPct = classPct(ov.classes, damaged);
  return [
    { key: 'lahan', label: 'Total lahan', value: formatHa(ov.total_ha ?? 0), note: `${ov.field_count} petak · ${ov.lahan_count} lahan` },
    { key: 'sehat', label: 'Padi sehat', value: formatPct(classPct(ov.classes, HEALTHY), 1, '–'), note: sehatHa == null ? '' : formatHa(sehatHa) },
    { key: 'rusak', label: 'Padi rusak', value: formatHa(ov.damaged_ha), note: rusakPct == null ? '' : `${formatDecimal(rusakPct, 1)}% dari luas tanam` },
    {
      key: 'foto', label: 'Foto terakhir',
      value: ov.latest_photo_date ? relativeDays(ov.latest_photo_date, now) : 'Belum ada foto',
      note: ov.latest_photo_date ? formatDateWib(ov.latest_photo_date) : '',
    },
  ];
}

// GeoJSON [lng, lat] at any nesting depth -> Leaflet [lat, lng].
export const toLatLng = (c) => (typeof c[0] === 'number' ? [c[1], c[0]] : c.map(toLatLng));

// Legend range text from a health class; the open ends of the scale read as "≥" and "<".
export function rangeText(c) {
  const lo = c.ndvi_min == null ? null : Number(c.ndvi_min);
  const hi = c.ndvi_max == null ? null : Number(c.ndvi_max);
  if (hi == null || hi >= 1) return `≥ ${formatDecimal(lo)}`;
  if (lo == null || lo <= -1) return `< ${formatDecimal(hi)}`;
  return `${formatDecimal(lo)}–${formatDecimal(hi)}`;
}

// Why the map looks empty: no boundaries at all, or boundaries without any NDVI layer.
export function mapNote(features) {
  if (!features.length) return 'Belum ada batas petak yang bisa ditampilkan di peta.';
  if (!features.some(({ properties: p }) => p.overlay || p.real_overlay)) return 'Belum ada lapisan NDVI untuk ditampilkan; peta memakai warna kesehatan.';
  return '';
}

// One row per map feature for the "Daftar petak" table (the non-map alternative to the popups).
export const petakRows = (features) => features.map(({ properties: p }) => ({
  id: p.id, name: p.name, label: p.label, damaged: formatPct(p.damaged_pct, 1, '–'),
  photo: p.photo_date ? formatDateWib(p.photo_date) : '–', href: `/app/lahan/${p.id}`,
}));
