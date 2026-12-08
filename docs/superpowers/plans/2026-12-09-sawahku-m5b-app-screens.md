# Sawahku M5b: App Screens (Dasbor, Lahan & Petak, Unggah, Analisis, Riwayat, Kelompok Tani) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the old frontend at `/lama/` with the logged-in farmer/mitra screens of the new Sawahku app (Dasbor, Lahan & Petak with map tools, Unggah Foto Drone with batch and GeoTIFF upload, Hasil Analisis with NDVI overlay and threshold bar, trend/compare/drift, Riwayat Analisis, Kelompok Tani) in Amatir and Profesional modes, then delete `/lama/`, the "Segera hadir" page and the legacy filename file routes.

**Architecture:** Same as M5a: each screen is a protected HTML file in `frontend/app/` served only by the session-guarded rows of `backend/app/pages.py`, with one native ES module page entry in `frontend/public/js/pages/`. Pure logic (labels, formatting, geometry, upload classification, threshold maths, view models) lives in `js/lib/*.js` and is tested with `node:test`; DOM widgets (map, drawing tools, SVG chart, threshold bar, pager) live in `js/components/`. Maps use a self-hosted Leaflet 1.9.4 under `frontend/public/vendor/leaflet/` (global `L`, loaded with `defer` before the page module) with tile URLs read from `app_settings.map_tile_url` through one new API route. Three small backend additions only: dynamic app page routes, `GET /api/map-tiles`, `PATCH /api/batches/{id}`; plus the legacy-route removal at the end.

