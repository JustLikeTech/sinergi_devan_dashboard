// Batch progress: stage tracker, per-file results, polling every 4 s until the batch is finished.
import { ready, setBreadcrumb } from '../shell.js';
import { api } from '../lib/api.js';
import { h, stateCard, showAlert, apiErrorText } from '../lib/ui.js';
import { stateForError } from '../lib/view-state.js';
import { stageIndex } from '../lib/upload-flow.js';
import { createPoller } from '../lib/poller.js';
import { doneCount, isOk, progressText, stageNote, summaryText, fileStatus } from '../lib/batch-flow.js';
import { renderCheckRow } from '../components/check-table.js';
import { renderStages } from '../components/stages.js';

const $ = (id) => document.getElementById(id);
const id = Number(location.pathname.split('/').pop());
const S = { me: null, batch: null, stage: null, sig: '', code: null, errors: 0, busy: false };

const readOnly = () => S.me?.role === 'admin';

function retryButton(f) {
  return h('button', { type: 'button', class: 'btn sec', 'aria-label': `Coba lagi ${f.file}`, onclick: (e) => onRetry(e, f) }, 'Coba lagi');
}

function card(f) {
  const done = isOk(f);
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
  if (b.code !== S.code) { // setBreadcrumb rebuilds the nav, so only when the code changes
    S.code = b.code;
    setBreadcrumb([{ label: 'Unggah Foto Drone', href: '/app/unggah' }, { label: b.code }]);
    document.title = `${b.code} · Sawahku`;
  }
  $('batch-progress-text').textContent = progressText(b.files);
  $('batch-progress').value = b.files.length ? doneCount(b.files) / b.files.length : 0;
  $('batch-summary').textContent = summaryText(b.summary);
  const waiting = b.status === 'uploading';
  $('batch-start').hidden = !waiting;
  $('start-btn').hidden = !waiting || readOnly();
  if (b.stage !== S.stage) {
    const first = S.stage === null;
    S.stage = b.stage;
    renderStages($('stages'), stageIndex(b.stage), { announce: false }); // #batch-live is the one live region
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

// The state card holding focus is replaced by the next render, so focus moves to the progress heading first.
function resumeAfterStop() {
  $('batch-body').hidden = false;
  $('batch-h').focus();
  poller.resume();
}

function onError(err, { fatal, exhausted }) {
  if (err.status === 401) return; // the shell is already redirecting to login
  if (!fatal) {
    if (S.errors++ === 0) $('batch-live').textContent = 'Koneksi bermasalah. Mencoba lagi otomatis.';
    return;
  }
  $('batch-body').hidden = true;
  const state = stateForError(err);
  $('batch-state').replaceChildren(stateCard({ ...state, action: exhausted
    ? { label: 'Coba lagi', onClick: resumeAfterStop }
    : { label: 'Kembali ke Unggah Foto Drone', href: '/app/unggah' } }));
}

function onData(b) {
  if (S.errors) $('batch-live').textContent = 'Koneksi pulih.';
  S.errors = 0;
  S.batch = b;
  $('batch-state').replaceChildren();
  $('batch-body').hidden = false;
  render(b);
}

const poller = createPoller({
  fetch: () => api(`/api/batches/${id}`), onData, onError,
  isHidden: () => document.hidden, isFinished: () => S.batch?.stage === 'selesai',
});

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
  await poller.now({ fresh: true });
  btn.removeAttribute('aria-disabled'); // the button may be gone (list rebuilt) or still there (unchanged)
  const status = document.querySelector(`#batch-cards [data-file="${f.id}"] .up-status`);
  (status?.offsetParent ? status : $('batch-h')).focus(); // cards are hidden in Profesional
}

async function onStart(e) {
  const btn = e.currentTarget;
  if (S.busy) return;
  S.busy = true;
  btn.setAttribute('aria-disabled', 'true'); // not `disabled`: keyboard focus stays on the button
  btn.setAttribute('aria-busy', 'true');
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
    btn.removeAttribute('aria-disabled');
    btn.removeAttribute('aria-busy');
  }
  await poller.now({ fresh: true });
  $('batch-h').focus();
}

async function main() {
  setBreadcrumb([{ label: 'Unggah Foto Drone', href: '/app/unggah' }, { label: `Batch ${id}` }]);
  S.me = await ready.catch(() => null);
  $('start-btn').addEventListener('click', onStart);
  document.addEventListener('visibilitychange', () => poller.visibility());
  await poller.start();
}

if (typeof document !== 'undefined') main();
