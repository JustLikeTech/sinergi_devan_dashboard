// Square avatar crop: canvas preview, zoom and pan sliders, 400x400 JPEG output. No library.
import { h } from '../lib/ui.js';

const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));

// Source square for a w x h image; pan -1 = left/top edge, 1 = right/bottom edge.
export function cropRect(w, h, zoom, panX, panY) {
  const size = Math.min(w, h) / clamp(zoom, 1, 3);
  return { sx: (w - size) / 2 * (1 + clamp(panX, -1, 1)), sy: (h - size) / 2 * (1 + clamp(panY, -1, 1)), size };
}

const PREVIEW = 280;
const OUT = 400;

function paint(canvas, bmp, rect, px) {
  canvas.width = px;
  canvas.height = px;
  canvas.getContext('2d').drawImage(bmp, rect.sx, rect.sy, rect.size, rect.size, 0, 0, px, px);
}

function slider(id, label, min, max, value) {
  const input = h('input', { id, type: 'range', min, max, step: 0.05, value });
  return { input, row: h('div', { class: 'fld' }, h('label', { class: 'f', for: id }, label), input) };
}

// Resolves with the cropped JPEG Blob, or null on Batal / Esc. Throws when the file cannot be decoded.
export async function cropAvatar(file) {
  const bmp = await createImageBitmap(file, { imageOrientation: 'from-image' });
  const canvas = h('canvas', { class: 'crop-canvas', width: PREVIEW, height: PREVIEW, role: 'img', 'aria-label': 'Pratinjau foto profil' });
  const zoom = slider('crop-zoom', 'Perbesar', 1, 3, 1);
  const panX = slider('crop-x', 'Geser kiri–kanan', -1, 1, 0);
  const panY = slider('crop-y', 'Geser atas–bawah', -1, 1, 0);
  const rect = () => cropRect(bmp.width, bmp.height, +zoom.input.value, +panX.input.value, +panY.input.value);
  const draw = () => paint(canvas, bmp, rect(), PREVIEW);
  for (const s of [zoom, panX, panY]) s.input.addEventListener('input', draw);
  draw();

  const ok = h('button', { type: 'button', class: 'btn' }, 'Terapkan');
  const cancel = h('button', { type: 'button', class: 'btn sec' }, 'Batal');
  const err = h('div', { class: 'modal-err', role: 'alert', hidden: true });
  const dialog = h('dialog', { class: 'modal', 'aria-labelledby': 'crop-title' },
    h('h2', { id: 'crop-title' }, 'Potong foto profil'), canvas, zoom.row, panX.row, panY.row, err,
    h('div', { class: 'row-actions' }, ok, cancel));
  document.body.append(dialog);

  return new Promise((resolve) => {
    let result = null;
    ok.addEventListener('click', () => {
      const out = document.createElement('canvas');
      paint(out, bmp, rect(), OUT);
      out.toBlob((blob) => {
        if (!blob) { err.textContent = 'Foto tidak bisa diproses. Coba pilih foto lain.'; err.hidden = false; return; }
        result = blob;
        dialog.close();
      }, 'image/jpeg', 0.9);
    });
    cancel.addEventListener('click', () => dialog.close());
    dialog.addEventListener('close', () => { dialog.remove(); bmp.close?.(); resolve(result); });
    dialog.showModal();
  });
}