**Tech Stack:** HTML5, CSS custom properties, vanilla JS (native ES modules, ES2022), no build step, no framework, no CDN; Leaflet 1.9.4 (vendored, **needs Devan's approval**, R60); FastAPI `FileResponse`; pytest + httpx `TestClient` + stdlib `html.parser`; Node 24 `node:test` (built in, plus `node:zlib` for the budget test); ESLint 9 (already installed).

**Spec:** `D:\Claude Master\DocPrepWeb\` PRD.txt FR-006, 007, 009, 011, 013, 016, 017, 018, AC-1..AC-5; AFD.txt sections 1 (sitemap `/app/...`), 2 (FLOW-04, FLOW-06), 3, 4, 5; DBD.txt sections 2-7 (components: Upload Progress Card, Upload Check Table, Processing Stage Tracker, Processing Settings Panel, Plot Table, Map Drawing Toolbar, Plot Detail Panel, NDVI Range Index Threshold Bar, Effective Area Readout); TRD.txt sections 2, 4, 5, 6, 6A, 6C, 9, 11. Wireframe (visual reference only; it contains just screen 04 Dasbor of the M5b screens): `D:\Claude Master\sawahku-wireframes\index.html`. Plans: master `docs/superpowers/plans/2026-12-08-sawahku-v1-rebuild.md`; M3 `2026-12-08-sawahku-m3-imaging.md` (R1-R8); M4 `2026-12-08-sawahku-m4-fields-dashboard.md` (R17-R34, every API this plan calls); M5a `2026-12-08-sawahku-m5a-shell-auth.md` (R35-R59 and the module interfaces this plan reuses). Spec wins over plan and wireframe; record conflicts in the milestone report.

**Precondition:** M5a.12 (verification + minors wave, see `.superpowers/sdd/2026-12-08-sawahku-m5a-shell-auth/m5a12-minors.md`) is committed before M5b.1 starts. If M5a.12 added an export download helper in `profil-keamanan.js`, M5b.3 moves it into `lib/download.js` (below).

## Global Constraints

- All M5a Global Constraints apply unchanged (Indonesian copy, no `innerHTML`/`outerHTML`/`insertAdjacentHTML`, relative module imports, no DOM access at module top level outside `if (typeof document !== 'undefined')`, session token never touched by JS, no third-party request from page HTML, mobile-first 768/1024/1280 breakpoints, no horizontal scroll at 360 px or text size 150%, 44x44 px primary controls, WCAG 2.2 AA, rem sizes, `DD MMM YYYY, HH.mm WIB`, decimal comma, head order).
- Controller rulings from the M5a build, kept: protected pages live in `frontend/app/` (outside the static web root `frontend/public/`) and are served only by session-guarded routes in `pages.py` (`APP_PAGES`, `APP_ROOT`); page modules capture `e.currentTarget` (and any form/button reference) **before** the first `await`; errors that happen while a top-layer `dialog` is open are shown inside that dialog (`.modal-err`), never as a toast behind it; text scale values are 100/112/125/150; OTP CSS lives in `base.css`.
- App page head, in this order: charset, viewport, `<title>… · Sawahku</title>`, icon, on map pages `<link rel="stylesheet" href="/vendor/leaflet/leaflet.css">`, then `/css/tokens.css`, `/css/base.css`, `/css/shell.css`, `/css/app.css`; `<script src="/js/boot.js"></script>` (first script); on map pages `<script defer src="/vendor/leaflet/leaflet.js"></script>`; then `<script type="module" src="/js/pages/<page>.js">`. Body follows the M5a shell contract (skip link, `#shell-nav`, `.app-col > #shell-top + main#main`).
- Leaflet only from `/vendor/leaflet/` (never unpkg or any CDN). Base map tiles come from `GET /api/map-tiles` (Esri World Imagery default, OpenStreetMap second, R61); these are the only third-party requests, made at runtime by Leaflet, and both providers are named on `/legal/privasi`.
- NDVI classes, colours and names always together: Sangat Sehat `#1a9850`, Sehat `#91cf60`, Kurang Sehat `#fee08b`, Rusak `#d73027`, Non Vegetasi `#8c8c8c`. Class lists, labels and colours are read from the API (`/api/health-classes`, `class_breakdown` rows, `analysis.scheme`), never hard-coded in JS (R81); every swatch has a 1px `--c-control` border and its text label. Map colours are always repeated in text in the adjacent list/table/popup.
- Upload copy on Unggah (both modes): "Foto disimpan utuh tanpa kompresi." and "Bila sinyal putus, tekan Coba Lagi." Files are sent as the original `File` object (no canvas, no resize, no re-encode). Limits mirrored client-side, server stays authoritative: JPEG <= 30 MiB, GeoTIFF <= 1 GiB, <= 50 JPEG per batch.
- Inference never starts before the whole upload is done: a JPEG batch is started (`POST /api/batches/{id}/start`) only when every file in it is uploaded; a GeoTIFF analysis is queued only after its upload returned (R63). Polling every 4 s (R66).
- Mode differences (R67), same data, no permission change; implemented with `.only-pro` / `.only-amatir` classes hidden by `html[data-mode=amateur] .only-pro, html[data-mode=professional] .only-amatir { display: none !important }` in `app.css`, plus re-render on the `sawahku:mode` event where a view differs in structure:

  | Screen | Amatir | Profesional |
  |---|---|---|
  | Dasbor | 4 stat cards in words, map coloured by health, legend with names, alerts as sentences, latest uploads | + class table (% and ha), estimated harvest, pct-only count, map layer switch (NDVI sintetis / NDVI asli) |
  | Lahan & Petak | field cards (area, variety, HST, % sehat, last photo, plots needing attention), "Lihat di Peta", "Unggah Foto Baru", 3-step "Tambah Lahan" | CRS header (WGS 84, EPSG:4326), plot table with filters, multi-select (Analisis ulang, Bandingkan tren), map tools (gambar, ubah titik, belah, ukur, hapus), impor, ekspor, "+ Petak Baru" |
  | Detail lahan | info, latest result, zones list, trend (% sehat) | + mean NDVI trend with table, draw zones, compare two analyses, drift |
  | Unggah | 3 steps (Pilih lahan, Pilih foto, Lihat hasil), tips, estimated time | batch id, per-file check table, stage tracker, processing settings |
  | Hasil Analisis | map + threshold bar with names only, % and ha readout in words | + numeric bar with editable lower bounds, stats, model/scheme, disclaimer, drone metadata, hotspots, CycleGAN comparison run |
  | Riwayat | cards (date, lahan, status, link) | table (+ source, damaged %, area) |
  | Kelompok Tani | cards | + numeric field table |

- JS budget: every page entry in `public/js/pages/` with all modules it imports <= 200 KB gzipped (`budget.test.js`); map pages additionally load Leaflet 1.9.4 (~42 KB gzipped), excluded per TRD 9 (R82).
- No new backend dependency; backend changes only where a task's Files list says so. Install nothing on C:; ask Devan before downloading Leaflet, before starting PostgreSQL/uvicorn, and before deleting anything outside this plan's lists. Commands (prefix every shell command with `export TEMP=E:/tmp TMP=E:/tmp;`):
  - pytest: `cd backend && venv/Scripts/python -m pytest -q <files>`
  - node: `cd frontend && node --test`
  - lint: `cd frontend && node_modules/.bin/eslint .`

## Review Focus

1. Signal drops in the middle of a 20-photo batch: the failed file shows "Coba Lagi" with the offline message, the other files keep uploading, "Mulai Analisis"/"Mulai Pemrosesan" stays disabled until every file is uploaded or removed, and leaving the page asks for confirmation. Tests: `uploadFile network error -> offline ApiError` (M5b.3), `canStart` (M5b.9).
2. A WhatsApp-forwarded JPEG (`completed_pct_only`): the result shows % per class, the Indonesian warning and the two fallback actions ("Pilih lahan", "Isi luas manual"); it never shows "0 ha", "NaN" or "null ha". Tests: `readout pct-only` and `formatHa(null) === '–'` (M5b.3, M5b.11).
3. A drawn, walked (GPS) or typed boundary that crosses itself, has fewer than 3 points, or lies outside Indonesia is rejected in the browser with an Indonesian message before any request. Tests: `geo.test.js` (M5b.6).
4. A Profesional user types threshold bounds that are not strictly descending or outside -1..1: the bar shows the same message the server would, sends nothing, and a server 422 is shown in place, never a toast-only failure. Test: `checkBounds` (M5b.11).
5. A link to someone else's field, analysis or batch (`/app/lahan/999`, `/app/analisis/999`): a farmer sees an "Akses ditolak" or "Data tidak ditemukan" state card, never a blank page or a JS error; an admin sees the field read-only with every edit control hidden. Tests: `stateForError` and `canEdit` (M5b.3, M5b.7).

---

## Interfaces fixed by this plan

### Backend

```python
# backend/app/pages.py (additions)
APP_PAGES = {"/app/dasbor": "dasbor.html", "/app/lahan": "lahan.html", "/app/unggah": "unggah.html",
             "/app/analisis": "analisis.html", "/app/kelompok": "kelompok.html", "/app/profil": "profil.html"}
APP_DYNAMIC: dict[str, str] = {           # int path parameter; same session rule; next = request.url.path
    "/app/lahan/{item_id:int}": "lahan.html",
    "/app/analisis/{item_id:int}": "analisis-detail.html",
    "/app/unggah/batch/{item_id:int}": "batch.html",
}   # registered after APP_PAGES and before the /app/{path:path} fallback

# backend/app/api/reference.py
GET /api/map-tiles -> {"default": {"name", "url", "attribution", "maxZoom"}, "osm": {...}}
    # app_settings "map_tile_url" (cli.SETTINGS shape); session required (get_current_user)

# backend/app/api/batches.py
PATCH /api/batches/{batch_id}  body BatchSettingsPatch {"settings": dict}
    -> 200 BatchCreated (id, code, status, settings with defaults filled by _settings)
    # owner only (write=True), only while status == "uploading" (else 409 batch_started); same 422 codes as create

# backend/app/api/orthomosaic.py (M5b.14)
GET /api/orthomosaic/{mosaic_id}/preview -> image/png via storage.resolve(preview_path) (owner, or admin audited)
```

### Frontend modules (`frontend/public/js/`), new or changed

```js
// lib/api.js (changed)
export function responseError(status, data, retryAfterHeader, {token} = {}) -> ApiError
  // the error mapping api() already does (detail/code/errors/body/retryAfter, SERVER_MSG fallback),
  // and calls the unauthorized handler for 401 unauthorized|session_expired|account_suspended when !token
export async function apiPage(path) -> {items: object[], total: number}   // total = X-Total-Count, else items.length
// lib/upload.js (XMLHttpRequest, R65)
export function uploadFile(url, form, {onProgress} = {}) -> {promise: Promise<object>, abort(): void}
  // onProgress(fraction 0..1); credentials same-origin; network error/timeout -> ApiError(0,'offline',OFFLINE_MSG);
  // abort -> ApiError(0,'aborted','Unggahan dibatalkan.'); non-2xx -> responseError(...)
// lib/download.js
export async function downloadFile(url) -> void   // fetch; 401 -> handler via responseError; blob -> temporary <a download>,
                                                  // file name from Content-Disposition
// lib/format.js (additions)
export function formatHa(x, digits = 2) -> string        // '1,25 ha'; null/NaN -> '–'
export function formatDateOnly(value) -> string          // 'YYYY-MM-DD' -> '05 Des 2026' (no shift); ISO timestamp -> WIB date
export function formatBytes(n) -> string                 // '12,3 MB' (1 MB = 1048576), '850 KB' below 1 MB
export function relativeDays(iso, now = Date.now()) -> string   // WIB calendar days: 'hari ini' | 'kemarin' | 'N hari lalu'
// lib/labels.js (pure maps; the only place these Indonesian labels live)
export const STATUS_LABEL = {queued: 'Menunggu antrean', running: 'Sedang diproses', completed: 'Selesai',
  completed_pct_only: 'Selesai (hanya persen)', failed: 'Gagal'}
export const SOURCE_LABEL = {synthetic_pix2pix: 'NDVI sintetis (Pix2Pix)',
  synthetic_cyclegan: 'NDVI sintetis (CycleGAN, pembanding)', real_multispectral: 'NDVI asli (multispektral)'}
export const AREA_SOURCE_LABEL = {geotiff_crs: 'Dihitung dari koordinat GeoTIFF', exif_estimated: 'Perkiraan dari metadata foto drone',
  field_polygon: 'Dihitung dari batas lahan', manual: 'Luas yang Anda isi', none: 'Luas tidak tersedia'}
export const PHASE_LABEL = {vegetative: 'Vegetatif', generative: 'Generatif', ripening: 'Pematangan', other: 'Lainnya'}
export const FLAG_LABEL = {no_gps: 'Tanpa GPS', not_nadir: 'Kamera tidak tegak lurus (lebih landai dari -85°)'}
export const METADATA_LABEL = {complete: 'Lengkap', partial: 'Sebagian', stripped: 'Metadata hilang'}
export const GROUP_ROLE_LABEL = {leader: 'Ketua', member: 'Anggota'}
export const STAGES = ['Unggah', 'Validasi metadata', 'Inferensi Pix2Pix', 'Klasifikasi NDVI', 'Hitung luas']
// lib/view-state.js
export function stateForError(err) -> {kind: 'forbidden'|'missing'|'offline'|'error', title, body}
  // 403 -> 'Akses ditolak' / 'Data ini milik pengguna lain.'; 404 -> 'Data tidak ditemukan' / 'Data mungkin sudah dihapus.';
  // code offline -> OFFLINE_MSG; else apiErrorText-style detail
export function canEdit(record, me) -> boolean   // record.user_id ?? record.owner_id ?? record.requested_by === me.id
// lib/geo.js
export const ID_BOUNDS = {latMin: -12, latMax: 7, lngMin: 90, lngMax: 145}   // M4 R23
export function ringProblem(points /* [[lat,lng],...] open ring */) -> string | null   // Indonesian message or null
export function pathLengthM(points) -> number            // haversine sum, R = 6371008.8 m
export function approxAreaHa(points) -> number           // spherical excess / equal-area approx, display only ('±')
export function parseCoordText(text) -> {points} | {error}
export function acceptGpsPoint(prev /* [lat,lng]|null */, pos /* {lat,lng,accuracy} */, {minMoveM = 3, maxAccuracyM = 15} = {}) -> boolean
export const toLngLat = (points) => points.map(([lat, lng]) => [lng, lat])
// lib/fields-flow.js
export function toApiDate(isoDate /* 'YYYY-MM-DD' */) -> string | null   // '10 Jan 2025', backend English months (fields.MONTHS)
export function fromApiDate(s /* '10 Jan 2025' */) -> string | null      // 'YYYY-MM-DD'
export function buildTree(fields) -> Node[]     // Node = {field, children: Node[]}; roots = no parent or parent not in list
export function cardModel(node, attentionIds /* Set<number> */) -> {id, name, area, variety, hst, sehat, photo, attention}
export function plotRow(field, parentName) -> {id, cells: string[]}   // 11 cells, PLOT_COLUMNS order
export const PLOT_COLUMNS = ['ID', 'Petak', 'Luas (ha)', 'Varietas', 'Tanam', 'Fase · HST', 'NDVI rata-rata',
  'Simpangan baku', '% Sehat', 'Kelas dominan', 'Analisis terakhir']
export function fieldQuery({q, parent, health, phase, page, limit}) -> string   // '?q=…&parent_field_id=…' (empty keys dropped)
export function fieldPayload(formValues, coords) -> object   // FieldCreate/FieldUpdate body, only filled keys
export function bulkSummary(res) -> {text, skipped: string[]}
export function importSummary(res) -> {text, errors: string[]}
// lib/dashboard-flow.js
export function greeting(date = new Date()) -> string   // WIB hour: 04-10 'Selamat pagi', 11-14 'Selamat siang', 15-17 'Selamat sore', else 'Selamat malam'
export function overviewCards(ov, now = Date.now()) -> [{key, label, value, note}]   // keys: lahan, sehat, rusak, foto
export function classPct(classes, codes) -> number | null       // sum of pct of the given codes, null when none has pct
// lib/analysis-flow.js
export const isDone = (status) => ['completed', 'completed_pct_only', 'failed'].includes(status)
export function readout(a) -> {sehatPct, sehatHa, damagedPct, damagedHa, totalHa, areaSource, pctOnly}   // ha null when pct-only
export function editableBounds(thresholds /* {code: lo} ordered high->low */) -> [{code, lo}]   // drops the lowest class
export function checkBounds(entries) -> string | null   // mirrors classify.validate_lower_bounds messages
export function barSegments(thresholds, classRows) -> [{code, label, color, from, to, widthPct}]   // domain -0.2..1
export function stageFor(status) -> number   // index into STAGES of the current step; queued 2, running 2, done 5
// lib/upload-flow.js
export const MAX_JPEG = 30 * 1048576, MAX_TIFF = 1024 * 1048576, MAX_FILES = 50
export function classifyFiles(files /* {name,size,type}[] */) -> {kind: 'jpeg'|'tiff'|null, files, errors: [{name, message}]}
export function canStart(rows /* [{state: 'waiting'|'uploading'|'done'|'failed'}] */) -> boolean   // >= 1 done, none other
export function stageIndex(stage /* batch.stage */) -> number   // unggah 0, validasi 1, inferensi 2, klasifikasi 3, selesai 5
export function estimateText(seconds) -> string   // 'kurang dari 1 menit' | 'sekitar N menit'
export function settingsPayload(values, model) -> object   // batch settings keys only (DEFAULT_SETTINGS of batches.py)
// lib/groups-flow.js
export function groupActions(group, meId) -> {canAdd: boolean, canRemove: (member) => boolean, canLeave: boolean}
// lib/ui.js (addition)
export function stateCard({kind, title, body = '', action = null /* {label, href}|{label, onClick} */}) -> HTMLElement
// shell.js (addition)
export function setBreadcrumb(items /* [{label, href?}] */) -> void   // <nav class="crumbs" aria-label="Lokasi halaman"><ol>,
                                                                      // last item aria-current="page"; hidden below 768 px
// components/map.js (DOM + global L)
export async function createMap(el, {label}) -> L.Map   // role="region" aria-label=label; Indonesian zoom titles
                                                        // ('Perbesar'/'Perkecil'); layer control 'Satelit' / 'Peta jalan';
                                                        // metric scale; tile error -> one notice under the map:
                                                        // 'Citra satelit tidak dapat dimuat. Batas lahan tetap tampil.'
export function fieldPolygon(coords, {color, name, label}) -> L.Polygon   // null color -> grey dashed; tooltip 'name · label'
export function overlay({url, bounds}) -> L.ImageOverlay
export function hotspotRect({west, east, south, north}, {degraded}) -> L.Rectangle
// components/map-draw.js
export function startDraw(map, {kind /* 'polygon'|'line' */, onChange, minPoints}) -> {points(), undo(), finish(), cancel()}
  // tap/click adds a vertex; live length (line) or area (polygon) via geo.js passed to onChange
export function startEdit(map, coords, {onChange}) -> {points(), cancel()}
  // vertex markers 44 px; tap a vertex to select, tap the map to move it there (no drag needed, R71); drag also works
// components/chart.js
export function scalePoints(values /* (number|null)[] */, {w, h, min, max}) -> string   // SVG polyline points, gaps skipped
export function lineChart({series /* [{name, color, values}] */, labels, yLabel, min, max}) -> HTMLElement
  // <figure>: SVG role="img" aria-label summary + <details><summary>Lihat angka</summary><table>
// components/threshold-bar.js
export function renderThresholdBar(container, {thresholds, classes, editable, onApply, onReset}) -> void
// components/pager.js
export const pageCount = (total, limit) => Math.max(1, Math.ceil(total / limit))
export function renderPager(container, {page, total, limit, onPage}) -> void   // <nav aria-label="Halaman"> Sebelumnya / Berikutnya, 'Halaman N dari M'
```

### API routes the screens call (all exist unless marked new)

| Screen | Calls |
|---|---|
| Dasbor | `GET /api/dashboard/overview`, `/map`, `/alerts`; `GET /api/analyses?limit=5`; `GET /api/health-classes`; `GET /api/map-tiles` (new) |
| Lahan & Petak | `GET /api/fields` (array + `X-Total-Count`, filters `q, parent_field_id (0 = top level), health_class, growth_phase, page, limit<=100`), `GET/PUT/DELETE /api/fields/{id}`, `POST /api/fields`, `POST /api/fields/{id}/split {line: {type:'LineString', coordinates:[[lng,lat],…]}}`, `POST /api/fields/import` (multipart `file`, optional `parent_field_id`), `GET /api/fields/export?format=csv|geojson&…filters`, `POST /api/fields/bulk/reanalyze {field_ids}`, `GET/POST /api/fields/{id}/subplots`, `DELETE /api/subplots/{id}`, `GET /api/fields/{id}/analyses`, `/timeseries`, `/compare?a=&b=`, `/drift?from=&to=`, `GET /api/dashboard/alerts`, `GET /api/groups/mine` |
| Unggah | `POST /api/batches {field_id, settings}`, `PATCH /api/batches/{id}` (new), `POST /api/batches/{id}/files` (multipart `file`, 201 new / 200 duplicate), `DELETE /api/batches/{id}/files/{image_id}`, `POST /api/batches/{id}/start`, `POST /api/orthomosaic/upload` (multipart `file`, `kind` rgb|ndvi_real, `field_id`), `POST /api/analyses`, `GET /api/model-versions?selectable=true`, `GET /api/health-classes`, `GET /api/fields` |
| Batch | `GET /api/batches/{id}`, `POST /api/batches/{id}/start`, `POST /api/analyses/{id}/retry` |
| Hasil Analisis | `GET /api/analyses/{id}`, `/overlay`, `PATCH /api/analyses/{id}/thresholds {lower_bounds|null}`, `POST /api/analyses/{id}/retry`, `POST /api/analyses` (fallback re-run, CycleGAN run), `GET /api/images/{id}`, `GET /api/fields` |
| Riwayat | `GET /api/analyses?page&limit&field_id&status` (array, newest first, own only), `GET /api/fields` |
| Kelompok Tani | `GET /api/groups/mine`, `POST /api/groups`, `POST /api/groups/{id}/members`, `DELETE /api/groups/{id}/members/{user_id}`, `GET /api/dashboard/group/{id}`, `GET /api/health-classes` |

Shapes are those of the M4 plan Interfaces and `app/api/analyses.py:analysis_out` / `_list_item`, `app/schemas/batch.py`, `app/schemas/field.py:FieldOut`, `app/schemas/subplot.py`, `app/schemas/group.py`. Error codes the screens must handle by name: `split_invalid`, `no_boundary`, `parent_cycle`, `not_group_member`, `import_invalid`, `file_too_large`, `rate_limited`, `batch_started`, `batch_full`, `batch_empty`, `file_in_other_batch`, `unsupported_file`, `kind_mismatch`, `invalid_thresholds`, `raster_missing`, `not_ready`, `not_same_field`, `drift_needs_two`, `not_leader`, `user_not_found`, `already_member`, `last_leader`; everything else shows `err.detail`.

---

### Task M5b.1: Backend support: dynamic app routes, map tiles, batch settings

**Files:**
- Modify: `backend/app/pages.py` (`APP_DYNAMIC`, loop registering it before `_app_fallback`; `_protected` builds `next` from `request.url.path`; `APP_PAGES` unchanged in this task), `backend/app/api/reference.py` (`GET /api/map-tiles`), `backend/app/api/batches.py` (`PATCH /{batch_id}`), `backend/app/schemas/batch.py` (`BatchSettingsPatch`)
- Create: `frontend/app/lahan.html`, `analisis-detail.html`, `batch.html` (shell-contract skeletons: required head, slots, `<main id="main" tabindex="-1"></main>`, module `/js/shell.js`; filled by later tasks)
- Test: `backend/tests/test_frontend_pages.py`, `backend/tests/test_reference.py` (create if absent, else add), `backend/tests/test_batches.py`

**Interfaces:** Produces `APP_DYNAMIC`, `GET /api/map-tiles`, `PATCH /api/batches/{id}` (Backend section above). `ALL_FILES`/`APP_FILES` in the test module include `APP_DYNAMIC.values()`.

- [ ] **Step 1: Failing tests**
  - `test_dynamic_app_routes`: with session cookie, `GET /app/lahan/12` -> 200 and the body is `lahan.html`; `/app/analisis/7` -> `analisis-detail.html`; `/app/unggah/batch/3` -> `batch.html`; without session `GET /app/lahan/12` (`follow_redirects=False`) -> 303 `Location == "/auth/login?next=%2Fapp%2Flahan%2F12"`; with session `/app/lahan/abc` -> 404 page.
  - `test_map_tiles_from_settings`: logged in -> 200, `body["default"]["url"].startswith("https://server.arcgisonline.com/")`, `body["osm"]["attribution"] == "© OpenStreetMap contributors"`; anonymous -> 401.
  - `test_patch_batch_settings`: create batch, `PATCH {"settings": {"tile_size_px": 256, "skip_without_gps": true}}` -> 200, `settings["skip_without_gps"] is True`, `settings["model_version_id"]` = default model id; unknown key -> 422 `invalid_settings`; `{"mosaic": true}` -> 422 `mosaic_unavailable`; after `/start` -> 409 `batch_started`; other user -> 403.
- [ ] **Step 2:** pytest on the three files: FAIL.
- [ ] **Step 3: Implement.** `PATCH` reuses `_batch_for(..., write=True, lock=True)` and `_settings`; it replaces `batch.settings` (keys not sent fall back to defaults, as on create). `map-tiles` returns `get_setting(db, "map_tile_url", SETTINGS["map_tile_url"])`.
- [ ] **Step 4:** pytest on `test_frontend_pages.py test_reference.py test_batches.py test_smoke.py`: PASS.
- [ ] **Step 5:** Commit `feat(api): dynamic app page routes, map tile settings and batch settings update`.

### Task M5b.2: Vendored Leaflet and the map component

**Files:**
- Create: `frontend/public/vendor/leaflet/leaflet.js`, `leaflet.css`, `images/layers.png`, `images/layers-2x.png`, `images/marker-icon.png`, `images/marker-icon-2x.png`, `images/marker-shadow.png`, `LICENSE` (all copied unchanged from the `leaflet@1.9.4` npm tarball `package/dist/` and `package/LICENSE`); `frontend/public/js/components/map.js`; `frontend/public/css/app.css` (map section: `.map` height `55vh` below 1024 px and `calc(100vh - 9rem)` from 1024 px, min-height `20rem`; `.map-split` grid: one column below 1024 px (map above panel), `minmax(0, 3fr) minmax(20rem, 2fr)` from 1024 px; `.map-note`; `.legend`; `.swatch`; mode classes `.only-pro`/`.only-amatir`)
- Modify: `frontend/eslint.config.js` (`globals: { ...globals.browser, L: 'readonly' }` for `public/js/**`), `backend/tests/test_frontend_pages.py`

**Interfaces:** Produces `components/map.js` exports (section above), the vendored files, `app.css` base layout and mode classes.

- [ ] **Step 1: Controller gate (needs Devan's OK, R60):** ask Devan to approve downloading `leaflet@1.9.4` (npm tarball, ~1 MB; files kept ~150 KB). With OK: `export TEMP=E:/tmp TMP=E:/tmp; mkdir -p E:/tmp/leaflet && cd E:/tmp/leaflet && npm pack leaflet@1.9.4 --cache E:/tmp/npm-cache` (npm checks the registry's sha512 integrity), `tar -xzf leaflet-1.9.4.tgz`, copy the files above, record the `sha256sum` of `leaflet.js` and `leaflet.css` in the commit message. Without OK: stop the map tasks (M5b.2, 4 map part, 6, 7 map part, 11 map part) and report; non-map parts continue with the map slot showing `stateCard({kind: 'error', title: 'Peta belum tersedia'})`.
- [ ] **Step 2: Failing tests** (`test_frontend_pages.py`)
  - `test_leaflet_vendored`: `WEB_ROOT/"vendor/leaflet/leaflet.js"` exists and its text contains `"1.9.4"`; `LICENSE` exists; `leaflet.css` exists.
  - `test_map_pages_load_leaflet` (parametrized over `MAP_FILES = ["app/dasbor.html", "app/lahan.html", "app/analisis-detail.html"]`, skipping a file not yet created): `link[href="/vendor/leaflet/leaflet.css"]` present; a `script[src="/vendor/leaflet/leaflet.js"]` with `defer` precedes the first `type="module"` script; `/js/boot.js` is still the first script.
  - `test_app_css_linked` (all `APP_FILES` except `profil.html` and `segera.html`): `link[href="/css/app.css"]` after `/css/shell.css`.
- [ ] **Step 3:** pytest: FAIL.
- [ ] **Step 4: Implement `map.js`.** `createMap` fetches `/api/map-tiles` once per page (module-level promise), builds `L.map(el, {zoomControl: false})`, adds `L.control.zoom({zoomInTitle: 'Perbesar', zoomOutTitle: 'Perkecil'})`, base layers `{'Satelit': default, 'Peta jalan': osm}` with `L.control.layers`, `L.control.scale({imperial: false})`, default view Jember `[-8.17, 113.70]` zoom 12. A failed `/api/map-tiles` still returns a map (no base layer) plus the tile notice. `fieldPolygon` style: `{color: '#212624', weight: 2, fillColor: color, fillOpacity: 0.55}`; null color -> `{dashArray: '6 6', fillOpacity: 0}`.
- [ ] **Step 5:** pytest, `node --test`, eslint: PASS/clean.
- [ ] **Step 6:** Commit `feat(web): vendor Leaflet 1.9.4 and add the map component`.

### Task M5b.3: Shared libraries for the app screens

**Files:**
- Create: `frontend/public/js/lib/upload.js`, `lib/download.js`, `lib/labels.js`, `lib/view-state.js`, `js/components/chart.js`, `js/components/pager.js`; `frontend/tests/upload.test.js`, `labels.test.js`, `view-state.test.js`, `chart.test.js`, `budget.test.js`
- Modify: `frontend/public/js/lib/api.js` (`responseError`, `apiPage`), `lib/format.js` (four additions), `lib/ui.js` (`stateCard`), `js/shell.js` (`setBreadcrumb`), `css/app.css` (tables-to-cards, `.state`, `.crumbs`, `.pager`, `.chart`), `js/pages/profil-keamanan.js` (use `downloadFile` if M5a.12 added a local export handler); `frontend/tests/api.test.js`, `format.test.js`

**Interfaces:** Produces the `api`, `upload`, `download`, `format`, `labels`, `view-state`, `ui.stateCard`, `setBreadcrumb`, `chart`, `pager` exports in the section above.

- [ ] **Step 1: Failing tests**
  - `api.test.js`: existing tests unchanged and green after the refactor; `apiPage returns items and total` (stub response with header `X-Total-Count: 37` -> `{items: [...], total: 37}`; without the header -> `total === items.length`); `responseError` with 401 `session_expired` calls the handler once, with `{token: 'x'}` does not.
  - `upload.test.js` (a fake `globalThis.XMLHttpRequest` class recording `open`, `send`, `withCredentials`, exposing `upload.onprogress`, `onload`, `onerror`, `onabort`): `uploadFile resolves parsed json on 201`; `onProgress` receives `0.5` for `{loaded: 50, total: 100}`; `uploadFile network error -> offline ApiError` (`status 0`, `code 'offline'`, `detail === OFFLINE_MSG`); abort -> `code 'aborted'`; 413 `{detail: 'Ukuran file melebihi batas 30 MB', code: 'file_too_large'}` -> that code and detail; 401 `session_expired` -> unauthorized handler called.
  - `format.test.js`: `formatHa(1.25) === '1,25 ha'`, `formatHa(null) === '–'`, `formatHa(NaN) === '–'`; `formatDateOnly('2025-01-10') === '10 Jan 2025'`; `formatDateOnly('2026-12-31T17:30:00Z') === '01 Jan 2027'`; `formatBytes(12.3 * 1048576) === '12,3 MB'`; `formatBytes(870400) === '850 KB'`; `relativeDays` with `now = Date.parse('2026-12-09T02:00:00Z')`: `'2026-12-08T23:00:00Z'` -> `'hari ini'` (same WIB day), `'2026-12-07T10:00:00Z'` -> `'kemarin'`, `'2026-12-04T10:00:00Z'` -> `'4 hari lalu'`.
  - `labels.test.js`: `STAGES` equals the five TRD 6C names in order; every key of `STATUS_LABEL` is one of the five analysis statuses.
  - `view-state.test.js`: `stateForError(new ApiError(403, 'forbidden', 'Akses ditolak'))` -> `{kind: 'forbidden', title: 'Akses ditolak', body: 'Data ini milik pengguna lain.'}`; 404 -> `kind 'missing'`, `title 'Data tidak ditemukan'`; offline -> `body === OFFLINE_MSG`; `canEdit({user_id: 5}, {id: 5}) === true`, `canEdit({owner_id: 5}, {id: 6}) === false`, `canEdit({requested_by: 6}, {id: 6}) === true`.
  - `chart.test.js`: `scalePoints([0, 0.5, 1], {w: 100, h: 50, min: 0, max: 1}) === '0,50 50,25 100,0'`; a `null` in the middle splits the line into segments joined by `' M '` (`scalePoints([0, null, 1], …) === '0,50 M 100,0'`; the chart draws one `<path>` with `d = 'M' + result`); single value -> one point at `x = 0`.
  - `budget.test.js`: for every `public/js/pages/*.js`, follow relative `import … from '…'` and `import '…'` statements recursively (regex), concatenate unique files, `zlib.gzipSync(buf).length < 204800`; prints the size per page.
- [ ] **Step 2:** `node --test`: FAIL.
- [ ] **Step 3: Implement.** `api()` keeps its behaviour and now builds errors through `responseError`. `uploadFile` reads `xhr.response` as text then `JSON.parse` (bad JSON -> `server_error`). `stateCard` -> `<section class="state state-<kind>" role="status">` with icon (`alert` for forbidden/error/offline, `info` for missing/empty), `<h2>`, `<p>`, optional `.btn` link/button. `setBreadcrumb` inserts the nav as first child of `#main`; text "Dasbor" always first with `href="/app/dasbor"`. Tables-to-cards CSS: below 768 px `table.cards thead` visually hidden, `tr` as `.card`, each `td::before { content: attr(data-label) }`. `downloadFile` gets the name from `Content-Disposition` `filename="…"`, else the URL's last segment.
- [ ] **Step 4:** `node --test`, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): upload, download, labels, state, breadcrumb, chart and pager helpers`.

### Task M5b.4: Dasbor

**Files:**
- Create: `frontend/app/dasbor.html`, `frontend/public/js/pages/dasbor.js`, `js/lib/dashboard-flow.js`; `frontend/tests/dashboard-flow.test.js`
- Modify: `backend/app/pages.py` (`"/app/dasbor": "dasbor.html"`), `backend/tests/test_frontend_pages.py` (`test_segera_routes` drops dasbor), `css/app.css` (stat cards, alerts, feed)

**Interfaces:**
- Consumes: `createMap`, `fieldPolygon`, `overlay` (M5b.2); `stateCard`, `setBreadcrumb`, labels, format (M5b.3); `ready` (shell).
- Produces: `dashboard-flow.js` exports (section above).

- [ ] **Step 1: Failing tests**
  - `dashboard-flow.test.js`: `greeting(new Date('2026-12-09T00:30:00Z'))` -> `'Selamat pagi'` (07.30 WIB); `'2026-12-09T06:00:00Z'` -> `'Selamat siang'`; `'2026-12-09T09:00:00Z'` -> `'Selamat sore'`; `'2026-12-09T14:00:00Z'` -> `'Selamat malam'`. `overviewCards({field_count: 4, lahan_count: 1, total_ha: 3.2, damaged_ha: 0.24, classes: [{class: 'sangat_sehat', pct: 50.1, ha: 1.6}, {class: 'sehat', pct: 28.3, ha: 0.91}, {class: 'rusak', pct: 7.5, ha: 0.24}], latest_photo_date: '2026-12-07T00:40:00Z'}, Date.parse('2026-12-09T02:00:00Z'))` -> lahan `{value: '3,20 ha', note: '4 petak · 1 lahan'}`, sehat `{value: '78,4%', note: '2,51 ha'}`, rusak `{value: '0,24 ha', note: '7,5% dari luas tanam'}`, foto `{value: '2 hari lalu', note: '07 Des 2026, 07.40 WIB'}`; empty overview (`field_count 0`, no classes, null dates) -> values `'0,00 ha'`, `'–'`, `'–'`, `'Belum ada foto'`. `classPct([], ['sehat']) === null`.
  - `test_dasbor_markup`: `app/dasbor.html` has ids `greeting`, `stat-cards`, `peta`, `legend`, `alerts`, `feed`, `class-table` (inside an element with class `only-pro`), `layer-switch` (`only-pro`, radios named `layer` with values `health`, `ndvi`, `real`), text `"Peta Kesehatan Sawah"`, `"Warna selalu disertai nama kelas. Ketuk petak di peta untuk melihat rinciannya."`, links `/app/unggah` and `/app/lahan`.
- [ ] **Step 2:** `node --test`, pytest: FAIL.
- [ ] **Step 3: Implement** (wireframe screen 04 layout).
  - Greeting `"<greeting>, <nickname || full_name>"` in `#greeting` (the shell `<h1>` stays "Dasbor").
  - Four `.stat` cards from `overviewCards`; Pro adds rows below the map: class table (label + swatch, %, ha) from `overview.classes`, "Perkiraan panen: <n> ton" when `estimated_harvest_t` not null, "<n> petak hanya punya persentase (metadata foto tidak lengkap)" when `pct_only_count > 0`.
  - Map: features from `/api/dashboard/map`, `fieldPolygon(coords from GeoJSON [lng,lat] swapped, {color, name, label})`, popup with name, label, `formatPct(damaged_pct)` rusak, "Foto terakhir: <formatDateWib(photo_date)>", link "Lihat lahan" `/app/lahan/<id>`; fit bounds to all features. Pro layer switch: `health` (polygons filled), `ndvi` (each `properties.overlay` as `overlay()`, polygons outline only), `real` (each `real_overlay`; radio disabled with "(belum ada data)" when none).
  - Legend from `/api/health-classes`: swatch + `label_id` per class, Pro adds the range text "≥ 0,60" / "0,40–0,60" … from `ndvi_min`/`ndvi_max`.
  - Alerts (`overview.alerts`): each `message` as text with a link "Periksa" to `/app/lahan/<link.field_id>`; none -> "Tidak ada petak yang perlu dicek."
  - Feed "Unggahan terbaru": `GET /api/analyses?limit=5` -> `formatDateWib(finished_at || queued_at)`, field name (from the map features, else "Belum ditautkan"), `STATUS_LABEL`, link `/app/analisis/<id>`; plus "Diperbarui <HH.mm> WIB" and a "Muat ulang" button that reloads all four calls.
  - Empty: `field_count === 0` -> `stateCard({kind: 'empty', title: 'Belum ada data pemantauan', body: 'Unggah foto drone pertama Anda, atau tambahkan lahan dulu.', action: {label: 'Unggah Foto Drone', href: '/app/unggah'}})` plus a second link "Tambah Lahan" `/app/lahan#tambah`, map hidden. Any load error -> `stateCard(stateForError(err))`.
