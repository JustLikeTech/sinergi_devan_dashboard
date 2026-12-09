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
