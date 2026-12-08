# Sawahku M3: Imaging and Analysis Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the inline NDVI code with the TRD 5 pipeline: uploads that store original bytes and parse metadata, a shared `app/processing` package (tiled V4/V3/CycleGAN inference, nodata mask, classification, area from 5 sources, overlay PNG, optional NDVI GeoTIFF), a PostgreSQL-queue worker, and the `/api/batches`, `/api/images`, `/api/analyses` and `/api/orthomosaic` endpoints from BSD 5.

**Architecture:** Uploads only store and describe files. `POST /api/analyses` (or `POST /api/batches/{id}/start`) inserts `ndvi_analyses` rows with status `queued`. A separate process `python -m app.worker` claims rows with `FOR UPDATE SKIP LOCKED`, runs `app.processing.pipeline.run_analysis`, and writes results back. The API never runs a model. Tests swap the generator for a fake through `app.processing.inference.set_generator_override`, so the suite stays fast; one marked test still runs the real V4 checkpoint on a small crop.

**Tech Stack:** FastAPI, SQLAlchemy 2.0 + GeoAlchemy2, PostgreSQL 16 + PostGIS 3.5, PyTorch CPU 2.13, rasterio 1.5, shapely 2.2, pyproj 3.8, Pillow 12.2, NumPy 2.5, SciPy 1.18, pytest. No new dependencies.

**Spec:** `D:\Claude Master\DocPrepWeb\TRD.txt` sections 4, 5, 6, 6C, 9; `BSD.txt` sections 2.3-2.6, 5, 6. Master plan: `docs/superpowers/plans/2026-12-08-sawahku-v1-rebuild.md` (its Global Constraints apply to every task here). M2 interfaces (`ApiError`, `audit`, `limiter`, `get_current_user`, `require_admin`, `get_setting`) are used as they are.

## Global Constraints