- [ ] **Step 4:** `node --test`, pytest, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): Dasbor with overview, health map, alerts and latest uploads`.

### Task M5b.5: Lahan & Petak list (Amatir cards, Profesional table, import, export, bulk)

**Files:**
- Create: `frontend/public/js/pages/lahan.js`, `js/lib/fields-flow.js`; `frontend/tests/fields-flow.test.js`
- Modify: `frontend/app/lahan.html` (full page), `backend/app/pages.py` (`"/app/lahan": "lahan.html"`), `backend/tests/test_frontend_pages.py`, `css/app.css` (field cards, plot table, filter bar, action bar)

**Interfaces:**
- Consumes: `apiPage`, `downloadFile`, `renderPager`, `stateCard`, `createMap`, `fieldPolygon`, `lineChart`, labels, format.
- Produces: `fields-flow.js` exports; in `lahan.js`, a page context `ctx = {me, map, fields: Map<id, FieldOut>, groups, reload(): Promise<void>, select(id): void}` passed to `lahan-edit.js` (M5b.6) and `lahan-detail.js` (M5b.7) as `init(ctx)` / `openDetail(id, ctx)`. Element ids used by later tasks: `#peta`, `#panel`, `#tools`, `#detail`.

- [ ] **Step 1: Failing tests**
  - `fields-flow.test.js`: `toApiDate('2025-01-10') === '10 Jan 2025'`, `toApiDate('2025-05-03') === '3 May 2025'`, `toApiDate('') === null`; `fromApiDate('10 Jan 2025') === '2025-01-10'`, `fromApiDate('3 Aug 2025') === '2025-08-03'`, `fromApiDate(null) === null`. `buildTree` with Lahan 1, Petak 2 and 3 (parent 1), sub-Petak 4 (parent 2), orphan 5 (parent 99) -> roots `[1, 5]`, `1.children = [2, 3]`, `2.children = [4]`. `cardModel` for a Lahan with `summary.classes` sehat 70 / sangat_sehat 10 and `attentionIds = {3}` -> `sehat: '80,0%'`, `attention: 1`; Petak without analysis -> `sehat: 'Belum dianalisis'`, `photo: 'Belum ada foto'`. `plotRow` for a field (`id 12`, `name 'Petak C'`, `area_ha 1.25`, `variety 'Inpari 32'`, `planted '10 Jan 2025'`, `growth_phase 'generative'`, `days_after_planting 63`, `latest {ndvi_mean 0.523, ndvi_std 0.1, pct_sehat 70, dominant_label 'Sehat', photo_date '2026-12-05T00:40:00Z'}`) and parent `'Lahan Sabrang'` -> cells `['12', 'Petak C', '1,25', 'Inpari 32', '10 Jan 2025', 'Generatif · 63 HST', '0,52', '0,10', '70,0%', 'Sehat', '05 Des 2026, 07.40 WIB']`; no latest -> last five cells `'–'`. `fieldQuery({q: 'sabrang', parent: '', health: 'rusak', phase: null, page: 2, limit: 50}) === '?q=sabrang&health_class=rusak&page=2&limit=50'`. `bulkSummary({queued: [{}, {}], skipped: [{field_id: 3, detail: 'Belum ada foto untuk lahan ini.'}]})` -> `text '2 petak diantrekan, 1 dilewati.'`, `skipped ['Petak #3: Belum ada foto untuk lahan ini.']`. `importSummary({created: [{}, {}], errors: [{index: 2, name: null, detail: 'Bentuk petak tidak valid.'}]})` -> `text '2 petak dibuat, 1 gagal.'`, `errors ['Fitur 3: Bentuk petak tidak valid.']`.
  - `test_lahan_markup`: route `/app/lahan` -> `lahan.html`; ids `peta`, `panel`, `tools`, `detail`, `field-cards` (`only-amatir`), `plot-table` (`only-pro`, a `<table class="cards">` whose `<th>` texts equal `PLOT_COLUMNS` plus a first select-all checkbox column labelled "Pilih semua"); `.only-pro` text `"Sistem koordinat: WGS 84 (EPSG:4326)"`; filter controls labelled "Cari", "Lahan", "Kelas NDVI", "Fase"; file input `accept=".geojson,.json,.kml,.zip"` labelled "Impor batas lahan"; buttons "Tambah Lahan", "+ Petak Baru", "Analisis ulang", "Bandingkan tren", "Ekspor CSV", "Ekspor GeoJSON".
