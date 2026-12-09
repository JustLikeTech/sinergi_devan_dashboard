import { STAGES, STATUS_LABEL } from './labels.js';
import { formatDecimal, formatHa } from './format.js';
import { stageIndex, estimateText } from './upload-flow.js';

export const POLL_MS = 4000; // R66
// Delay before the next poll: 4 s, doubled for every consecutive error, at most 60 s.
export const pollDelay = (errors) => Math.min(POLL_MS * 2 ** errors, 60000);

const OK = ['completed', 'completed_pct_only'];
export const isOk = (f) => OK.includes(f.analysis_status);
export const doneCount = (files) => files.filter(isOk).length;
export const progressText = (files) => `${doneCount(files)} dari ${files.length} foto selesai`;

export const stageNote = (stage) => (stage === 'selesai' ? 'Pemrosesan batch selesai.' : `Tahap sekarang: ${STAGES[stageIndex(stage)]}.`);

export const summaryText = (s) => `${s.files} file · ${formatDecimal(s.total_mb, 1)} MB · cakupan ${formatHa(s.coverage_ha)} · perkiraan ${estimateText(s.estimated_seconds)}`;

export const fileStatus = (f) => (f.analysis_status ? STATUS_LABEL[f.analysis_status] ?? f.analysis_status : 'Menunggu diproses');
