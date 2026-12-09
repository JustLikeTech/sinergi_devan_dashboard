// Batch progress: stage tracker, per-file results, polling every 4 s until the batch is finished.
import { ready, setBreadcrumb } from '../shell.js';
import { api } from '../lib/api.js';
import { h, stateCard, showAlert, setBusy, apiErrorText } from '../lib/ui.js';
import { stateForError } from '../lib/view-state.js';
import { stageIndex } from '../lib/upload-flow.js';
import { pollDelay, progressText, stageNote, summaryText, fileStatus } from '../lib/batch-flow.js';
import { renderCheckRow } from '../components/check-table.js';
import { renderStages } from '../components/stages.js';

const $ = (id) => document.getElementById(id);
const id = Number(location.pathname.split('/').pop());
const S = { me: null, batch: null, stage: null, sig: '', errors: 0, timer: null, stopped: false, busy: false };

const readOnly = () => S.me?.role === 'admin';

function retryButton(f) {
  return h('button', { type: 'button', class: 'btn sec', 'aria-label': `Coba lagi ${f.file}`, onclick: (e) => onRetry(e, f) }, 'Coba lagi');
}

function card(f) {
  const done = f.analysis_status === 'completed' || f.analysis_status === 'completed_pct_only';
  return h('li', { class: 'up-card', 'data-state': f.analysis_status === 'failed' ? 'failed' : false, 'data-file': f.id },
    h('strong', {}, f.file), h('p', { class: 'up-status', tabindex: '-1' }, fileStatus(f)),
    h('div', { class: 'row-actions' },
      done && h('a', { class: 'btn sec', href: `/app/analisis/${f.analysis_id}` }, 'Lihat hasil'),
      f.analysis_status === 'failed' && !readOnly() && retryButton(f)));
}

function proRow(f) {
  const tr = renderCheckRow(f, { withAnalysis: true });
  tr.dataset.file = f.id;
  if (f.analysis_status === 'failed' && !readOnly()) tr.lastElementChild.append(' ', retryButton(f));
  return tr;
}

function render(b) {
  $('batch-code').textContent = b.code;
  setBreadcrumb([{ label: 'Unggah Foto Drone', href: '/app/unggah' }, { label: b.code }]);
  $('batch-progress-text').textContent = progressText(b.files);
  $('batch-progress').value = b.files.length ? b.files.filter((f) => ['completed', 'completed_pct_only'].includes(f.analysis_status)).length / b.files.length : 0;
  $('batch-summary').textContent = summaryText(b.summary);
  const waiting = b.status === 'uploading';
  $('batch-start').hidden = !waiting;
  $('start-btn').hidden = !waiting || readOnly();
  if (b.stage !== S.stage) {
    const first = S.stage === null;
    S.stage = b.stage;
    renderStages($('stages'), stageIndex(b.stage));
    // One polite live region announces stage changes; the tracker's own status roles would repeat it.
    $('stages').querySelectorAll('[role=status]').forEach((n) => n.removeAttribute('role'));
    if (!first || b.stage === 'selesai') $('batch-live').textContent = stageNote(b.stage);
  }
  const single = b.stage === 'selesai' && b.files.length === 1 && b.files[0].analysis_id != null;
  $('batch-result').replaceChildren(...(single ? [h('a', { class: 'btn', href: `/app/analisis/${b.files[0].analysis_id}` }, 'Lihat hasil')] : []));
  // Rebuild the file lists only when something changed, so keyboard focus survives a poll.
  const sig = JSON.stringify(b.files.map((f) => [f.id, f.analysis_status, f.analysis_id]));
  if (sig !== S.sig) {
    S.sig = sig;
    $('batch-cards').replaceChildren(...b.files.map(card));
    $('batch-table').tBodies[0].replaceChildren(...b.files.map(proRow));
  }
}

function fatal(err) {
  S.stopped = true;
  $('batch-body').hidden = true;
  $('batch-state').replaceChildren(stateCard({ ...stateForError(err), action: { label: 'Kembali ke Unggah Foto Drone', href: '/app/unggah' } }));
}

function schedule() {
  clearTimeout(S.timer);
  if (S.stopped || document.hidden || S.batch?.stage === 'selesai') return;
  S.timer = setTimeout(poll, pollDelay(S.errors)); // next poll only after this one resolved: no overlap
}

async function poll() {
  try {
    S.batch = await api(`/api/batches/${id}`);
    if (S.errors) $('batch-live').textContent = 'Koneksi pulih.';
    S.errors = 0;
    $('batch-state').replaceChildren();
    $('batch-body').hidden = false;
    render(S.batch);
  } catch (err) {
    if (err.status === 401) { S.stopped = true; return; } // the shell is already redirecting to login
    if (!S.batch || err.status === 403 || err.status === 404) { fatal(err); return; }
    if (!S.errors) $('batch-live').textContent = 'Koneksi bermasalah. Mencoba lagi otomatis.';
    S.errors += 1;
  }
  schedule();
}

async function onRetry(e, f) {
  const btn = e.currentTarget;
  if (btn.getAttribute('aria-disabled') === 'true') return;
  btn.setAttribute('aria-disabled', 'true');
  try {
    await api(`/api/analyses/${f.analysis_id}/retry`, { method: 'POST' });
  } catch (err) {
    btn.removeAttribute('aria-disabled');
    showAlert($('batch-msg'), 'd', `Gagal mengulang ${f.file}`, apiErrorText(err));
    $('batch-msg').focus();
    return;
  }
  $('batch-msg').hidden = true;
  clearTimeout(S.timer);
  S.stage = null;
  await poll();
  document.querySelector(`#batch-cards [data-file="${f.id}"] .up-status`)?.focus();
}

async function onStart(e) {
  const btn = e.currentTarget;
  if (S.busy || btn.getAttribute('aria-disabled') === 'true') return;
  S.busy = true;
  setBusy(btn, true);
  $('batch-msg').hidden = true;
  try {
    await api(`/api/batches/${id}/start`, { method: 'POST' });
  } catch (err) {
    if (err.code !== 'batch_started') {
      showAlert($('batch-msg'), 'd', 'Pemrosesan belum bisa dimulai', apiErrorText(err));
      $('batch-msg').focus();
      return;
    }
  } finally {
    S.busy = false;
    setBusy(btn, false);
  }
  clearTimeout(S.timer);
  await poll();
  $('batch-h').focus();
}

async function main() {
  setBreadcrumb([{ label: 'Unggah Foto Drone', href: '/app/unggah' }, { label: `Batch ${id}` }]);
  S.me = await ready.catch(() => null);
  $('start-btn').addEventListener('click', onStart);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) clearTimeout(S.timer);
    else if (!S.stopped && S.batch?.stage !== 'selesai') { clearTimeout(S.timer); poll(); }
  });
  await poll();
}

if (typeof document !== 'undefined') main();