- [ ] **Step 2:** `node --test`, pytest: FAIL.
- [ ] **Step 3: Implement.**
  - Load: `me = await ready`; all own fields via `apiPage('/api/fields?limit=100&page=N')` until `total` (comment `// shortcut: loads every field page; fine below ~1000 fields, page on demand when larger`); `GET /api/dashboard/alerts` for `attentionIds`; `GET /api/groups/mine`. Map draws every field with a boundary coloured by `latest.dominant_color`; clicking a polygon or row or card calls `ctx.select(id)` -> `history.pushState({}, '', '/app/lahan/<id>')` and `openDetail(id, ctx)` (stub until M5b.7: scroll the row into view). Page load with `/app/lahan/<id>` opens it; `popstate` follows.
  - Amatir: one `.card` per root of `buildTree` with `cardModel` text; "N petak perlu dicek" badge when `attention > 0`; buttons "Lihat di Peta" (fits the polygon, focuses the map region) and "Unggah Foto Baru" (`/app/unggah?lahan=<id>`). Empty: `stateCard({kind: 'empty', title: 'Belum ada lahan', body: 'Tambahkan lahan pertama Anda: beri nama, gambar batasnya di peta, lalu simpan.', action: {label: 'Tambah Lahan', onClick: …}})`.
  - Pro: header CRS line; filters (search `q` debounced 300 ms, Lahan select = roots, Kelas NDVI select from `/api/health-classes`, Fase select from `PHASE_LABEL`) -> `apiPage('/api/fields' + fieldQuery(...))` with `limit 50` and `renderPager`; rows from `plotRow` with `td[data-label]` = column name; row checkbox `aria-label="Pilih <name>"`; action bar shows "<n> dipilih". "Analisis ulang" (1..100 selected) -> `POST /api/fields/bulk/reanalyze` -> toast `bulkSummary.text`; skipped lines in an `.alert.w` under the bar. "Bandingkan tren" (2..5 selected, else the button explains "Pilih 2 sampai 5 petak.") -> fetch each `/timeseries`, show `lineChart` of `ndvi_mean` per field (series name = field name, labels = dates) in a `dialog.modal` "Bandingkan tren".
  - Export: `downloadFile('/api/fields/export?format=csv' + current filters)` and `geojson`. Import: file chosen -> optional "Masukkan ke lahan" select -> `POST /api/fields/import` (FormData `file`, `parent_field_id`) -> `dialog.modal` "Hasil impor" with `importSummary` and error list; `ctx.reload()`. Errors (`import_invalid`, `file_too_large`, `rate_limited`) inside that dialog.
  - Mode switch (`sawahku:mode`) re-renders the panel; filters reset on switch.
- [ ] **Step 4:** `node --test`, pytest, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): Lahan & Petak list with field cards, plot table, import, export and bulk actions`.

### Task M5b.6: Map drawing tools (Tambah Lahan, Petak Baru, ubah titik, belah, ukur, hapus)

**Files:**
- Create: `frontend/public/js/lib/geo.js`, `js/components/map-draw.js`, `js/pages/lahan-edit.js` (exports `init(ctx)`); `frontend/tests/geo.test.js`
- Modify: `frontend/app/lahan.html` (`#tools` toolbar and `<dialog class="modal" id="field-dialog">` form), `js/pages/lahan.js` (calls `init(ctx)`), `backend/tests/test_frontend_pages.py`, `css/app.css` (toolbar, vertex markers 2.75rem, draw hint bar)

**Interfaces:**
- Consumes: `ctx` (M5b.5), `createMap`/`fieldPolygon`, `fieldPayload`, `toApiDate`, `PHASE_LABEL`, `confirmLeave`, `showApiError`.
- Produces: `geo.js`, `map-draw.js` exports (section above); `lahan-edit.js` `init(ctx)`; exported helper `openFieldDialog(ctx, {field?, parentId?, coords})` reused by M5b.7 for "Ubah data".

