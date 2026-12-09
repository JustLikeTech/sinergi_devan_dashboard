// Pure helpers for the Riwayat Analisis list.
import { STATUS_LABEL, SOURCE_LABEL } from './labels.js';
import { formatHa } from './format.js';

export const statusText = (s) => STATUS_LABEL[s] ?? 'Status tidak dikenal';
export const sourceText = (s) => SOURCE_LABEL[s] ?? 'Sumber lain';

// "Hanya %" only when the result really is percent-only; other rows without area have none yet.
export const areaText = (a) => {
  if (Number.isFinite(a.total_area_ha)) return formatHa(a.total_area_ha);
  return a.status === 'completed_pct_only' ? 'Hanya %' : '–';
};

export const badgeClass = (status) => (status === 'failed' ? 'badge no' : status === 'completed' || status === 'completed_pct_only' ? 'badge ok' : 'badge');

export function listQuery({ field_id = '', status = '' }, page, limit) {
  const q = new URLSearchParams({ page, limit });
  if (field_id) q.set('field_id', field_id);
  if (status) q.set('status', status);
  return `?${q}`;
}
