import { h } from '../lib/ui.js';
import { METADATA_LABEL, FLAG_LABEL, STATUS_LABEL } from '../lib/labels.js';
import { formatBytes, formatDateWib, formatDecimal } from '../lib/format.js';

const COLUMNS = ['File', 'Format', 'Ukuran', 'Kamera', 'Waktu ambil', 'Lintang', 'Bujur',
  'Ketinggian (m)', 'Pitch gimbal', 'GSD (cm/px)', 'Status'];
const dash = (s) => s || '–';
const num = (x, digits) => dash(formatDecimal(x, digits));

// One row per BatchFileOut; flags are text badges plus the .flag row class, never colour alone.
export function renderCheckRow(file, { withAnalysis = false } = {}) {
  const cells = [file.file, file.format, formatBytes(file.size), dash(file.camera), dash(formatDateWib(file.captured_at)),
    num(file.lat, 6), num(file.lng, 6), num(file.altitude_rel_m, 1), num(file.gimbal_pitch_deg, 1), num(file.gsd_cm, 2)];
  const status = h('td', { 'data-label': 'Status' },
    h('span', { class: file.metadata_status === 'complete' ? 'badge ok' : 'badge no' }, METADATA_LABEL[file.metadata_status] ?? '–'),
    ...file.flags.map((f) => h('span', { class: 'badge no' }, FLAG_LABEL[f] ?? f)));
  const tr = h('tr', { class: file.flags.length ? 'flag' : false },
    ...cells.map((c, i) => h('td', { 'data-label': COLUMNS[i] }, c)), status);
  if (withAnalysis) {
    tr.append(h('td', { 'data-label': 'Analisis' }, file.analysis_id == null ? '–'
      : h('a', { href: `/app/analisis/${file.analysis_id}` }, STATUS_LABEL[file.analysis_status] ?? 'Lihat hasil')));
  }
  return tr;
}