- [ ] **Step 1: Failing tests**
  - `geo.test.js`: square `[[-8.3, 113.6], [-8.3, 113.601], [-8.301, 113.601], [-8.301, 113.6]]` -> `ringProblem === null`, `approxAreaHa` between 1.20 and 1.25; bow-tie `[[-8.3, 113.6], [-8.301, 113.601], [-8.3, 113.601], [-8.301, 113.6]]` -> `'Garis batas tidak boleh saling memotong. Ubah titik yang bersilangan.'`; two points -> `'Batas lahan butuh minimal 3 titik.'`; a point at lng `-8.3` -> `'Titik di luar wilayah Indonesia. Periksa urutan lintang dan bujur.'`; more than 500 points -> `'Batas lahan paling banyak 500 titik.'`. `pathLengthM([[-8.3, 113.6], [-8.3, 113.601]])` within 0.5 m of 110.0 (haversine). `parseCoordText('-8.3001, 113.6002\n-8.3001 113.6012\n\n-8.3011;113.6012')` -> 3 points; `'-8.3, abc'` -> `{error: 'Baris 1 tidak dapat dibaca. Tulis: lintang, bujur (contoh: -8.3001, 113.6002).'}`. `acceptGpsPoint(null, {lat: -8.3, lng: 113.6, accuracy: 8}) === true`; accuracy 25 -> false; second point 2 m away -> false; 4 m away -> true. `toLngLat([[-8.3, 113.6]])` deep-equals `[[113.6, -8.3]]`.
  - `test_lahan_tools_markup`: `#tools` buttons "Gambar batas", "Ubah titik", "Belah petak", "Ukur jarak", "Hapus" (each inside `.only-pro`), "Tambah Lahan" (both modes); the Tambah Lahan panel has a three-step `<ol>` with "Beri nama", "Tentukan batas", "Simpan"; choices "Gambar di peta", "Jalan menyusuri pematang (GPS)", "Ketik koordinat" (textarea labelled "Titik koordinat, satu per baris"); `field-dialog` form inputs `name` (required), `parent_field_id` (select), `variety`, `planted` (`type="date"`), `growth_phase` (select), `village`, `manual_area_ha` (`only-pro`, `type="number"`, `step="0.0001"`), `farmer_group_id` (select, first option "Tidak dibagikan").
- [ ] **Step 2:** `node --test`, pytest: FAIL.
- [ ] **Step 3: Implement.**
  - `ringProblem` order of checks: count < 3, count > 500, any point outside `ID_BOUNDS`, any two non-adjacent edges intersect (orientation test, O(n²), comment `// shortcut: O(n²) edge test, fine up to the 500-point cap`).
  - Tambah Lahan (both modes; `#tambah` in the URL opens it): step 1 name; step 2 one of: draw (`startDraw(kind 'polygon')`, hint bar "Ketuk peta untuk menaruh titik batas. Titik: N · ± X ha", buttons "Urungkan titik", "Selesai", "Batal"), GPS walk (`navigator.geolocation.watchPosition(…, {enableHighAccuracy: true})`, points through `acceptGpsPoint`, live "Akurasi ± N m · Titik: N", buttons "Mulai jalan" / "Selesai"; `PERMISSION_DENIED` -> "Izin lokasi ditolak. Aktifkan lokasi di pengaturan browser, atau gambar batas di peta."; other errors -> "Lokasi belum didapat. Pastikan GPS aktif dan Anda di tempat terbuka."), or typed coordinates (`parseCoordText`); step 3 shows `± X ha` and "Simpan". Every path runs `ringProblem` before step 3; the message goes into the panel's alert. Save -> `openFieldDialog` -> `POST /api/fields` `fieldPayload(values, coords)` -> toast "Lahan disimpan." -> `ctx.reload()`, `ctx.select(newId)`. `confirmLeave` while points exist and not saved.
  - "+ Petak Baru" (Pro, needs a selected field): same draw path, dialog prefilled `parent_field_id` = selected id.
  - "Ubah titik" (Pro, selected field with boundary): `startEdit` on its coords; "Simpan bentuk" -> `ringProblem` -> `PUT /api/fields/{id} {coords}` -> toast "Bentuk lahan disimpan."
  - "Belah petak" (Pro): `startDraw(kind 'line', minPoints 2)`; "Belah" -> `POST /api/fields/{id}/split {line: {type: 'LineString', coordinates: toLngLat(points)}}` -> toast "Petak dibelah menjadi <A> dan <B>."; `split_invalid`/`no_boundary` -> the detail in the hint bar.
  - "Ukur jarak": `startDraw(kind 'line')`, hint "Jarak: <formatDecimal(m, 1)> m" (km with 2 decimals from 1000 m); nothing saved.
  - "Hapus" (selected field): `dialog.modal` "Hapus <name>?" / "Petak di dalamnya ikut terhapus. Foto dan hasil analisis tetap tersimpan." buttons "Ya, hapus" / "Batal" -> `DELETE` -> toast "Lahan dihapus." -> `history.pushState` to `/app/lahan`.
  - Tools for a field `canEdit` false (admin viewing a farmer's field) are hidden.
  - Field dialog: `planted` through `toApiDate`; `farmer_group_id` options from `ctx.groups`; 422/403 (`parent_cycle`, `not_group_member`, `invalid_date`) shown inside the dialog via `showApiError` (field map `planted` -> `planted`).
- [ ] **Step 4:** `node --test`, pytest, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): map tools to add, draw, walk, edit, split, measure and delete plots`.

### Task M5b.7: Lahan detail panel (info, latest result, zones, trend)

**Files:**
- Create: `frontend/public/js/pages/lahan-detail.js` (exports `openDetail(id, ctx)`, `closeDetail(ctx)`)
- Modify: `frontend/app/lahan.html` (`#detail` template sections), `js/pages/lahan.js` (wire `openDetail`), `backend/tests/test_frontend_pages.py`, `css/app.css`

**Interfaces:**
- Consumes: `ctx`, `openFieldDialog` (M5b.6), `startDraw` (M5b.6), `lineChart`, `stateCard`, `stateForError`, `canEdit`, `setBreadcrumb`, labels, format.
- Produces: `openDetail(id, ctx)`; detail section ids `detail-info`, `detail-latest`, `detail-children`, `detail-zones`, `detail-trend`, `detail-compare`, `detail-drift` (the last two filled by M5b.8).

- [ ] **Step 1: Failing test** `test_lahan_detail_markup`: `#detail` contains headings "Info lahan", "Analisis terakhir", "Petak di lahan ini", "Zona", "Tren", "Bandingkan dua analisis" (`only-pro`), "Perubahan antar tanggal" (`only-pro`); buttons "Ubah data", "Unggah Foto Baru", "Gambar zona" (`only-pro`), "Tutup detail"; checkbox `create_petak` labelled "Jadikan petak baru".
- [ ] **Step 2:** pytest: FAIL.
- [ ] **Step 3: Implement.**
  - `GET /api/fields/{id}` (also works for an admin, audited); errors -> `stateCard(stateForError(err))` in `#detail`. Breadcrumb `Dasbor > Lahan & Petak > <name>`; `document.title` `<name> · Sawahku`. Phones/tablets: the detail replaces the list under the map and "Tutup detail" returns; desktop: it replaces the list in the side panel. Focus moves to the detail `<h2>`.
  - Info: area (`manual_area_ha` wins, labelled "luas isian"), variety, "Tanam <date> · <phase> · <HST> HST", group name (or "Tidak dibagikan"), "Foto terakhir: <formatDateWib(latest.photo_date) or 'belum ada'>". Buttons "Ubah data" (`openFieldDialog` with the field; hidden when `!canEdit`), "Unggah Foto Baru" (`/app/unggah?lahan=<id>`).
  - Analisis terakhir: dominant label + swatch, `% sehat`, "Rusak <formatPct> · <formatHa>", `AREA_SOURCE_LABEL`, link "Lihat hasil" `/app/analisis/<latest.analysis_id>`; the map shows the latest overlay of this field when `/api/analyses/{id}` has `overlay.bounds` (polygon outline only). No latest -> "Belum ada analisis untuk lahan ini." + Unggah link.
  - Petak di lahan ini (only when `summary`): class rows (label, swatch, %, ha) from `summary.classes`, `summary.field_count` petak, and the child list (links that call `ctx.select`).
  - Zona: `GET /api/fields/{id}/subplots`; each zone outlined dashed on the map; row "<plot_id> · <formatHa(area_ha)> · <dominant class of class_breakdown or 'tanpa data NDVI'>" (Pro adds `avg_ndvi`); "Hapus" (owner, confirm dialog) -> `DELETE /api/subplots/{id}`. "Gambar zona" (Pro, owner): `startDraw('polygon')` -> name input "Nama zona" + `create_petak` -> `POST /api/fields/{id}/subplots {plot_id, coords, create_petak}`; `outside_field` detail shown in the hint bar; `create_petak` success -> `ctx.reload()`.
  - Tren: `GET /api/fields/{id}/timeseries` -> Amatir: `lineChart` of `% sehat` (pct of `sangat_sehat` + `sehat` from `points[].classes`) and the sentence "Padi sehat naik/turun <x> poin sejak foto sebelumnya." (or "Belum cukup foto untuk melihat tren." with fewer than 2 points); Pro: `lineChart` of `ndvi_mean` (y 0..1) and a table date / `SOURCE_LABEL` / model / mean / rusak % / rusak ha; CycleGAN points drawn as a second series named "CycleGAN (pembanding)".
- [ ] **Step 4:** pytest, `node --test`, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): Lahan detail panel with latest result, zones and trend`.

### Task M5b.8: Compare two analyses and drift (Profesional)

**Files:**
- Modify: `frontend/public/js/pages/lahan-detail.js` (two sections), `js/lib/analysis-flow.js` (create with `compareRows` only if M5b.11 has not created it yet; otherwise add), `frontend/tests/analysis-flow.test.js`, `css/app.css`

**Interfaces:**
- Consumes: `hotspotRect`, `SOURCE_LABEL`, `STATUS_LABEL`, format.
- Produces: `export function compareRows(res) -> [{label, a, b, delta}]` in `analysis-flow.js` (strings ready to show; `delta` like `'+4,2'` / `'-1,0'` / `'–'`).

- [ ] **Step 1: Failing test** `compareRows` on `{a: {...}, b: {...}, diff: {ndvi_mean: 0.05, damaged_pct: -2, damaged_ha: null, classes: [{label: 'Sehat', pct_a: 40, pct_b: 44.2, delta: 4.2}, {label: 'Non Vegetasi', pct_a: null, pct_b: 3, delta: null}]}}` -> class rows `{label: 'Sehat', a: '40,0%', b: '44,2%', delta: '+4,2'}` and `{label: 'Non Vegetasi', a: '–', b: '3,0%', delta: '–'}`; plus rows "NDVI rata-rata" (`delta '+0,05'`) and "Rusak (%)".
- [ ] **Step 2:** `node --test`: FAIL.
- [ ] **Step 3: Implement.**
  - Bandingkan: options from `GET /api/fields/{id}/analyses?limit=100` filtered to done statuses, text "<formatDateWib> · <SOURCE_LABEL>"; two selects "Analisis A" / "Analisis B" (defaults: second newest / newest) and "Bandingkan" -> `/compare?a=&b=` -> table "Kelas · A · B · Selisih (poin)"; `schemes_differ` -> `.alert.i` "Kedua analisis memakai skema kelas berbeda; kelas yang tidak ada di salah satunya ditandai –."; `not_same_field`/`not_ready` details in the section's alert.
  - Perubahan antar tanggal: same two selects ("Dari" / "Ke") and "Hitung perubahan" -> `/drift?from=&to=` -> `summary` text, "Memburuk <degraded_pct>% · Membaik <improved_pct>%", class before/after table, hotspots as `hotspotRect` (degraded when `avg_change < 0`, red outline `#d73027`, else `#1a9850`, both with tooltip "Memburuk"/"Membaik" + `avg_change`), list of hotspots with text; `warning` -> `.alert.w`; `drift_needs_two` -> its detail as an info state.