- Error bodies `{"detail": "<pesan Indonesia>", "code": "<snake_case>"}` via `ApiError`. Every user-visible message is Indonesian.
- Drone JPEG and GeoTIFF bytes are stored unchanged (byte-identical to the request; `sha256` of the stored file equals the upload). Files are streamed to disk in 1 MiB chunks; a GeoTIFF is never read whole into memory by the upload endpoint.
- Limits: JPEG 30 MB (`app_settings.max_upload_mb`, fallback `Settings.max_upload_mb`), GeoTIFF 1 GB (`Settings.max_geotiff_mb`), 50 files per batch (`app_settings.max_batch_files`). Too large -> 413 `file_too_large`; wrong magic bytes -> 415 `unsupported_file` (JPEG `FF D8 FF`; TIFF `49 49 2A 00` / `4D 4D 00 2A` / BigTIFF `49 49 2B 00` / `4D 4D 00 2B`).
- Uploads: 30 per hour per user (single image upload, orthomosaic upload and batch creation each count once; batch file uploads do not count). Key = user id. Over -> 429 `rate_limited`.
- Duplicate (same uploader, same sha256) returns the existing image with 200 (soft-deleted: restored), never a 500.
- Upload never runs inference. Analyses start only via `POST /api/analyses`, `POST /api/batches/{id}/start`, thresholds recompute (no inference) or retry. Endpoints that queue return 202 `{"id", "status"}`.
- Auto-link: an image whose `gps_point` falls inside one of the uploader's live fields (`ST_Contains(boundary, gps_point)`, smallest area first, Petak before Lahan) gets `field_id` and `auto_linked = true`. No field is created automatically.
- Tiled inference: tile 256x256 (or the model's `supported_tile_sizes` value chosen), overlap `app_settings.default_tile_overlap_px` (32), feathered blending, never resize the image; images smaller than a tile are reflect-padded and cropped back. Output float32 NDVI clipped to [-1, 1].
- Nodata (never counted in any class, %, or ha): GeoTIFF nodata value, alpha = 0, NaN; for any input, pure-black (all bands <= 3) regions connected to the image border.
- Classification on the analysis scheme (the model's `scheme_id`; `real_multispectral` uses the active scheme). Ranges `[min, max)`, top class includes 1.0. `class_breakdown` is a list in `sort_order`: `[{"class": code, "label": label_id, "color": color_hex, "pixels": int, "pct": float(2 dp), "ha": float(4 dp) | null}]`; pct = class px / valid px x 100.
- Damaged: `damaged_pct` = is_damaged px / vegetated px x 100 where vegetated = valid px minus the `non_vegetasi` class (when the scheme has one); `damaged_ha` = damaged px / valid px x `total_area_ha`. Class ha = class px / valid px x `total_area_ha`.
- Area source, first that applies: `manual` (request `manual_area_ha` > 0); `geotiff_crs` (orthomosaic with CRS; pixel area measured in EPSG:32749); `exif_estimated` (JPEG with GPS, `altitude_rel_m` > 0, focal length, a camera profile, image width, and gimbal pitch within -90 +/- 5; GSD = sensor_width_mm x altitude_rel_m / (focal_length_mm x width_px); ha = valid px x GSD^2 / 10000); `field_polygon` (analysis field has a boundary: ha = `area_ha_polygon`); else `none` -> status `completed_pct_only`, every ha null, warning `"Luas tidak dapat dihitung: metadata foto tidak lengkap. Ditampilkan persentase saja."`.
- Overlay: RGBA PNG coloured by class colour, nodata transparent, long side <= 2048 px (nearest-neighbour downsample of the class map). `overlay_bounds` (EPSG:4326 polygon) set only when the input is georeferenced (GeoTIFF CRS or JPEG footprint).
- Raster outputs per analysis under `upload_dir("analyses") / "<id>"`: `ndvi.npy` (float32, NaN = nodata) always, plus `ndvi.tif` (float32, nodata NaN, input CRS or EPSG:4326 from the footprint) when settings `save_geotiff` is true and georeference exists. Paths stored relative to `upload_dir()`.
- Worker: claim query exactly as BSD 2.5; job heartbeat = `ndvi_analyses.updated_at` touched at least every 30 s while running; worker heartbeat = app_settings `worker_heartbeat` `{"worker_id", "at"}` every 30 s; on start and every 60 s, rows `running` with `updated_at` older than 15 min become `failed` with `error_message = "Proses terhenti sebelum selesai. Silakan coba lagi."`.
- Ownership: every image / batch / analysis / orthomosaic endpoint checks owner. Admin may read (GET) other users' rows, never write; each such admin read calls `audit(db, "admin_view", entity=..., entity_id=...)`. Not found or soft-deleted -> 404 `not_found`; other owner -> 403 `forbidden`.
- Logs: no exact GPS coordinates, emails or phones at INFO; use `logging`, not `print`.
- Tests run as role `sawahku_app`. Tests never load a real checkpoint except those marked `@pytest.mark.slow`. Install nothing. Do not start or stop PostgreSQL.

## Review Focus

1. A JPEG forwarded through WhatsApp (EXIF/GPS stripped) still uploads (201, `metadata_status = "stripped"`, Indonesian `missing` list) and its analysis ends `completed_pct_only` with % per class and every ha null. Test: `test_stripped_jpeg_gives_pct_only` (M3.4).
2. Same file uploaded twice by the same user returns the first image with 200; by another user it is a new image. Test: `test_duplicate_upload_returns_existing` (M3.5).
3. GeoTIFF nodata borders and black JPEG borders never count in any class, %, or ha. Test: `test_nodata_excluded_from_breakdown` (M3.3) and `test_geotiff_nodata_not_counted` (M3.8).
4. A worker that dies mid-job leaves `running`; after 15 min without heartbeat the row becomes `failed` and `POST /retry` queues it again. Test: `test_stale_running_jobs_marked_failed` (M3.4).
5. Two workers polling at once never run the same analysis. Test: `test_claim_skips_locked_rows` (M3.4).

---

## Interfaces fixed by this plan

```python
# app/services/storage.py
class StoredFile(NamedTuple):
    rel_path: str      # relative to upload_dir(), forward slashes, e.g. "images/3f2a...e1.jpg"
    sha256: str
    size_bytes: int
async def save_upload(file: UploadFile, sub: str, ext: str, max_bytes: int,
                      kinds: set[Literal["jpeg", "tiff"]]) -> StoredFile
    # streams 1 MiB chunks to upload_dir(sub)/<uuid4hex><ext>; checks magic on the first chunk;
    # deletes the partial file and raises ApiError 413 file_too_large / 415 unsupported_file
def resolve(rel_path: str) -> Path     # upload_dir()/rel_path; ApiError 404 if outside upload_dir or missing
def remove_quietly(rel_path: str | None) -> None

# app/processing/metadata.py
@dataclass
class PhotoMeta:
    width_px: int | None; height_px: int | None; captured_at: datetime | None  # tz-aware UTC
    camera_model: str | None; lat: float | None; lng: float | None
    altitude_abs_m: float | None; altitude_rel_m: float | None; focal_length_mm: float | None
    gimbal_pitch_deg: float | None; gimbal_yaw_deg: float | None; gimbal_roll_deg: float | None
    exif: dict; xmp: dict
    metadata_status: Literal["complete", "partial", "stripped"]
    missing: list[str]   # Indonesian labels, e.g. ["Lokasi GPS", "Ketinggian terbang", "Sudut gimbal"]
def read_photo_meta(path: Path) -> PhotoMeta
def camera_profile_for(db: Session, camera_model: str | None) -> CameraProfile | None
    # exact model match, else CAMERA_ALIASES {"FC300S": "DJI Phantom 3 Standard", "M3M": "DJI Mavic 3M RGB"}
def footprint_polygon(meta: PhotoMeta, profile: CameraProfile | None) -> shapely Polygon | None  # EPSG:4326
def gsd_m(meta: PhotoMeta, profile: CameraProfile | None) -> float | None   # None unless nadir rule holds

# app/processing/inference.py
class NdviGenerator(Protocol):
    def predict_tile(self, batch: np.ndarray) -> np.ndarray   # (N,3,T,T) float32 in [-1,1] -> (N,T,T)
def load_generator(model: ModelVersion) -> NdviGenerator     # cached per (name, checkpoint_sha256 or path)
def set_generator_override(gen: NdviGenerator | None) -> None  # tests only
def predict_tiled(rgb: np.ndarray, gen: NdviGenerator, tile: int = 256, overlap: int = 32,
                  on_progress: Callable[[float], None] | None = None) -> np.ndarray
    # rgb (H,W,3) uint8 -> (H,W) float32 NDVI in [-1,1]

# app/processing/raster.py
def border_black_mask(rgb: np.ndarray) -> np.ndarray          # True = nodata
def read_geotiff(path: Path) -> GeoRaster   # dataclass: bands (C,H,W), valid (H,W) bool, transform, crs
def ndvi_from_bands(nir: np.ndarray, red: np.ndarray) -> np.ndarray   # NaN where nir+red == 0
def find_band_files(image_original_filename: str) -> tuple[Path, Path] | None   # port of _find_band_file

# app/processing/classify.py
@dataclass
class ClassDef: code: str; label: str; color: str; lo: float; hi: float; is_damaged: bool; sort_order: int
def scheme_classes(db: Session, scheme_id: int, lower_bounds: dict[str, float] | None = None) -> list[ClassDef]
def breakdown(ndvi: np.ndarray, valid: np.ndarray, classes: list[ClassDef],
              total_area_ha: float | None) -> Breakdown
    # Breakdown: rows (list[dict] in class_breakdown shape), damaged_pct, damaged_ha, stats (mean,min,max,std),
    # valid_pixels, nodata_pixels, class_index (H,W) int8 (-1 = nodata)
def validate_lower_bounds(classes: list[ClassDef], lower_bounds: dict[str, float]) -> None  # ApiError 422

# app/processing/area.py
def choose_area(analysis, image, ortho_raster, field, profile, valid_pixels: int) -> tuple[float | None, str]

# app/processing/overlay.py
def write_overlay(class_index: np.ndarray, classes: list[ClassDef], out: Path) -> None
def north_up(array: np.ndarray, footprint, yaw_deg: float | None) -> tuple[np.ndarray, Affine]  # JPEG georef
def hotspots(class_index: np.ndarray, classes: list[ClassDef], transform, crs) -> list[dict]

# app/processing/pipeline.py
class PipelineError(Exception): code: str   # message via MESSAGES[code]
def run_analysis(db: Session, analysis_id: int, *, heartbeat: Callable[[], None]) -> None
    # loads inputs, computes, writes files + result columns; sets fields.latest_analysis_id
def recompute(db: Session, analysis: NdviAnalysis, lower_bounds: dict[str, float] | None) -> None

# app/worker.py
def claim(db: Session, worker_id: str) -> int | None
def recover_stale(db: Session, older_than: timedelta = timedelta(minutes=15)) -> int
def finish_batch_if_done(db: Session, batch_id: int) -> None
def main(argv: list[str] | None = None) -> None   # python -m app.worker [--once]

# app/services/analyses.py (shared by /api/analyses, batches start, aliases, clip, load-samples)
def queue_analysis(db: Session, user: User, *, image: Image | None = None, ortho: OrthoMosaic | None = None,
                   ndvi_source: str = "synthetic_pix2pix", model_version_id: int | None = None,
                   field_id: int | None = None, manual_area_ha: float | None = None,
                   tile_size_px: int | None = None, user_thresholds: dict | None = None,
                   save_geotiff: bool = False, batch_id: int | None = None) -> NdviAnalysis
```

---

### Task M3.1: Storage and photo metadata

**Files:** Create `app/services/storage.py`, `app/processing/__init__.py`, `app/processing/metadata.py`; tests `tests/test_storage.py`, `tests/test_metadata.py`. Port `extract_exif`, `_convert_gps`, `_extract_xmp`, `calc_footprint`, `_captured_at`, `_metadata_status` from `app/api/images.py` (leave the originals; M3.5 deletes them).

- [ ] Tests (storage): `test_save_upload_byte_identical` (stored bytes and sha256 equal the input); `test_save_upload_too_large_removes_partial` (413 `file_too_large`, no file left in the folder); `test_save_upload_wrong_magic` (PNG bytes to a JPEG slot -> 415 `unsupported_file`); `test_resolve_rejects_escape` (`"../x"`, `"C:/x"`, `"D:foo"` -> 404).
- [ ] Tests (metadata): `test_reads_dji_sample` on the first `citra_database/D/*_D.JPG` (skip when the folder is absent): lat/lng not None, `camera_model` set, `metadata_status` in {complete, partial}; `test_stripped_jpeg_meta` (Pillow-made 64x48 JPEG, no EXIF): `metadata_status == "stripped"`, `"Lokasi GPS"` in `missing`; `test_camera_alias` (`"FC300S"` -> profile "DJI Phantom 3 Standard" after `seed`); `test_gsd_needs_nadir` (pitch -60 -> None; pitch -89 with Phantom profile, altitude 50 m, width 4000 -> `6.17*50/(3.61*4000)` within 1e-9); `test_captured_at_is_utc` (EXIF `2026:05:31 08:56:49` with no offset is read as WIB -> `01:56:49+00:00`).
- [ ] `metadata_status`: `complete` = GPS + relative altitude + gimbal pitch + capture time; `stripped` = none of GPS, capture time, camera model; else `partial`. `missing` labels: `Lokasi GPS`, `Ketinggian terbang`, `Sudut gimbal`, `Waktu pengambilan`, `Model kamera`.
- [ ] Commit `feat(imaging): streamed storage and photo metadata parser`.

### Task M3.2: Tiled inference

**Files:** Create `app/processing/inference.py` (move `_UNetGenerator`, `_UNetGeneratorInstanceNorm` and the architecture detection from `backend/ndvi_inference.py` unchanged; move the CycleGAN generator from `backend/cyclegan_inference.py` unchanged); modify `app/config.py` (`torch_threads: int = 4`), `pytest.ini` (register marker `slow`, selected by default); tests `tests/test_inference.py`. Do not delete the old files yet (M3.9).

- [ ] Tests: `test_tiled_never_resizes` (fake generator returning each tile's mean red channel scaled to [-1,1]; a 600x700 image with a red left half and a black right half gives shape (600, 700) and left mean > right mean); `test_feather_blend_constant` (fake returns 0.25 everywhere -> output all 0.25 within 1e-6, including edges and corners); `test_small_image_padded` (100x80 input -> (100, 80) output; the fake never sees a tile other than 256x256); `test_tiles_batched_and_progress` (progress values rise monotonically and end at 1.0); `test_output_clipped` (fake returns 2.0 -> output max 1.0); `@pytest.mark.slow test_v4_checkpoint_on_crop` (real `pix2pix_v4` on a 512x512 crop of a sample: finite, within [-1,1]; skip if the checkpoint is missing).
- [ ] `load_generator(model)`: path = `BACKEND_DIR / model.checkpoint_path` (absolute paths allowed); family `pix2pix` -> Pix2Pix wrapper (keeps the existing per-tile `gaussian_filter(sigma=2.0)`), `cyclegan` -> CycleGAN wrapper with the normalisation `cyclegan_inference.py` uses. Missing file -> `PipelineError("model_missing")` (define `PipelineError` in `inference.py` if `pipeline.py` does not exist yet, and re-export it from `pipeline.py` in M3.4). Tiles run in batches of 8 under `torch.no_grad()`; `torch.set_num_threads(Settings.torch_threads)`.
- [ ] Feathering: weight per tile = outer product of a 1-D ramp that rises linearly over `overlap` px from each tile edge that is not an image edge (value 1 elsewhere); output = sum(w x pred) / sum(w).
- [ ] Commit `feat(processing): tiled generator inference with feathered blending`.

### Task M3.3: Nodata, classify, area, overlay, hotspots

**Files:** Create `app/processing/raster.py`, `classify.py`, `area.py`, `overlay.py`; tests `tests/test_classify.py`, `tests/test_overlay.py`. Port `_find_damage_hotspots`, `_reproject_to_north_up`, `_true_bounds_from_transform` from `app/api/orthomosaic.py`, and `_georeference_ndvi_array`, `_find_band_file`, `_ndvi_array_from_bands` from `app/api/images.py` (leave the originals; later tasks delete them).

- [ ] Tests: `test_boundaries_half_open` (NDVI -0.01, 0.0, 0.2, 0.4, 0.6, 1.0 on `model_v4_5` -> non_vegetasi, rusak, kurang_sehat, sehat, sangat_sehat, sangat_sehat); `test_nodata_excluded_from_breakdown` (100x100 image with a 20 px black border: `valid_pixels == 3600`, `nodata_pixels == 6400`, pct sums to 100.00 +/- 0.01; a black interior pixel not touching the border stays valid); `test_damaged_against_vegetated` (40% non_vegetasi, 30% rusak, 30% sehat -> damaged_pct 50.00); `test_thesis4_no_non_veg` (scheme without non_vegetasi: vegetated = valid); `test_ha_split` (total 2.0 ha, 25% sehat -> sehat ha 0.5000); `test_lower_bounds_must_descend` (sehat >= sangat_sehat -> 422 `invalid_thresholds`; a value outside [-1, 1] -> 422; an unknown class code -> 422); `test_overlay_long_side_capped` (5000x3000 class map -> PNG 2048x1229, nodata alpha 0, a sehat pixel is `#91cf60`); `test_hotspots_need_georef` (no transform -> []); `test_area_order` (one case per area source, plus manual beating geotiff).
- [ ] `scheme_classes(..., lower_bounds)`: lower bounds override `lo` for the named classes; each class `hi` = the next higher class's `lo`; the top class `hi` = 1.0 inclusive; the bottom class `lo` = -1.0.
- [ ] `area.choose_area` implements the Global Constraints order; `geotiff_crs` transforms the raster's pixel corners to EPSG:32749 with pyproj and uses valid px x |pixel area|.
- [ ] Commit `feat(processing): nodata mask, class breakdown, area sources, overlay`.

### Task M3.4: Pipeline and worker

**Files:** Create `app/processing/pipeline.py`, `app/worker.py`, `app/services/analyses.py` (`queue_analysis` as in Interfaces, validation rules from M3.7 step 1); modify `app/main.py` (`/api/health` adds `"worker": "ok" | "stale" | "none"`; stale when `worker_heartbeat.at` is older than 90 s), `app/api/fields.py` (`old_classification` accepts the list format by mapping rows on `class`), `tests/conftest.py` (fixture `fake_generator`: sets and clears the override; returns a fixed NDVI pattern covering all 5 classes); tests `tests/test_pipeline.py`, `tests/test_worker.py`.

- [ ] Tests: `test_stripped_jpeg_gives_pct_only` (stripped JPEG image row + queued analysis -> `run_analysis` -> status `completed_pct_only`, `area_source == "none"`, every row `ha is None`, pct sums to 100, overlay file exists, `overlay_bounds is None`); `test_exif_area_used` (image with GPS, altitude_rel 50, pitch -90, Phantom profile -> `exif_estimated`, `completed`, `overlay_bounds` set); `test_field_polygon_area` (no EXIF, field with boundary -> `field_polygon`, total = `area_ha_polygon`); `test_manual_area_wins` (manual 1.5 -> `manual`, 1.5000); `test_real_multispectral_from_bands` (sample with `_MS_NIR`/`_MS_R` -> no generator call; skip if samples absent); `test_latest_analysis_set`; `test_save_geotiff_only_with_georef`; `test_stale_running_jobs_marked_failed` (row `running`, `updated_at` = now - 16 min -> `recover_stale` returns 1, status `failed`, message as Global Constraints; a row 5 min old is untouched); `test_claim_skips_locked_rows` (two app-role connections: the first claims and keeps its transaction open; the second `claim` returns a different id or None); `test_claim_increments_attempts`; `test_worker_once_processes_queue` (`main(["--once"])` with the fake generator turns a queued row `completed_pct_only`); `test_batch_rollup` (2 completed + 1 failed -> batch `partly_failed`, `finished_at` set; all failed -> `failed`; all ok -> `completed`); `test_pipeline_error_is_failed_with_message` (missing checkpoint -> `failed`, Indonesian `error_message`, no traceback text in it).
- [ ] `run_analysis` steps: load source (image JPEG via Pillow as stored, no `exif_transpose`; orthomosaic via `read_geotiff`), valid mask, NDVI (bands / ortho `ndvi_real` band 1 / generator with the analysis `tile_size_px`), clip orthomosaic analyses to the field boundary when the field has one (pixels outside become nodata), breakdown, area, overlay, optional GeoTIFF, hotspots, result columns, `duration_ms`, `finished_at`; effective thresholds from `analysis.user_thresholds`. Commit per analysis. Any non-`PipelineError` exception -> `failed` with `"Analisis gagal karena kesalahan sistem. Silakan coba lagi."` and the traceback logged.
- [ ] `PipelineError` codes and messages: `model_missing` ("Model belum tersedia di server."), `source_missing` ("File foto tidak ditemukan."), `bands_missing` ("Band NIR dan Red tidak ditemukan untuk foto ini."), `bad_image` ("File foto rusak atau tidak dapat dibaca."), `empty_valid` ("Tidak ada piksel yang dapat dianalisis.").
- [ ] Worker loop: `recover_stale` at start and every 60 s; poll every 2 s when idle; worker id `f"{hostname}:{pid}"`; heartbeat called from `on_progress` and the loop, throttled to 30 s. SIGINT/SIGTERM stop after the current job. Batch: the first claim of a batch's analysis sets the batch `processing` + `started_at`; after each job, `finish_batch_if_done`.
- [ ] Commit `feat(worker): database job queue and analysis pipeline`.

### Task M3.5: Images API

**Files:** Rewrite `app/api/images.py` (delete every inline NDVI, band, geocode and auto-create-field helper); modify `app/schemas/image.py`, `app/services/ratelimit.py` (`user_key(request)` = `f"user:{request.state.user_id}"`, falling back to the client IP; `get_current_user` sets `request.state.user_id`); update `tests/test_smoke.py` upload tests to the new behaviour; tests `tests/test_images.py`.

- [ ] Endpoints: `POST /api/images/upload` (multipart `file`, optional `field_id`) -> 201 `ImageOut` + `{"metadata_status", "missing", "auto_linked", "field_id"}`; duplicate -> 200 existing. `GET /api/images?page=&limit=&field_id=` (limit <= 100, newest first, own live images); `GET /api/images/{id}`; `GET /api/images/{id}/file` (original bytes, owner or audited admin); `PATCH /api/images/{id}` `{"field_id"}` (own live field or null; sets `auto_linked = false`); `DELETE /api/images/{id}` (soft). Keep `GET /api/images/file/{filename}` working until M5 (ruling R3).
- [ ] Upload sets `camera_profile_id` and `footprint` from metadata + profile. `field_id` given -> must be the user's live field (403/404), no auto-link. Rate limit per Global Constraints with `user_key`.
- [ ] Tests: `test_upload_stores_original_bytes`; `test_duplicate_upload_returns_existing` (second upload 200, same id; other user -> 201 new id); `test_upload_auto_links_by_gps` (field polygon around the sample's GPS -> `auto_linked` true; outside -> `field_id` null and no new field row); `test_upload_stripped_reports_missing` (201, Indonesian `missing`); `test_upload_rejects_png` (415); `test_upload_too_large` (limit monkeypatched to 1 MB -> 413); `test_patch_field_other_user_forbidden`; `test_image_file_owner_only` (other user 403; admin 200 + `audit_logs` row `admin_view`); `test_upload_rate_limit` (with `rate_limit_on`: the 31st upload in an hour -> 429); `test_upload_never_queues_analysis`.
- [ ] Commit `feat(api): images upload without inline inference`.

### Task M3.6: Upload batches API

**Files:** Create `app/api/batches.py`, `app/schemas/batch.py`; tests `tests/test_batches.py`.

- [ ] `POST /api/batches` `{"field_id"?, "settings"?}` -> 201 `{id, code, status: "uploading", settings}`. `code` = `"Batch #YYYY-MM-DD-NN"` (WIB date, NN = the user's batch count that day, 2 digits). `settings` validated: `model_version_id` (selectable, else 422 `invalid_model`), `user_thresholds` (`validate_lower_bounds` on that model's scheme), `tile_size_px` (in the model's `supported_tile_sizes`, else 422 `invalid_tile_size`), `skip_without_gps` bool, `save_geotiff` bool, `mosaic` must be false (422 `mosaic_unavailable`); missing keys are filled with defaults (default model, null, 256, false, false, false) and stored.
- [ ] `POST /api/batches/{id}/files` (multipart `file`, one JPEG) only while `uploading` (409 `batch_started`); beyond `max_batch_files` -> 422 `batch_full`; stores like the images upload (dedupe returns the existing image and sets its `batch_id` when it has none); updates `file_count`, `total_bytes`. Returns the per-file row.
- [ ] `GET /api/batches/{id}` -> batch + `files` (file, format, size, camera, captured_at, lat, lng, altitude_rel_m, gimbal_pitch_deg, gsd_cm, metadata_status, missing, `flags` from {`no_gps`, `not_nadir` (pitch flatter than -85)}, analysis status and id) + `stage` in {`unggah`, `validasi`, `inferensi`, `klasifikasi`, `luas`, `selesai`} derived from the statuses + `summary` {files, total_mb, coverage_ha (sum of footprint areas via `ST_Area(geography)/10000`), estimated_seconds (queued and running files x 40)}.
- [ ] `POST /api/batches/{id}/start` (only `uploading`, at least one file, else 422 `batch_empty`) -> one queued analysis per image via `queue_analysis` (skipping `no_gps` files when `skip_without_gps`), with the batch settings and `field_id` = image field or batch field; batch -> `queued`; 202 `{id, status, queued}`. Second call -> 409 `batch_started`.
- [ ] `DELETE /api/batches/{id}/files/{image_id}` only while `uploading` -> detach and soft-delete the image, update counters, 204.
- [ ] Tests for each rule, including `test_start_twice_conflict`, `test_skip_without_gps`, `test_batch_full`, `test_settings_defaults_filled`, `test_invalid_tile_size`, `test_other_user_batch_forbidden`, `test_batch_counts_once_for_rate_limit`, `test_batch_code_per_day`.
- [ ] Commit `feat(api): upload batches with deferred analysis start`.

### Task M3.7: Analyses API and legacy aliases

**Files:** Create `app/api/analyses.py`, `app/schemas/analysis.py`; rewrite the `/analyze` routes of `app/api/synthetic_ndvi.py` and `app/api/cyclegan_ndvi.py` as aliases (keep the drift and snapshots routes of `synthetic_ndvi.py` working on `.npy` rasters; they move in M4); tests `tests/test_analyses.py`.

- [ ] `POST /api/analyses` `{image_id | orthomosaic_id, ndvi_source, model_version_id?, field_id?, manual_area_ha?, tile_size_px?, user_thresholds?, save_geotiff?}` -> 202 via `queue_analysis`. Rules (implemented in `queue_analysis`): exactly one source (422 `one_source`); source owned and live; `synthetic_pix2pix` default model = the pix2pix default, must be family pix2pix and selectable (422 `invalid_model`); `synthetic_cyclegan` default = the cyclegan model (selectable not required); `real_multispectral`: no model; image needs band files or ortho `kind == "ndvi_real"` (else 422 `bands_missing`); scheme = model scheme or active scheme; `field_id` defaults to the source's field and must be the user's live field; `manual_area_ha` in (0, 10000].
- [ ] `GET /api/analyses/{id}` -> status, timings, stats, `class_breakdown`, `damaged_pct`, `damaged_ha`, `total_area_ha`, `area_source`, `warning` (pct-only text or null), `synthetic` (true unless real), `disclaimer` ("NDVI sintetis hasil model, bukan pengukuran sensor multispektral." for synthetic, else null), `model` {name, notes}, `scheme` {code, name, source_citation, differs_from_active}, `thresholds` (effective lower bounds), `overlay` {url, bounds [[s, w], [n, e]] | null}, `hotspots`, `error_message`, `can_retry`. `GET /api/analyses?field_id=&image_id=&status=&page=&limit=` own list.
- [ ] `GET /api/analyses/{id}/overlay` -> PNG (`Cache-Control: private, max-age=60`); 409 `not_ready` before completion.
- [ ] `PATCH /api/analyses/{id}/thresholds` `{"lower_bounds": {code: value} | null}` on completed rows only (409 `not_ready`) -> `pipeline.recompute` from `ndvi.npy` (no generator call), stores `user_thresholds`, rewrites overlay and breakdown; null resets to scheme defaults. Returns the GET body.
- [ ] `POST /api/analyses/{id}/retry` only `failed` (409 `not_failed`) -> `queued`, clears `error_message`, `worker_id`, `started_at`; 202.
- [ ] Aliases: `POST /api/synthetic-ndvi/analyze` and `/api/cyclegan-ndvi/analyze` accept the old form fields (`image_id`, `field_id`) and return 202 `{id, status}` from `queue_analysis`.
- [ ] Tests for every rule, including `test_thresholds_recompute_without_inference` (generator override that raises), `test_retry_only_failed`, `test_admin_reads_audited_cannot_write` (admin GET 200 + audit row; PATCH / retry 403), `test_v3_uses_its_scheme` (`thesis_4`, `differs_from_active` true), `test_cyclegan_allowed_for_comparison`, `test_overlay_not_ready`.
- [ ] Commit `feat(api): analyses endpoints, threshold recompute and retry`.

### Task M3.8: Orthomosaic upload and analyses

**Files:** Rewrite `app/api/orthomosaic.py` (upload stores and describes only; processing now in `app.processing`); tests `tests/test_orthomosaic.py` (synthetic GeoTIFFs written with rasterio in `tmp_path`, EPSG:32749, 200x200).

- [ ] `POST /api/orthomosaic/upload` (multipart `file`, `kind` rgb | ndvi_real, optional `field_id`) streams with `save_upload(kinds={"tiff"}, max_bytes = max_geotiff_mb)`; reads CRS (none -> 422 `no_crs`, file removed), `crs_epsg`, `pixel_size_m`, size, `bounds` (EPSG:4326), `nodata_value`, a preview PNG <= 2048 px (windowed/decimated read, not the full raster); dedupe by owner + sha256 returns the existing row with 200. No analysis is queued.
- [ ] `POST /api/orthomosaic/upload-plot` keeps its request contract (create a field from the drawn coords for that mosaic) but queues an analysis instead of computing inline -> 201 field + `analysis_id`. `POST /api/orthomosaic/{mosaic_id}/clip/{field_id}` queues an analysis with that field -> 202. `GET /api/orthomosaic` (own, live), `GET /api/orthomosaic/{id}/file` (owner or audited admin), `DELETE /api/orthomosaic/{id}` (soft). Keep `GET /api/orthomosaic/file/{filename}` until M5.
- [ ] Tests: `test_geotiff_stored_unchanged`; `test_geotiff_without_crs_rejected`; `test_geotiff_nodata_not_counted` (border with nodata=0 -> pipeline `valid_pixels` excludes it); `test_geotiff_area_in_utm` (10 cm pixels, 100x100 valid -> 0.0100 ha, `geotiff_crs`); `test_ndvi_real_ortho_uses_band` (no generator call, `real_multispectral`); `test_clip_masks_outside_field`; `test_ortho_upload_not_queued`.
- [ ] Commit `feat(api): orthomosaic upload and queued analyses`.

### Task M3.9: Cleanup, samples, run docs

**Files:** Delete `backend/ndvi_inference.py`, `backend/cyclegan_inference.py` and every import of them; remove `save_analysis` from `app/api/fields.py` when no caller is left; modify `app/cli.py` (`load-samples <folder> --user <username> [--analyze]`: stores each `*.JPG` through the same service code as the upload endpoint, optionally queues analyses); `backend/README.md` (run the API and the worker, env vars, `--once`); tests `tests/test_cli.py` (`test_load_samples_idempotent`).

- [ ] `rg "ndvi_inference|cyclegan_inference|ndvi_snapshots|_compute_ndvi_from|print\(" backend/app` finds nothing (except the CLI's own user-facing output).
- [ ] Full suite green: `cd backend && venv/Scripts/python -m pytest -q`.
- [ ] Commit `refactor(imaging): remove inline inference modules, add load-samples`.
- [ ] Controller step (not the implementer): with Devan's OK to start the worker on the dev DB, upload one Mavic 3M sample, queue an analysis, run `python -m app.worker --once`, and record the duration in the ledger for the thesis performance note.

---

## Rulings made while writing this plan

- R1: Upload no longer creates a field from the photo footprint (old behaviour). BSD 2.3 says the user picks or draws a field when auto-link finds none. Cost if wrong: the old one-click flow comes back in M5 as a frontend step.
- R2: Batches accept JPEG only; GeoTIFF goes through `/api/orthomosaic/upload` + `POST /api/analyses`. BSD links batches to images, and orthomosaics have no `batch_id`. Cost: the M5 Amateur drop zone routes TIFF files to a second endpoint.
- R3: Legacy filename file routes (`/api/images/file/{name}`, `/api/orthomosaic/file/{name}`) stay until M5 removes `app.js`; new id routes are owner-checked. Nothing is deployed before M6, so the gap never reaches users.
- R4: `manual_area_ha` takes precedence over the TRD list order, because the user typed it for this analysis. Cost: one condition to move.
- R5: Job heartbeat uses `ndvi_analyses.updated_at` (no new column, no migration).
- R6: The pure-black border mask applies to JPEGs too (TRD 5.2 "fully transparent/black borders"), limited to regions connected to the image edge so dark shadows inside a field stay valid.
- R7: `class_breakdown` switches to the BSD list format now; `old_classification` adapts it for the old frontend; the dashboard views are revisited in M4.
- R8: The old frontend's inline-result display breaks once uploads stop running NDVI inline (aliases return 202). M5 rebuilds those screens; no deployed users exist before then.
