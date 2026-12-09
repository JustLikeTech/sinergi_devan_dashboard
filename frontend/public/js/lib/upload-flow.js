// Pure logic for Unggah Foto Drone: file checks, start rule, stage index, estimate and settings body.
export const MAX_JPEG = 30 * 1048576;
export const MAX_TIFF = 1024 * 1048576;
export const MAX_FILES = 50;
const SECONDS_PER_FILE = 40; // mirrors backend batches.SECONDS_PER_FILE
const STAGE_INDEX = { unggah: 0, validasi: 1, inferensi: 2, klasifikasi: 3, selesai: 5 };

// The failure note while any row is still failed (the first one); '' once none is.
export function failNote(rows) {
  const r = rows.find((x) => x.state === 'failed');
  return r ? `Gagal mengunggah ${r.file.name}: ${r.detail}` : '';
}

const kindOf = (name) => {
  const ext = /\.([^.]+)$/.exec(name || '')?.[1].toLowerCase();
  return ext === 'jpg' || ext === 'jpeg' ? 'jpeg' : ext === 'tif' || ext === 'tiff' ? 'tiff' : null;
};

export function classifyFiles(files) {
  const errors = [];
  const accepted = [];
  const typed = [];
  for (const f of files) {
    const k = kindOf(f.name);
    if (k) typed.push({ f, k });
    else errors.push({ name: f.name, message: 'Format tidak didukung. Pilih foto JPEG atau GeoTIFF.' });
  }
  const kind = typed.some((t) => t.k === 'jpeg') ? 'jpeg' : typed.length ? 'tiff' : null;
  const fail = (f, message) => errors.push({ name: f.name, message });
  for (const { f, k } of typed) {
    if (k !== kind) fail(f, 'Unggah GeoTIFF terpisah dari foto JPEG.');
    else if (k === 'jpeg' && f.size > MAX_JPEG) fail(f, 'Ukuran foto maksimal 30 MB.');
    else if (k === 'tiff' && f.size > MAX_TIFF) fail(f, 'Ukuran GeoTIFF maksimal 1 GB.');
    else if (k === 'tiff' && accepted.length) fail(f, 'Pilih satu GeoTIFF setiap kali unggah.');
    else if (accepted.length >= MAX_FILES) fail(f, 'Maksimal 50 foto per unggahan.');
    else accepted.push(f);
  }
  return { kind, files: accepted, errors };
}

export const canStart = (rows) => rows.some((r) => r.state === 'done') && rows.every((r) => r.state === 'done');

export const stageIndex = (stage) => STAGE_INDEX[stage] ?? 0;

export const estimateText = (seconds) => (seconds < 60 ? 'kurang dari 1 menit' : `sekitar ${Math.ceil(seconds / 60)} menit`);

export const estimateSeconds = (fileCount) => fileCount * SECONDS_PER_FILE;

// Batch settings keys only; thresholds go out only when the model uses the active scheme and a bound differs.
export function settingsPayload(values, schemeActive, defaults) {
  const sent = Object.fromEntries(Object.entries(values.thresholds || {}).map(([code, v]) => [code, Number(v)]));
  const changed = Object.entries(sent).some(([code, v]) => v !== defaults[code]);
  return {
    model_version_id: values.model_version_id ? Number(values.model_version_id) : null,
    tile_size_px: Number(values.tile_size_px),
    skip_without_gps: !!values.skip_without_gps,
    save_geotiff: !!values.save_geotiff,
    user_thresholds: schemeActive && changed ? sent : null,
  };
}