- [ ] **Step 4:** `node --test`, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): compare two analyses and drift hotspots in the plot detail`.

### Task M5b.9: Unggah Foto Drone (Amatir 3 steps, Profesional batch and settings, GeoTIFF)

**Files:**
- Create: `frontend/app/unggah.html`, `frontend/public/js/pages/unggah.js`, `js/lib/upload-flow.js`; `frontend/tests/upload-flow.test.js`
- Modify: `backend/app/pages.py` (`"/app/unggah": "unggah.html"`), `backend/tests/test_frontend_pages.py`, `css/app.css` (drop zone, upload progress card, check table, settings panel)

**Interfaces:**
- Consumes: `uploadFile` (M5b.3), `api`, `apiPage`, `confirmLeave`, labels, format, `PATCH /api/batches/{id}` (M5b.1).
- Produces: `upload-flow.js` exports (section above); navigation to `/app/unggah/batch/<id>` (M5b.10) or `/app/analisis/<id>` (M5b.11).

- [ ] **Step 1: Failing tests**
  - `upload-flow.test.js`: `classifyFiles([{name: 'DJI_0001.JPG', size: 5e6, type: 'image/jpeg'}, {name: 'a.jpeg', size: 1, type: ''}])` -> `kind 'jpeg'`, 2 files, no errors; `{name: 'big.jpg', size: 31 * 1048576}` -> error `'Ukuran foto maksimal 30 MB.'`; `{name: 'x.png', type: 'image/png'}` -> `'Format tidak didukung. Pilih foto JPEG atau GeoTIFF.'`; `{name: 'ortho.tif', size: 2e8}` alone -> `kind 'tiff'`; two TIFFs -> `kind 'tiff'`, 1 file, error `'Pilih satu GeoTIFF setiap kali unggah.'`; one JPEG + one TIFF -> `kind 'jpeg'`, error on the TIFF `'Unggah GeoTIFF terpisah dari foto JPEG.'`; 51 JPEGs -> 50 files, error `'Maksimal 50 foto per unggahan.'`; TIFF `size 1024 * 1048576 + 1` -> `'Ukuran GeoTIFF maksimal 1 GB.'`. `canStart([{state: 'done'}, {state: 'failed'}]) === false`; `canStart([{state: 'done'}]) === true`; `canStart([]) === false`. `stageIndex('unggah') === 0`, `('selesai') === 5`. `estimateText(30) === 'kurang dari 1 menit'`, `estimateText(200) === 'sekitar 4 menit'` (ceil). `settingsPayload({model_version_id: '2', tile_size_px: '256', skip_without_gps: true, save_geotiff: false, thresholds: {sangat_sehat: '0.6', sehat: '0.4', kurang_sehat: '0.2', rusak: '0'}}, {scheme_is_active: true})` -> `{model_version_id: 2, tile_size_px: 256, skip_without_gps: true, save_geotiff: false, user_thresholds: {sangat_sehat: 0.6, sehat: 0.4, kurang_sehat: 0.2, rusak: 0}}`; with `scheme_is_active: false` -> `user_thresholds: null`; thresholds equal to the defaults -> `user_thresholds: null`.
  - `test_unggah_markup`: text `"Foto disimpan utuh tanpa kompresi."` and `"Bila sinyal putus, tekan Coba Lagi."`; `.only-amatir` `<ol>` steps "Pilih lahan", "Pilih foto", "Lihat hasil"; select `field_id` labelled "Foto ini untuk lahan mana?" with first option "Cocokkan otomatis lewat GPS foto"; file input `multiple`, `accept=".jpg,.jpeg,.tif,.tiff,image/jpeg,image/tiff"`, labelled "Pilih foto JPEG atau GeoTIFF"; buttons "Mulai Analisis" (`only-amatir`) and "Mulai Pemrosesan" (`only-pro`); `.only-pro` settings: select `model_version_id` ("Model"), select `tile_size_px` ("Ukuran tile inferensi"), four number inputs named `th_sangat_sehat`, `th_sehat`, `th_kurang_sehat`, `th_rusak` with `step="0.01" min="-1" max="1"`, button "Kembalikan bawaan", checkboxes `skip_without_gps` ("Lewati foto tanpa GPS"), `save_geotiff` ("Simpan NDVI sebagai GeoTIFF"), a disabled switch `mosaic` labelled "Gabungkan foto bertampalan (segera hadir)"; radios `ortho_kind` values `rgb` ("Foto RGB") and `ndvi_real` ("NDVI asli (multispektral)") inside `.only-pro`; check table `<table class="cards" id="check-table">` headers "File", "Format", "Ukuran", "Kamera", "Waktu ambil", "Lintang", "Bujur", "Ketinggian (m)", "Pitch gimbal", "GSD (cm/px)", "Status".
- [ ] **Step 2:** `node --test`, pytest: FAIL.
- [ ] **Step 3: Implement.**
  - Field select from all own fields (`?lahan=<id>` preselects); empty value = `field_id` null (backend auto-links each photo by GPS).
  - Drop zone (`<label>` wrapping the file input plus `dragover`/`drop` on the zone, keyboard via the input) -> `classifyFiles`; errors listed per file in an `.alert.w`; one Upload Progress Card per accepted file: name, `formatBytes`, `<progress max="1">` with `aria-label="Unggah <name>"`, state text ("Menunggu", "Mengunggah <n>%", "Terunggah", "Gagal: <detail>"), buttons "Coba Lagi" (failed) and "Hapus" (removes from the list; for uploaded JPEGs also `DELETE /api/batches/{id}/files/{image_id}`).
  - Estimated time line: "Perkiraan waktu proses: <estimateText(files × 40)>" (updated from `summary.estimated_seconds` when known).
  - JPEG, Amatir: "Mulai Analisis" -> `POST /api/batches {field_id, settings: null}` -> upload each file sequentially with `uploadFile('/api/batches/{id}/files', form)` (one at a time: one dropped file never stalls the rest; failures keep going) -> when `canStart` -> `POST /start` -> `location.assign('/app/unggah/batch/<id>')`. With failed files the page stops before start and shows "Ada foto yang gagal terunggah. Tekan Coba Lagi atau hapus foto itu, lalu tekan Mulai Analisis lagi." (button re-enabled; re-press uploads only failed/waiting rows and then starts).
  - JPEG, Profesional: adding files creates the batch at once with the current settings and uploads immediately; each `BatchFileOut` fills a check-table row (format, size, camera, `formatDateWib(captured_at)`, lat/lng 6 decimals, altitude, pitch, GSD, `METADATA_LABEL` + `FLAG_LABEL` badges, rows with flags get `.flag` and the text, not colour only). Changing a setting while the batch is `uploading` -> `PATCH /api/batches/{id} {settings: settingsPayload(...)}` (debounced 500 ms; 422 shown under the settings panel). Header "Batch <code>" and the stage tracker (`STAGES`, current = "Unggah"). "Mulai Pemrosesan" enabled by `canStart` -> `POST /start` (`batch_empty` with skip-GPS -> its detail) -> batch page.
  - Settings panel: models from `/api/model-versions?selectable=true` (option text `name`, "(bawaan)" for `is_default`, `notes` shown under the select); tile sizes from the chosen model's `supported_tile_sizes`; thresholds prefilled from `/api/health-classes` lower bounds (`ndvi_min`) and hidden with the note "Model ini memakai skema kelasnya sendiri; batas kelas dapat diubah setelah hasil keluar." when `model.scheme_id` is not the active scheme; client `checkBounds` (M5b.11's function; until it exists, the server's 422 is shown).
  - GeoTIFF (both modes): "Mulai Analisis"/"Mulai Pemrosesan" -> `uploadFile('/api/orthomosaic/upload', form{file, kind: Pro choice or 'rgb', field_id})` -> on success `POST /api/analyses {orthomosaic_id, field_id, ndvi_source: kind === 'ndvi_real' ? 'real_multispectral' : 'synthetic_pix2pix', model_version_id, tile_size_px, user_thresholds}` (model/tile/thresholds omitted for real NDVI and in Amatir) -> `location.assign('/app/analisis/<id>')`. `invalid_crs`-style 422 details shown on the card.
  - `confirmLeave` while any row is `uploading` or the batch is not started. Amatir tips card "Tips foto": "Salin foto langsung dari kartu SD drone, jangan lewat WhatsApp (data lokasi bisa hilang).", "Arahkan kamera tegak lurus ke bawah.", "Usahakan satu foto mencakup seluruh petak.", plus "Anda boleh menutup halaman setelah unggahan selesai; hasil tersimpan di Riwayat Analisis." (R76).
- [ ] **Step 4:** `node --test`, pytest, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): Unggah Foto Drone with batch upload, retry, check table, settings and GeoTIFF route`.

### Task M5b.10: Batch progress page

**Files:**
- Create: `frontend/public/js/pages/batch.js`
- Modify: `frontend/app/batch.html` (full page), `backend/tests/test_frontend_pages.py`, `css/app.css` (stage tracker)

**Interfaces:** Consumes `stageIndex`, `STAGES`, `estimateText`, `STATUS_LABEL`, `FLAG_LABEL`, `stateForError`, `setBreadcrumb`. Produces the Processing Stage Tracker markup (`<ol class="stages">`, each `<li>` with `data-state="done|current|todo"` and a visually hidden "(selesai)"/"(sedang berjalan)" suffix) reused by M5b.11 (copy the markup pattern; no shared module needed).

- [ ] **Step 1: Failing test** `test_batch_markup`: `batch.html` has `id="stages"` (an `<ol>`), `id="batch-summary"`, `id="batch-files"`, button "Mulai Pemrosesan" (hidden by default), text "Foto disimpan utuh tanpa kompresi.".
- [ ] **Step 2:** pytest: FAIL.
- [ ] **Step 3: Implement.** Id from `location.pathname`; `GET /api/batches/{id}` now and every 4 s while `stage !== 'selesai'` (paused while `document.hidden`, stops on any error -> `stateCard(stateForError(err))`). Breadcrumb `Dasbor > Unggah Foto Drone > <code>`. Amatir: "<done> dari <files> foto selesai" + `<progress>`, one card per file: name, `STATUS_LABEL[analysis_status]`, "Lihat hasil" `/app/analisis/<analysis_id>` when done, failed -> "Coba lagi" -> `POST /api/analyses/{id}/retry` (capture the button before `await`). Pro: code, stage tracker, summary "<files> file · <total_mb> MB · cakupan <formatHa(coverage_ha)> · perkiraan <estimateText>", full check table as in M5b.9 plus an "Analisis" column (status + link). A batch still `uploading` (user left the upload page): note "Unggahan batch ini belum dimulai." and the "Mulai Pemrosesan" button -> `POST /start` (R63). When `stage === 'selesai'` and exactly one file: link "Lihat hasil" prominent.
- [ ] **Step 4:** pytest, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): batch progress page with stage tracker and per-file results`.

### Task M5b.11: Hasil Analisis (overlay, threshold bar, readout, fallback)

**Files:**
- Create: `frontend/public/js/pages/analisis-detail.js`, `js/components/threshold-bar.js`, `js/lib/analysis-flow.js` (or add to it if M5b.8 created it); `frontend/tests/analysis-flow.test.js`
- Modify: `frontend/app/analisis-detail.html` (full page), `backend/tests/test_frontend_pages.py`, `css/app.css` (bar, readout)

**Interfaces:**
- Consumes: `createMap`, `overlay`, `hotspotRect`, labels, format, `stateForError`, `canEdit`, `setBreadcrumb`.
- Produces: `analysis-flow.js` exports and `renderThresholdBar` (section above).

- [ ] **Step 1: Failing tests**
  - `analysis-flow.test.js`: `readout` on `{status: 'completed', class_breakdown: [{class: 'sangat_sehat', pct: 50, ha: 0.5}, {class: 'sehat', pct: 30, ha: 0.3}, {class: 'rusak', pct: 10, ha: 0.1}], damaged_pct: 11.1, damaged_ha: 0.1, total_area_ha: 1.0, area_source: 'exif_estimated'}` -> `sehatPct 80`, `sehatHa 0.8`, `totalHa 1.0`, `pctOnly false`; `readout pct-only` (`status 'completed_pct_only'`, rows with `ha: null`, `total_area_ha null`, `area_source 'none'`) -> `sehatHa null`, `totalHa null`, `damagedHa null`, `pctOnly true`. `editableBounds({sangat_sehat: 0.6, sehat: 0.4, kurang_sehat: 0.2, rusak: 0, non_vegetasi: -1})` -> four entries, no `non_vegetasi`. `checkBounds([{code: 'sangat_sehat', lo: 0.6}, {code: 'sehat', lo: 0.6}, …])` -> `'Batas bawah kelas harus menurun dari kelas tertinggi ke terendah.'`; a value `1.2` -> `"Batas kelas 'sangat_sehat' harus berada di antara -1 dan 1."`; descending valid -> `null`. `barSegments` with the default thresholds and five class rows -> widths `[33.33, 16.67, 16.67, 16.67, 16.67]` (sangat sehat first, 2 dp), `from`/`to` of `sehat` = `0.4`/`0.6`; a `non_vegetasi` lower bound of `-1` is drawn from `-0.2`. `stageFor('queued') === 2`, `stageFor('completed') === 5`.
  - `test_analisis_detail_markup`: ids `stages`, `result-map`, `overlay-img` (an `<img>` with `alt`), `threshold-bar`, `readout`, `class-table`, `fallback` (hidden), `meta` (`only-pro`), `stats` (`only-pro`), `hotspots` (`only-pro`); texts "Indeks Rentang NDVI (sintetis)", "Pilih lahan", "Isi luas manual"; input `manual_area_ha` (`type="number"`, `min="0.0001"`, `step="0.0001"`, label "Luas lahan (ha)"); buttons "Terapkan batas", "Kembalikan bawaan" (both `only-pro`), "Coba lagi", "Buat pembanding CycleGAN" (`only-pro`).
- [ ] **Step 2:** `node --test`, pytest: FAIL.
- [ ] **Step 3: Implement.**
  - Load `GET /api/analyses/{id}`; queued/running -> stage tracker (`stageFor`), "Perkiraan selesai dalam beberapa menit. Anda boleh menutup halaman ini." and poll every 4 s (paused while hidden; stops on done or error). Errors -> `stateCard(stateForError(err))`. Breadcrumb `Dasbor > Riwayat Analisis > Analisis #<id>`.
  - Failed: `.alert.d` "Analisis gagal" + `error_message`; "Coba lagi" when `can_retry` -> `POST /retry` -> resume polling.
  - Done: map with `overlay(a.overlay)` when `overlay.bounds` (plus the field polygon outline when `field_id`, fit to bounds); without bounds the map is hidden and `#overlay-img` shows the overlay URL with alt "Peta NDVI sintetis hasil analisis" and the note "Foto tidak punya koordinat, jadi peta ditampilkan tanpa latar satelit.".
  - Readout (Effective Area Readout): Amatir sentences "Padi sehat: <formatPct(sehatPct)> (<formatHa(sehatHa)>)" (ha part omitted when null), "Padi rusak: …", "Luas yang dinilai: <formatHa(totalHa)>", `AREA_SOURCE_LABEL`; Pro adds the class table (swatch, label, %, ha, pixels) and `stats` (mean/min/max/std with 3 decimals, valid/nodata pixels), `model.name`, `scheme.name` + `source_citation`, `scheme.differs_from_active` -> `.alert.i` "Hasil ini memakai skema <name>, bukan skema aktif.", `disclaimer` as `.alert.i`, duration, and for `image_id` the drone metadata from `GET /api/images/{image_id}` (camera, capture date, lat/lng, altitude, gimbal pitch, `METADATA_LABEL`, `missing`).
  - Threshold bar (`renderThresholdBar`): segments from `barSegments` with each class name inside or below its segment (never colour alone); Amatir `editable false` (names only, no numbers); Pro numbers at boundaries and four labelled number inputs (`editableBounds`) + "Terapkan batas" -> `checkBounds` -> `PATCH /thresholds {lower_bounds}` -> re-render everything from the response; "Kembalikan bawaan" -> `PATCH {lower_bounds: null}`; 422/409 (`invalid_thresholds`, `raster_missing`) shown in the bar's own alert; only when `canEdit(a, me)`.
  - pct-only fallback (`warning` set): `.alert.w` with `warning` and "Untuk luas dalam hektare, salin foto langsung dari kartu SD drone, atau pilih lahan / isi luasnya di bawah." Two actions (owner only): "Pilih lahan" (select of own fields with a boundary) and "Isi luas manual" (`manual_area_ha`); each -> `POST /api/analyses {image_id | orthomosaic_id, field_id?, manual_area_ha?, ndvi_source}` -> toast "Analisis baru diantrekan." -> `location.assign('/app/analisis/<new id>')` (R69).
  - Pro hotspots: each as `hotspotRect` (class-coloured outline) and a list "Titik rawan <n>: <class label>" with a "Tampilkan" button that fits the map to it.
  - Pro "Buat pembanding CycleGAN" (only for `image_id` and `ndvi_source === 'synthetic_pix2pix'`, owner) -> `POST /api/analyses {image_id, field_id, ndvi_source: 'synthetic_cyclegan'}` -> link to the new analysis.
- [ ] **Step 4:** `node --test`, pytest, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): Hasil Analisis with NDVI overlay, threshold bar, area readout and metadata fallback`.

### Task M5b.12: Riwayat Analisis

**Files:**
- Create: `frontend/app/analisis.html`, `frontend/public/js/pages/analisis.js`
- Modify: `backend/app/pages.py` (`"/app/analisis": "analisis.html"`), `backend/tests/test_frontend_pages.py`, `css/app.css`

**Interfaces:** Consumes `api`, `apiPage`, labels, format, `stateCard`.

- [ ] **Step 1: Failing test** `test_riwayat_markup`: route `/app/analisis` -> `analisis.html`; selects `field_id` ("Lahan", first option "Semua lahan") and `status` ("Status", first option "Semua status", then the five `STATUS_LABEL` values); `id="riwayat-list"`; button "Muat lebih banyak".
- [ ] **Step 2:** pytest: FAIL.
- [ ] **Step 3: Implement.** `GET /api/analyses?page=N&limit=20&field_id&status` (array, newest first); names from one `apiPage('/api/fields?limit=100')` (comment `// shortcut: first 100 fields name the rows; others show "Lahan #id"`). Amatir cards: `formatDateWib(finished_at || queued_at)`, lahan name or "Belum ditautkan", `STATUS_LABEL`, link "Lihat hasil"; Pro table (`class="cards"`): Tanggal, Lahan, Sumber (`SOURCE_LABEL`), Status, Rusak (`formatPct`), Luas (`formatHa(total_area_ha)` or "Hanya %"), Aksi ("Lihat", and "Coba lagi" for failed -> `POST /retry`, row refreshed). "Muat lebih banyak" shown while the last page returned 20 rows (R74). Filter change resets to page 1. Empty -> `stateCard({kind: 'empty', title: 'Belum ada analisis', body: 'Hasil analisis foto drone akan tampil di sini.', action: {label: 'Unggah Foto Drone', href: '/app/unggah'}})`.
- [ ] **Step 4:** pytest, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): Riwayat Analisis list with filters and retry`.

### Task M5b.13: Kelompok Tani

**Files:**
- Create: `frontend/app/kelompok.html`, `frontend/public/js/pages/kelompok.js`, `js/lib/groups-flow.js`; `frontend/tests/groups-flow.test.js`
- Modify: `backend/app/pages.py` (`"/app/kelompok": "kelompok.html"`), `backend/tests/test_frontend_pages.py`, `css/app.css`

**Interfaces:** Consumes `api`, labels (`GROUP_ROLE_LABEL`), format, `stateCard`, `showApiError`. Produces `groupActions`.

- [ ] **Step 1: Failing tests**
  - `groups-flow.test.js`: group `{my_role: 'leader', members: [{user_id: 1, group_role: 'leader'}, {user_id: 2, group_role: 'member'}]}`, me 1 -> `canAdd true`, `canRemove(member 2) true`, `canRemove(member 1) true` (leaving is a remove of self), `canLeave true`; me 2 with `my_role 'member'` -> `canAdd false`, `canRemove(member 1) false`, `canRemove(member 2) true`.
  - `test_kelompok_markup`: route `/app/kelompok` -> `kelompok.html`; form `create-group` with inputs `name` (required, `maxlength="100"`, "Nama kelompok"), `regency` ("Kabupaten"), `village` ("Desa"), button "Buat Kelompok"; `id="groups"`; text "Lahan Anda dibagikan ke kelompok lewat Lahan & Petak, tombol Ubah data."
- [ ] **Step 2:** `node --test`, pytest: FAIL.
- [ ] **Step 3: Implement.** `GET /api/groups/mine`; none -> `stateCard({kind: 'empty', title: 'Anda belum bergabung dengan kelompok tani', body: 'Buat kelompok baru, atau minta ketua kelompok menambahkan nama pengguna Anda: <username>.'})` above the create form. Per group (`<section>` with `<h2>` name, region, badge `GROUP_ROLE_LABEL[my_role]`): summary from `GET /api/dashboard/group/{id}` (field count, `formatHa(total_ha)`, rusak ha, "<fields_flagged> petak perlu dicek", foto terakhir), class rows (label from `/api/health-classes` by code, swatch, %, ha); fields list: Amatir cards (name, owner username, % sehat, foto terakhir), Pro table (Petak, Pemilik, Luas, Kelas dominan, % Sehat, Rusak %, Foto terakhir). Members list (full name, username, role badge, joined date). Leader: form "Tambah anggota" (`username`, role select Anggota/Ketua) -> `POST members` -> refresh; `user_not_found`/`already_member` inside that form. "Keluarkan" per member (`canRemove`, confirm dialog) and "Keluar dari kelompok" (self, confirm "Lahan yang Anda bagikan tidak lagi tampil di kelompok ini.") -> `DELETE` -> refresh; `last_leader` detail shown in the dialog. Create form -> `POST /api/groups` -> toast "Kelompok dibuat. Anda menjadi ketua." -> refresh.
- [ ] **Step 4:** `node --test`, pytest, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): Kelompok Tani with group summary and membership`.

### Task M5b.14: Remove the old frontend, "Segera hadir" and legacy filename routes

**Files:**
- Delete: `frontend/public/lama/` (whole folder), `frontend/app/segera.html`
- Modify: `backend/app/pages.py` (docstring: no `/lama/`; `APP_PAGES` comment), `backend/app/main.py:9` (docstring line), `frontend/eslint.config.js` (drop `public/lama/**` ignore), `js/shell.js` (drop the `data-segera-label` loop), `css/shell.css` (drop `.segera`), `backend/app/api/images.py` (delete `serve_image`, `IMAGE_FILE_RE`, `stored_file`, the docstring line; `image_to_out` url always `/api/images/{id}/file`), `backend/app/api/orthomosaic.py` (delete `serve_file`, `ORTHO_FILE_RE`, the `stored_file` import, the docstring line; add `GET /{mosaic_id}/preview`; `_preview_url(m)` -> `/api/orthomosaic/{m.id}/preview` when `m.preview_path`; `_analysis_to_out` uses `/api/analyses/{id}/overlay` for every row), `backend/tests/test_frontend_pages.py` (`test_legacy_frontend_moved` -> `test_legacy_frontend_removed`; delete `test_segera_routes`, `test_segera_links_lama`; `known` without `/lama/`), `backend/tests/test_smoke.py` (replace `test_file_endpoint_rejects_drive_relative_name` and `test_legacy_image_file_endpoint_serves_stored_files` with `test_legacy_file_routes_removed`), `backend/tests/test_orthomosaic.py` (`test_preview_owner_only`)

**Interfaces:** Produces `GET /api/orthomosaic/{id}/preview` (owner, or admin with an `admin_view` audit row, via `_mosaic_for`; `storage.resolve(m.preview_path)`; 404 when null).

- [ ] **Step 1: Controller gate:** run on the dev DB (Devan's OK to start PostgreSQL) `SELECT count(*) FROM images WHERE storage_path NOT LIKE '%/%'` and `SELECT count(*) FROM orthomosaics WHERE preview_path IS NOT NULL AND preview_path NOT LIKE '%/%'`; report both numbers to Devan (rows from before M3; images keep working through `/api/images/{id}/file` because bare names resolve at the upload root, bare ortho previews will 404, R77).
- [ ] **Step 2: Failing tests**
  - `test_legacy_frontend_removed`: `GET /lama/` and `/lama/app.js` -> 404.
  - `test_legacy_file_routes_removed`: `GET /api/images/file/0123456789abcdef0123456789abcdef.jpg` (file present in `tmp_path`) -> 404; same for `/api/orthomosaic/file/ortho_0123456789abcdef0123456789abcdef_preview.png` with auth -> 404; `image_to_out` of a row with a bare `storage_path` has `image_url == f"/api/images/{id}/file"` and that URL serves the file to its owner (200).
  - `test_preview_owner_only`: owner 200 `image/png`; other user 403; admin 200 and one `admin_view` row.
  - `test_no_segera_page`: `APP_ROOT / "segera.html"` does not exist and no `APP_PAGES` value is `segera.html`.
- [ ] **Step 3:** pytest: FAIL.
- [ ] **Step 4:** Implement the deletions and edits above. `rg -n "lama/|segera|images/file|orthomosaic/file|stored_file|IMAGE_FILE_RE|ORTHO_FILE_RE" backend/app backend/tests frontend/public frontend/app frontend/eslint.config.js` finds nothing (except this plan's tests asserting 404).
- [ ] **Step 5:** Whole backend suite `cd backend && venv/Scripts/python -m pytest -q`, `node --test`, eslint: PASS/clean.
- [ ] **Step 6:** Commit `chore: remove the old frontend, Segera hadir page and legacy filename file routes`.

### Task M5b.15: Links, budgets, responsive and accessibility verification

**Files:** fixes in M5b files as the checks require; `backend/tests/test_frontend_pages.py` only if a check is worth pinning.

- [ ] **Step 1:** Full gates: whole pytest suite, `node --test` (including `budget.test.js`; record the gzip size of every page and of `vendor/leaflet/leaflet.js` for the report), eslint.
- [ ] **Step 2: Controller gate (Devan's OK to start PostgreSQL, `venv/Scripts/python -m uvicorn app.main:app` and `venv/Scripts/python -m app.worker`).** Seed data: one farmer with one Lahan (3 Petak), a Mitra Industri, one group with both; photos from `citra_database/` (one full-metadata Phantom 3 JPEG; for the stripped case a copy of it re-saved by Pillow without EXIF in a scratch folder, never in `citra_database/`; one GeoTIFF from the M3 test fixtures).
- [ ] **Step 3: Sizes.** In the Browser pane, for `/app/dasbor`, `/app/lahan`, `/app/lahan/<id>`, `/app/unggah`, `/app/unggah/batch/<id>`, `/app/analisis`, `/app/analisis/<id>`, `/app/kelompok`, in both modes, at 360x800, 768x1024, 1280x800: `document.documentElement.scrollWidth <= innerWidth`; again at 360x800 after `sawahkuApplyPrefs({text_scale: 150, high_contrast: true, cursor: 'large', reduce_motion: true})`; map above the panel below 1024 px, beside it from 1024 px; tables become cards below 768 px; breadcrumbs only from 768 px. Screenshot each page at 360 and 1280 for Devan.
- [ ] **Step 4: Flows (Review Focus).** Amatir: Tambah Lahan by drawing, by typed coordinates and (on a phone or with DevTools sensors) by GPS walk; a self-crossing drawing shows the message (3). Upload 3 JPEGs; turn the network offline during the second (DevTools), see "Coba Lagi" and the offline banner, back online, retry, start, batch page reaches "selesai" (1). Open the stripped JPEG result: % only, warning, "Isi luas manual" queues a new analysis with ha (2). Profesional: check table flags, change model/tile/thresholds before start (PATCH), threshold bar with a non-descending value shows the message and sends nothing, valid values re-colour the overlay (4); import a GeoJSON with one bad feature; export CSV opens; split a petak; bulk re-analyse two plots; compare and drift on a field with two analyses; GeoTIFF upload lands on its analysis page. Group: leader adds the mitra by username, the mitra shares a field and sees the group summary, leaves. As another farmer open `/app/lahan/<first farmer's field>` and `/app/analisis/<id>`: "Akses ditolak" (5); as admin: read-only, no edit buttons.
- [ ] **Step 5: Keyboard and screen reader basics.** Tab order follows the visual order with a visible ring; every map region has a label and the same data is reachable in the list/table without the map; dialogs trap focus, close on Esc and return focus; progress bars and stage changes are announced (`role="status"` on the stage text); no information is carried by colour alone (class names next to every swatch, flags as text).
- [ ] **Step 6:** Commit fixes `fix(web): responsive and accessibility pass for M5b`; report to Devan with screenshots, page budgets and any spec deviations.

---

## Rulings made while writing this plan

- R60: Leaflet 1.9.4 is vendored under `frontend/public/vendor/leaflet/` (copied unchanged from the npm tarball, BSD-2 licence kept) after Devan approves the download; no Leaflet-Geoman or Leaflet.draw. The drawing tools are a small own module (`map-draw.js`) on top of plain Leaflet. Why: TRD 2 requires a self-hosted Leaflet and nothing is vendored yet (the old screens load it from unpkg); a second plugin would be another dependency for features that need about 200 lines. Cost: if Devan declines, every map feature (dashboard map, drawing, overlays) is blocked and the goal changes.
- R61: Base-map tiles come from `app_settings.map_tile_url` through the new `GET /api/map-tiles` (Esri World Imagery default, OpenStreetMap second), loaded at runtime by Leaflet without waiting for cookie consent. Why: TRD 6A "tile URL is a setting"; tiles are needed for the core function and both providers are already named on the privacy page. Cost: one route; the M6 CSP must allow the two tile hosts.
- R62: Detail URLs from the AFD sitemap (`/app/lahan/:id`, `/app/analisis/:id`, `/app/unggah/batch/:id`) are session-guarded `pages.py` rows with an int converter (`APP_DYNAMIC`); `/app/lahan/:id` is the Lahan page with the detail panel open, not a separate page. Why: deep links survive login (R36) and the plot detail panel is part of Lahan & Petak (FR-017). Cost: one more dict in `pages.py`.
- R63: One upload is either 1 to 50 JPEGs (one batch) or exactly one GeoTIFF; GeoTIFFs go through `POST /api/orthomosaic/upload` and then `POST /api/analyses`; a JPEG batch starts only when every file is uploaded, and a batch left in `uploading` can be started from its batch page. Profesional chooses the GeoTIFF kind (RGB or real NDVI), Amatir always sends RGB. Why: batches hold JPEGs only (M3 R2) and inference must not start before the upload is complete. Cost: several orthomosaics are uploaded one at a time.
- R64: New `PATCH /api/batches/{id}` changes the settings while the batch is `uploading`, reusing the create-time validation. Why: Profesional reviews the check table (which needs uploaded files) before choosing settings (AFD FLOW-06 step 2 and 4). Cost: one small route.
- R65: Uploads use `XMLHttpRequest` (fetch reports no upload progress), one file at a time, with the same error mapping as `api()` (`responseError`). No resume (ADR-002 stays Should). Cost: a dropped 1 GB GeoTIFF restarts from zero.
- R66: Status polling every 4 s on the batch and analysis pages, paused while the tab is hidden, stopped on a final status or any error. Why: TRD 4 (3 to 5 s), saves farmers' data. Cost: a result can appear up to 4 s after the tab returns.
- R67: Amatir/Profesional differences follow the Global Constraints table, implemented with `.only-pro`/`.only-amatir` CSS plus re-render on `sawahku:mode`; both modes load the same data. Why: PRD FR-003 (mode is not a permission), FR-017, FR-018, AC-3. Cost: Amatir pages download a little Pro-only markup.
- R68: The NDVI threshold bar is read-only with class names in Amatir and numeric with four editable lower bounds ("Terapkan batas", "Kembalikan bawaan") in Profesional; the drawn domain is -0.2 to 1 so Non Vegetasi stays visible. Why: AC-3 and TRD 6 (per-analysis thresholds, stored raster). Cost: values below -0.2 are drawn at the left edge.
- R69: The stripped-metadata fallback ("Pilih lahan", "Isi luas manual") queues a new analysis with `field_id` or `manual_area_ha` (inference runs again, ~3 minutes); there is no area-only recompute endpoint. Why: AC-5 and FR-013 with the M3/M4 API as built. Cost: one extra inference per fallback; an area-only PATCH would be faster (backend task if Devan wants it).
- R70: Dashboard map layers are "Warna kesehatan" (default), "NDVI sintetis" and "NDVI asli" (when available); no RGB photo layer, because no API returns a north-up RGB overlay and the satellite base map gives the visual context. "naik 3,1% dari pekan lalu" from the wireframe is left out (no API for a weekly delta). Cost: TRD 6A's RGB toggle is missing.
- R71: Drawing works by tapping to place vertices and "tap a vertex, then tap the new spot" to move it (dragging also works but is never required, WCAG 2.5.7); keyboard and screen-reader users enter boundaries as typed coordinates or by import. Cost: no keyboard vertex editing on the map itself.
- R72: Map screens: map above the panel below 1024 px (phones and tablets), beside it from 1024 px; tools sit in a toolbar under the map instead of a draggable bottom sheet. Why: DBD 4 asks for a bottom sheet on phones but a drag gesture is an accessibility risk for 45+ users; one layout below 1024 px is less to test. Cost: visual drift from DBD 4 on phones.
- R73: Charts are inline SVG built by `components/chart.js`, each with a "Lihat angka" data table; no chart library. Why: JS budget and no new dependency. Cost: simple line charts only.
- R74: Riwayat lists the user's own analyses newest first with Lahan and Status filters and "Muat lebih banyak"; no date filter, because FR-009 is Should and `GET /api/analyses` has no date parameter or total. Field names come from one `GET /api/fields`. Cost: a date filter needs a backend parameter later.
- R75: Compare, drift and "Bandingkan tren" (2 to 5 plots) are Profesional-only; the trend chart shows in both modes (Amatir: % sehat; Profesional: mean NDVI with a table, CycleGAN as a separate series). Why: TRD 6A puts Pix2Pix-vs-CycleGAN comparison in Profesional; Amatir keeps one plain trend. Cost: none.
- R76: The "hasil siap" WhatsApp message (FR-018 Should) is not built: no backend sender exists for it. Amatir step 3 says results stay in Riwayat Analisis. Cost: farmers check back themselves.
- R77: At the end of M5b the old frontend `/lama/`, `segera.html` and the legacy filename routes `/api/images/file/{name}` and `/api/orthomosaic/file/{name}` (with `IMAGE_FILE_RE`, `ORTHO_FILE_RE`, `stored_file`) are deleted (closes R3, R35, R37); `image_url` is always the owner-checked `/api/images/{id}/file`, and orthomosaic previews move to a new owner-checked `/api/orthomosaic/{id}/preview`. Pre-M3 rows with bare file names keep working for images and lose their ortho preview (dev data only; counts reported to Devan first). Other old-app compatibility (legacy `FieldOut` keys, `auto_linked` as a string, the `/api/synthetic-ndvi/analyze` and `/api/cyclegan-ndvi/analyze` aliases, `upload-plot`, analysis rows in the orthomosaic list, `old_classification`, the notifications stub) stays and goes on the M6 clean-up list. Why: the brief scopes M5b's deletions to the old frontend and the filename routes. Cost: dead compatibility code until M6.
- R78: An admin who opens a farmer's field or analysis link sees it read-only (the backend audits the read); every edit control is hidden by `canEdit`. The admin's own Lahan list shows only the admin's own fields (M4 R20); the Admin menu comes with M5c. Cost: none.
- R79: Planting dates use `<input type="date">` and are sent as `"D Mon YYYY"` with the backend's English month abbreviations (`fields.MONTHS`: May, Aug, Oct, Dec), while every date shown to users uses Indonesian months. Why: `parse_date_id` accepts only that format. Cost: a backend switch to ISO dates later would simplify `toApiDate`.
- R80: Breadcrumbs (AFD 5) come from one shell helper `setBreadcrumb(items)` and show from 768 px. Cost: none.
- R81: Class names, colours and ranges are read from the API (`/api/health-classes`, `class_breakdown`, `scheme`) and never hard-coded in JS, so a V3 (4-class) result shows its own classes. Cost: one extra request on Dasbor, Unggah and Kelompok.
- R82: Map pages keep their own modules within 200 KB gzipped and load Leaflet (~42 KB gzipped) on top, as TRD 9 excludes Leaflet from the budget; `budget.test.js` enforces the 200 KB per page entry. Cost: none.
- R83: Exports (CSV/GeoJSON) download through `downloadFile` (fetch + blob) so an expired session redirects to login with `next` instead of showing JSON; same pattern as the M5a.12 profile export. Cost: none.
- R84: Unggah accepts `?lahan=<id>` to preselect the field; "Cocokkan otomatis lewat GPS foto" sends `field_id: null` so the backend links each photo by GPS (M3 R1: never creates a field). Cost: none.

## Open questions for Devan

- Q1 (changes the goal, R60): may Leaflet 1.9.4 be downloaded from the npm registry and committed under `frontend/public/vendor/leaflet/` (about 150 KB of files, BSD-2 licence)? Without it the dashboard map, drawing tools and NDVI overlays cannot be built and M5b ships list-only screens.

Items that need Devan's OK when reached (not goal-changing): starting PostgreSQL, uvicorn and the worker for the browser pass (M5b.14 Step 1, M5b.15 Step 2).
