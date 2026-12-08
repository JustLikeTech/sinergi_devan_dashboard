# Sawahku M4: Fields and Insight Dashboard (API) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give the M5 screens every Lahan/Petak and dashboard endpoint from BSD 5: field CRUD with `parent_field_id`, split by line, GeoJSON/KML/zipped-SHP import, CSV/GeoJSON export, Pen Tool zones on the M3 pipeline, per-field analyses/timeseries/compare/drift, bulk re-analyse, farmer groups, and `/api/dashboard` overview/map/alerts/group.

**Architecture:** All dashboard numbers come from `fields.latest_analysis_id` (ruling R11) through the `v_field_latest` / `v_field_timeseries` / `v_user_overview` / `v_group_overview` views, never from raster files; one migration (0003) makes `v_field_latest` follow `latest_analysis_id`. Shared read helpers live in `app/services/insight.py`; raster work (zone stats, drift) reads the `ndvi.npy` each analysis already keeps, through one new `pipeline.placed_ndvi`. Import parsing is a pure module `app/processing/vector_io.py` (stdlib `zipfile`/`struct`/`xml.etree` + shapely/pyproj). The old `app.js` keeps working where the plan says so (R8 precedent); M5 replaces it.

**Tech Stack:** FastAPI, SQLAlchemy 2.0 + GeoAlchemy2, PostgreSQL 16 + PostGIS 3.5, shapely 2.2, pyproj 3.8, rasterio 1.5, NumPy 2.5, SciPy 1.18, slowapi, pytest. No new dependencies.

**Spec:** `D:\Claude Master\DocPrepWeb\TRD.txt` sections 4, 6, 6A, 6C, 9; `BSD.txt` sections 2.1 (farmer groups), 2.2, 2.5, 2.6, 2.7, 5, 6; `PRD.txt` FR-009, FR-011, FR-017. Master plan: `docs/superpowers/plans/2026-12-08-sawahku-v1-rebuild.md`. M3 plan and its rulings R1-R8: `docs/superpowers/plans/2026-12-08-sawahku-m3-imaging.md`; M3 ledger rulings R9-R16 and parked items: `.superpowers/sdd/2026-12-08-sawahku-m3-imaging/progress.md`, `final-review.md`. M2/M3 interfaces (`ApiError`, `audit`, `limiter`, `user_key`, `get_current_user`, `require_admin`, `get_setting`, `queue_analysis`, `scheme_classes`, `breakdown`, `analysis_out`, `_list_item`) are used as they are.

## Global Constraints

- Errors only through `ApiError(status, "<pesan Indonesia>", "<snake_case>")`: body `{"detail", "code"}`. No `HTTPException` left in files this plan touches (`fields.py` and `subplots.py` move over).
- Ownership: owner reads and writes. Admin is read-only on farmers' data: any GET of another user's field, subplot, analysis list, timeseries, compare, drift or group summary calls `audit(db, "admin_view", actor_id=admin.id, entity=<"field"|"farmer_group">, entity_id=..., request=request)` and commits it; every admin write on others' rows -> 403 `forbidden`. Missing or soft-deleted -> 404 `not_found`.
- Logs: never log exact GPS coordinates, polygon coordinates, emails, phone numbers or tokens at INFO; `logging`, not `print`. Import logs counts and codes only.
- Rate limits with `@limiter.limit(..., key_func=user_key)` from `app.services.ratelimit` (route takes `request: Request`): `POST /api/fields/import` 10/hour, `POST /api/fields/bulk/reanalyze` 10/hour, `POST /api/groups` 10/hour, `POST /api/groups/{id}/members` 30/hour. Over -> 429 `rate_limited`. Tested with the `rate_limit_on` fixture.
- Migrations: only migration **0003 (needs Devan's OK)** below. Write it, but run it (pytest applies it to `sawahku_test`) only after Devan's OK is in the ledger; `alembic upgrade head` on the dev DB `sawahku` is a controller step with Devan's OK.
- No new dependencies. Zipped SHP is read with stdlib `zipfile` + `struct`; KML with stdlib `xml.etree.ElementTree`.
- Geometry stored as EPSG:4326 `POLYGON` (`fields.boundary`, `subplots.geom`). `coords` in JSON stays `[[lat, lng], ...]` (old frontend order, `coords_to_geom`/`geom_to_coords`); GeoJSON in and out is RFC 7946 `[lng, lat]`. Area is PostGIS `area_ha_polygon` (`manual_area_ha` wins when set).
- "Latest analysis" of a field = `fields.latest_analysis_id` (R11, set by the pipeline). Every list, map, overview and alert reads it through `v_field_latest`. `synthetic_cyclegan` analyses never become latest (R18).
- Pagination `?page=&limit=` with `limit` <= 100 on every list.
- Numbers are JSON numbers (dot decimal). Indonesian decimal comma only inside message strings and CSV cells (`f"{x:.1f}".replace(".", ",")`).
- Old `app.js` keys stay in `FieldOut` and `SubPlotOut` until M5 (new keys are added, none renamed); routes removed by this plan are listed in its rulings.
- Tests run as role `sawahku_app`, use `fake_generator` (never a real checkpoint), and run with `export TEMP=E:/tmp TMP=E:/tmp;` (C: is nearly full). Install nothing. Do not start or stop PostgreSQL. Test command: `cd backend && export TEMP=E:/tmp TMP=E:/tmp; venv/Scripts/python -m pytest -q <file>`.

## Review Focus

1. A farmer uploads an older flight after a newer one: field list, map, overview and alerts all show the newer photo's analysis as latest (one definition, R11/R17). Test: `test_view_latest_follows_latest_analysis_id` (M4.1).
2. An SHP exported in UTM 49S (`.prj` EPSG:32749), or a GeoJSON with `[lat, lng]` swapped, is reprojected or rejected per feature with an Indonesian error, never stored in the sea or outside Indonesia's lon/lat range. Tests: `test_shp_utm_reprojected`, `test_import_rejects_out_of_range` (M4.4).
3. A field named `=HYPERLINK("http://x")` exported to CSV opens in Excel as text, not a formula. Test: `test_csv_escapes_formula` (M4.5).
4. A split line that stops inside the polygon, or cuts it into three parts, returns 422 `split_invalid` and creates nothing. Tests: `test_split_line_not_crossing`, `test_split_three_parts_rejected` (M4.3).
5. A zip without a `.shp`, a zip bomb, or a KML with a `<!DOCTYPE>`/entity returns 422 `import_invalid` with an Indonesian message, not a 500 or a hang. Tests: `test_import_zip_without_shp`, `test_import_zip_too_big_uncompressed`, `test_kml_doctype_rejected` (M4.4).

---

## Interfaces fixed by this plan

```python
# app/services/insight.py  (read side shared by fields, field_insight, dashboard, groups)
def latest_rows(db: Session, *, owner_id: int | None = None, group_id: int | None = None,
                field_ids: list[int] | None = None) -> list[RowMapping]
    # SELECT * FROM v_field_latest WHERE <filters>; columns after 0003: field_id, owner_id, parent_field_id,
    # farmer_group_id, name, field_area_ha, is_leaf, analysis_id, ndvi_source, ndvi_mean, class_breakdown,
    # damaged_pct, damaged_ha, total_area_ha, area_source, photo_date, finished_at, ndvi_std
def dominant_class(breakdown: list[dict] | None) -> dict | None     # row with max pct; tie -> first (sort_order)
def pct_sehat(breakdown: list[dict] | None) -> float | None         # pct(sangat_sehat) + pct(sehat), 2 dp
def aggregate(rows: list[RowMapping], classes: list[ClassDef]) -> dict
    # over rows with is_leaf only: {"field_count", "total_ha", "damaged_ha", "pct_only_count",
    #  "classes": [{"class", "label", "color", "ha", "pct"}]}  (ha summed from class_breakdown rows with ha;
    #  pct = class ha / sum of class ha x 100, 2 dp; null when no ha)
def descendant_ids(db: Session, field_id: int) -> list[int]          # recursive CTE, live fields only
def alerts(db: Session, rows: list[RowMapping]) -> list[dict]        # M4.11

# app/api/fields.py
def get_owned_field(db: Session, field_id: int, user: User, write: bool = False,
                    request: Request | None = None) -> Field     # ApiError 404/403; audited admin read
def field_to_out(f: Field, db: Session, latest: RowMapping | None = None,
                 summary: dict | None = None) -> FieldOut

# app/processing/pipeline.py
def placed_ndvi(db: Session, a: NdviAnalysis) -> tuple[np.ndarray, Affine | None, Any]
    # ndvi.npy on a georeferenced grid: (array, transform, crs) via _georeferenced_ndvi (ortho: its CRS,
    # transform read with rasterio.open like recompute; JPEG with footprint: north_up, "EPSG:4326");
    # (array, None, None) when not georeferenced; ApiError 409 raster_missing when the file is gone

# app/processing/vector_io.py
@dataclass
class ImportedFeature:
    index: int; name: str | None; geom: Polygon | None     # EPSG:4326, valid
    error_code: str | None; error_detail: str | None       # Indonesian
def parse_features(filename: str, data: bytes) -> tuple[str, list[ImportedFeature]]
    # -> (import_source "geojson" | "kml" | "shp", features); ApiError 422 import_invalid for a bad file

# app/processing/drift.py   (moved from backend/drift_detection.py)
def compute_ndvi_drift(before: np.ndarray, after: np.ndarray, classes: list[ClassDef], *,
                       degradation_threshold: float = -0.10, improvement_threshold: float = 0.10,
                       min_hotspot_px: int = 9, max_hotspots: int = 50) -> dict
def align_to(src: np.ndarray, src_transform, src_crs, dst_shape: tuple[int, int], dst_transform, dst_crs) -> np.ndarray
    # rasterio.warp.reproject, Resampling.nearest, src/dst nodata NaN
```

Router order in `app/main.py`: `field_io` and `field_insight` are included **before** `fields`, so `/api/fields/export`, `/import` and `/bulk/reanalyze` never hit `/{field_id}`.

---

### Task M4.1: One "latest analysis" for views and pipeline

**Files:** Create `backend/app/migrations/versions/0003_field_latest_follows_pointer.py` **(needs Devan's OK)**, `backend/app/services/insight.py` (`latest_rows`, `dominant_class`, `pct_sehat`, `aggregate`, `descendant_ids`); modify `backend/app/processing/pipeline.py` (`_process`: `if field is not None and a.ndvi_source != "synthetic_cyclegan":`), `backend/tests/test_migrations.py` (existing view tests set `f.latest_analysis_id`); tests `backend/tests/test_migrations.py`, `backend/tests/test_insight.py`, `backend/tests/test_pipeline.py`.

**Interfaces:** Produces the `insight.py` functions above and the 0003 view columns.

- [ ] **Step 1: Failing tests**
  - `test_view_latest_follows_latest_analysis_id`: two completed analyses; the one with the *earlier* `finished_at` is `fields.latest_analysis_id` -> `v_field_latest.analysis_id` is that one.
  - `test_view_latest_has_ndvi_std`: `ndvi_std=0.1234` -> row `ndvi_std == Decimal("0.1234")`.
  - Update `test_v_field_latest_picks_latest_completed`, `test_v_user_overview_flags_by_alert_rule`, `test_overview_counts_leaf_fields_once` to set `f.latest_analysis_id`; assertions unchanged.
  - `test_cyclegan_never_latest` (test_pipeline.py): field with a completed pix2pix latest; run a `synthetic_cyclegan` analysis with `fake_generator` -> `latest_analysis_id` unchanged.
  - `test_dominant_and_pct_sehat`: rows `[sangat_sehat 30, sehat 30, kurang_sehat 40]` -> dominant `kurang_sehat`, pct_sehat 60.00; tie `[sehat 50, rusak 50]` -> `sehat`; `None` -> None.
  - `test_aggregate_leaf_only`: Lahan (not leaf, has its own analysis) + 2 Petak with ha rows `sehat 1.0, rusak 0.5` and `sehat 0.5` + 1 pct-only Petak -> `field_count 3`, `classes` sehat ha 1.5 pct 75.00, rusak ha 0.5 pct 25.00, `pct_only_count 1`, Lahan's own numbers not counted.
  - `test_descendant_ids`: Lahan -> Petak -> sub-Petak, plus a soft-deleted child -> two live ids.
- [ ] **Step 2:** Run `pytest -q tests/test_migrations.py tests/test_insight.py tests/test_pipeline.py::test_cyclegan_never_latest`: FAIL.
- [ ] **Step 3: Migration 0003** (revises 0002). `upgrade`: `CREATE OR REPLACE VIEW v_field_latest` with the same columns in the same order, the analysis joined by `a.id = f.latest_analysis_id AND a.status IN ('completed','completed_pct_only')` instead of `DISTINCT ON ... finished_at`, and `a.ndvi_std` appended as the last column. `downgrade`: drop `v_group_overview`, `v_user_overview`, `v_field_latest`; recreate them from `0001`'s `VIEW_SQL` (load the module with `importlib.util.spec_from_file_location` on `Path(__file__).with_name("0001_initial.py")`); re-`GRANT SELECT` on the three to the app role exactly as 0001 does.
- [ ] **Step 4: Controller gate:** Devan's OK for 0003 recorded in the ledger, then run the Step 2 command and `pytest -q tests/test_migrations.py::test_upgrade_downgrade_upgrade`: PASS.
- [ ] **Step 5:** Commit `feat(db): v_field_latest follows fields.latest_analysis_id; CycleGAN never latest`.

### Task M4.2: Lahan/Petak CRUD and plot-table list

**Files:** Modify `backend/app/api/fields.py`, `backend/app/schemas/field.py`, `backend/app/api/admin.py` (nothing else; `user_fields` already audits); tests `backend/tests/test_fields.py` (new; move `test_create_and_list_field`/`test_field_owner_only` assertions from `test_smoke.py` only if they break).

**Interfaces:**
- Consumes: `latest_rows`, `dominant_class`, `pct_sehat`, `aggregate`, `descendant_ids` (M4.1).
- Produces: `get_owned_field(..., request=None)` (signature above; callers with `write=True` unchanged), `field_to_out(f, db, latest=None, summary=None)`, `FieldOut` new keys: `parent_field_id: int | None`, `farmer_group_id: int | None`, `growth_phase: str | None`, `village: str | None`, `manual_area_ha: float | None`, `import_source: str | None`, `is_lahan: bool` (parent is null), `days_after_planting: int | None` (WIB today - `planting_date`), `latest: LatestOut | None` = `{analysis_id, ndvi_source, ndvi_mean, ndvi_std, pct_sehat, dominant_class, dominant_label, dominant_color, damaged_pct, damaged_ha, area_source, photo_date}`, `summary: dict | None` (`aggregate` over leaf descendants; only when the field has live children). `FieldCreate`/`FieldUpdate` gain `parent_field_id`, `farmer_group_id`, `growth_phase` (`^(vegetative|generative|ripening|other)$`), `village` (<= 100), `manual_area_ha` (`gt=0, le=10000`).

- [ ] **Step 1: Failing tests** (`test_fields.py`; helper `_square(lat, lng, d)` as in test_images.py, around `-8.3, 113.6`)
  - `test_list_paginated_with_total_header`: 3 fields, `?page=2&limit=2` -> body is a JSON **array** of 1, header `X-Total-Count: 3`; `limit=101` -> 422.
  - `test_list_filters`: `crop_type=edamame`, `growth_phase=ripening`, `parent_field_id=<lahan>` (children only), `parent_field_id=0` (top-level only), `q=sabrang` (ILIKE on name, variety, location_label), `health_class=rusak` (dominant class of latest) each return exactly the matching ids.
  - `test_plot_table_columns`: field with a completed latest (`ndvi_std 0.1`, breakdown sehat 70 / rusak 30, planting date 10 days ago WIB) -> `latest.ndvi_std == 0.1`, `latest.pct_sehat == 70.0`, `latest.dominant_class == "sehat"`, `days_after_planting == 10`; field without analysis -> `latest is None`, `health_category == "no_data"`.
  - `test_lahan_summary_from_petak`: Lahan with 2 Petak -> Lahan `summary.field_count == 2`, `summary.total_ha` = sum of Petak areas (+/- 0.0001); Petak `summary is None`.
  - `test_parent_must_be_own_live_field`: other user's field -> 403 `forbidden`; deleted -> 404; `PUT` making a field its own grandparent -> 422 `parent_cycle`.
  - `test_group_requires_membership`: `farmer_group_id` of a group the user is not in -> 403 `not_group_member`; member -> 200.
  - `test_admin_reads_audited_cannot_write`: admin `GET /api/fields/{farmer field}` -> 200 + one `audit_logs` row `admin_view`, entity `field`; `PUT`/`DELETE` -> 403; admin `GET /api/fields` -> only the admin's own fields.
  - `test_delete_audited_and_cascades`: delete Lahan -> Lahan and its Petak `deleted_at` set, one `audit_logs` row `field_delete` with `details == {"children": 1}`.
  - `test_errors_are_api_errors`: unknown id -> `{"code": "not_found"}`; bad `planted` -> 422 `invalid_date`.
- [ ] **Step 2:** `pytest -q tests/test_fields.py`: FAIL.
- [ ] **Step 3:** Implement. List: one query for the user's live fields with the SQL filters, `latest_rows(db, owner_id=...)` once (no per-field query), then `health_class` filter and page slice in Python with the comment `# shortcut: filters health_class and pages in Python; fine below ~1000 fields per user, move dominant class into SQL when larger`. Cycle check: walk `parent_field_id` up from the new parent; meeting the field itself -> 422 `parent_cycle` ("Induk lahan tidak boleh petak itu sendiri atau turunannya."). Messages: `not_found` "Lahan tidak ditemukan", `forbidden` "Akses ditolak", `not_group_member` "Anda bukan anggota kelompok tani ini.", `invalid_date` "Format tanggal tidak dikenali (contoh: 10 Jan 2025)".
- [ ] **Step 4:** `pytest -q tests/test_fields.py tests/test_smoke.py tests/test_images.py tests/test_batches.py tests/test_orthomosaic.py`: PASS.
- [ ] **Step 5:** Commit `feat(api): Lahan/Petak CRUD with hierarchy, filters and plot-table columns`.

### Task M4.3: Split a plot by a line

**Files:** Modify `backend/app/api/fields.py` (`POST /api/fields/{field_id}/split`), `backend/app/schemas/field.py` (`SplitIn {line: {"type": "LineString", "coordinates": [[lng, lat], ...]}}`, >= 2 points); tests `backend/tests/test_fields.py`.

**Interfaces:** Consumes `get_owned_field(write=True)`, `field_to_out`. Produces `POST /api/fields/{id}/split` -> 201 `list[FieldOut]` (2 items).

- [ ] **Step 1: Failing tests** (field = `_square(-8.3, 113.6, d=0.001)`; vertical line `[[113.6, -8.302], [113.6, -8.298]]`)
  - `test_split_two_children`: 201, two fields named `"<name> A"` / `"<name> B"`, both `parent_field_id == original.id`, areas each within 1% of half the original, sum within 0.0001 ha of the original; original still live; `crop_type`, `variety`, `planting_date`, `farmer_group_id` inherited; `import_source == "manual"`.
  - `test_split_line_not_crossing`: line ending inside (`[[113.6, -8.302], [113.6, -8.3]]`) -> 422 `split_invalid`, field count unchanged.
  - `test_split_three_parts_rejected`: zig-zag line crossing three times -> 422 `split_invalid`.
  - `test_split_other_user_forbidden` (403) and admin (403).
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** `shapely.ops.split(boundary, LineString(line))`; exactly 2 `Polygon` parts, else 422 `split_invalid` "Garis harus memotong petak menjadi tepat dua bagian." Part A = the part containing the smaller centroid x (west), then y. Field without boundary -> 422 `no_boundary`.
- [ ] **Step 4:** PASS. Commit `feat(api): split a plot into two child plots by a line`.

### Task M4.4: Import GeoJSON, KML and zipped SHP

**Files:** Create `backend/app/processing/vector_io.py`, `backend/app/api/field_io.py` (router prefix `/api/fields`, included before `fields` in `app/main.py`); tests `backend/tests/test_vector_io.py`, `backend/tests/test_field_io.py`.

**Interfaces:** Produces `parse_features` / `ImportedFeature` (above); `POST /api/fields/import` multipart `file`, optional form `parent_field_id` -> 201 `{"import_source", "created": [{"index", "id", "name", "area_ha"}], "errors": [{"index", "name", "code", "detail"}]}`.

- [ ] **Step 1: Failing tests** (`test_vector_io.py` builds inputs in memory; a test helper `_shp_zip(polys, prj_wkt=None, names=None)` writes minimal `.shp`/`.shx`/`.dbf` bytes with `struct`)
  - `test_geojson_feature_collection`: 2 polygons with `properties.name` -> 2 features, names kept, `source == "geojson"`.
  - `test_geojson_legacy_crs_member`: `"crs": {"properties": {"name": "urn:ogc:def:crs:EPSG::32749"}}` with UTM coords -> geom within 1e-6 deg of the expected lon/lat.
  - `test_import_rejects_out_of_range`: `[lat, lng]` swapped so lon = -8.3, lat = 113.6 -> feature error `out_of_range`.
  - `test_invalid_ring_repaired_or_rejected`: ring with a duplicate closing spike -> repaired by `make_valid` to one Polygon; bow-tie -> error `invalid_geometry`.
  - `test_multipart_rejected`: MultiPolygon with 2 parts -> `multipart`; with 1 part -> accepted as Polygon.
  - `test_kml_placemarks`: KML 2.2 with 2 `Placemark` (one with `innerBoundaryIs`) -> 2 features, hole kept, names from `<name>`.
  - `test_kml_doctype_rejected`: `<!DOCTYPE kml [<!ENTITY x "y">]>` -> ApiError 422 `import_invalid`.
  - `test_shp_polygon_with_hole`: outer ring clockwise + hole counter-clockwise -> one Polygon with 1 interior; DBF `NAMA` column -> name.
  - `test_shp_utm_reprojected`: `.prj` WKT of EPSG:32749 -> lon/lat within 1e-6 of expected.
  - `test_shp_without_prj_lonlat_ok` and `test_shp_without_prj_projected_rejected` (`no_crs`).
  - `test_import_zip_without_shp`, `test_import_zip_too_big_uncompressed` (member `file_size` sum > 50 MiB), unknown extension `.kmz` -> each ApiError 422 `import_invalid`.
  - `test_field_io.py::test_import_partial_success`: 3 features, 1 bad -> 201, 2 created with `import_source` `geojson`, `owner_id` = user, 1 error row with Indonesian `detail`.
  - `test_import_under_parent`: `parent_field_id` = own Lahan -> created rows point to it; other user's -> 403.
  - `test_import_limits`: file > 10 MiB -> 413 `file_too_large`; 501 features -> 422 `import_invalid`.
  - `test_import_rate_limited` (with `rate_limit_on`: 11th call in an hour -> 429).
  - `test_import_logs_no_coordinates` (`caplog` at INFO contains no `113.6`).
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Implement `parse_features`. Format by extension: `.geojson`/`.json`, `.kml`, `.zip`. Name = first non-empty of properties/DBF columns `name`, `nama`, `Name`, `NAMA`, `id`, else None (API names it `f"Petak {index + 1}"`). Per feature: reproject to EPSG:4326 (`pyproj.Transformer`, `always_xy=True`); `shapely.make_valid` -> must be one `Polygon` with area > 0 (`invalid_geometry`); every vertex within lon 90..145, lat -12..7 (Indonesia, `out_of_range`). Limits: file 10 MiB, 500 features, zip members' summed `file_size` 50 MiB, exactly one `.shp` in the zip (with `.dbf` optional, `.prj` optional); never extract to disk. KML: refuse bytes containing `<!DOCTYPE` or `<!ENTITY` before parsing; match tags by local name (ignore namespace); `MultiGeometry` with > 1 Polygon -> `multipart`. SHP reader (shape types 5, 15, 25 only, else `unsupported_shape`): records via `.shp` headers (big-endian record header, little-endian content); ring grouping:

  ```text
  for each ring in record order:
      if signed_area(ring) < 0 (clockwise in x/y):  start a new polygon with ring as shell
      else: add ring as a hole of the last shell (no shell yet -> treat as shell)
  more than one shell in a record -> error "multipart"
  ```
  No `.prj`: accept only when every vertex is within lon -180..180, lat -90..90, else `no_crs`. Error details (Indonesian): `invalid_geometry` "Bentuk petak tidak valid.", `multipart` "Fitur terdiri dari beberapa bagian; pisahkan menjadi petak terpisah.", `out_of_range` "Koordinat di luar wilayah Indonesia; periksa sistem koordinat.", `no_crs` "Sistem koordinat tidak diketahui (file .prj tidak ada).", `unsupported_shape` "Jenis geometri tidak didukung; gunakan poligon.". File-level `import_invalid` detail "File tidak dapat dibaca. Gunakan GeoJSON, KML, atau SHP dalam ZIP." The API creates one `Field` per good feature (`import_source` from the parser, `crop_type` default) in one transaction; logs `"import %s: %d created, %d errors"`.
- [ ] **Step 4:** PASS. Commit `feat(api): import plots from GeoJSON, KML and zipped SHP`.
- [ ] **Step 5 (controller, needs Devan):** import one SHP and one KML exported from QGIS / Google Earth of a real Jember plot; record the result in the ledger (the SHP reader is tested only against the test helper's writer).

### Task M4.5: Export CSV and GeoJSON

**Files:** Modify `backend/app/api/field_io.py` (`GET /api/fields/export`); tests `backend/tests/test_field_io.py`.

**Interfaces:** Consumes `latest_rows`, `dominant_class`, `pct_sehat`. Produces `GET /api/fields/export?format=csv|geojson` (own live fields; same filters as the list except paging).

- [ ] **Step 1: Failing tests**
  - `test_export_csv_columns`: header line (after the BOM) exactly `ID;Petak;Lahan induk;Luas (ha);Varietas;Tanam;Fase;HST;NDVI rata-rata;Simpangan baku;% Sehat;Kelas dominan;Analisis terakhir`; a 1.25 ha field renders `1,2500`; `Content-Type` `text/csv; charset=utf-8`; `Content-Disposition` `attachment; filename="sawahku-petak-YYYYMMDD.csv"` (WIB date); body starts with `\ufeff`.
  - `test_csv_escapes_formula`: name `=HYPERLINK("http://x")` -> cell starts with `'=`; same for leading `+`, `-`, `@`.
  - `test_export_geojson`: `FeatureCollection`, one `Feature` per field, geometry `[lng, lat]` ring closed, `properties` keys `id, name, parent_field_id, area_ha, variety, planting_date, growth_phase, ndvi_mean, dominant_class, photo_date`; a field without boundary has `"geometry": null`; media type `application/geo+json`.
  - `test_export_only_own`: other user's fields absent; admin export contains only admin's own.
  - `test_export_bad_format` -> 422.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** stdlib `csv` with `delimiter=";"`; dates `DD MMM YYYY` (WIB, the existing `format_date_id`); "Analisis terakhir" = `photo_date` in WIB `DD MMM YYYY, HH.mm WIB`.
- [ ] **Step 4:** PASS. Commit `feat(api): export plots as CSV and GeoJSON`.

### Task M4.6: Pen Tool zones on the pipeline; remove legacy crop code

**Files:** Rewrite `backend/app/api/subplots.py`; modify `backend/app/schemas/subplot.py` (`SubPlotCreate.create_petak: bool = False`; `SubPlotOut` adds `class_breakdown: list | None`, `stats_analysis_id: int | None`), `backend/app/processing/pipeline.py` (`placed_ndvi`); delete from `backend/app/api/orthomosaic.py` the whole "Legacy: used only by app/api/subplots.py" section (`_new_mosaic` .. `crop_tif_to_polygon`, every helper below that marker) and from `backend/app/api/fields.py` `save_analysis` and `CLASSIFIER_SCHEME`; tests `backend/tests/test_subplots.py` (new), `backend/tests/test_pipeline.py`.

**Interfaces:** Consumes `placed_ndvi`, `scheme_classes`, `breakdown`, `get_owned_field`, `old_classification`. Produces `placed_ndvi` (used again by M4.8); `POST /api/fields/{field_id}/subplots` -> 201 `SubPlotOut`; `GET` list; `DELETE /api/subplots/{id}` 204.

- [ ] **Step 1: Failing tests** (field around a georeferenced ortho analysis from `test_orthomosaic.py`'s synthetic GeoTIFF helper, run with `fake_generator`)
  - `test_placed_ndvi_ortho_and_plain`: ortho analysis -> transform not None, crs = the GeoTIFF CRS; stripped-JPEG analysis -> `(array, None, None)`; `ndvi.npy` removed -> ApiError 409 `raster_missing`.
  - `test_zone_stats_from_latest`: zone = west half of the field -> `stats_analysis_id == field.latest_analysis_id`, `class_breakdown` pct sums to 100.00 +/- 0.01, class ha sum within 0.0001 of the zone's `area_ha`, `avg_ndvi` and `damage_percent` filled, `ndvi_classification` in the old key shape.
  - `test_zone_without_georef_is_geometry_only`: field whose latest is pct-only -> 201, `class_breakdown is None`, `area_ha` > 0.
  - `test_zone_outside_field`: zone not intersecting the field -> 422 `outside_field`.
  - `test_zone_stats_refresh_on_new_latest`: new latest analysis -> owner's `GET` list returns `stats_analysis_id` = the new id; admin's `GET` (audited) returns stored stats unchanged and writes one `admin_view` row.
  - `test_create_petak_from_zone`: `create_petak: true` -> a child field (`parent_field_id` = field, `boundary` = zone) and `derived_field_id` = its id; no `OrthoMosaic` or `NdviAnalysis` row is added.
  - `test_delete_subplot_owner_only`: other user 404; deleting keeps a created Petak.
  - `test_no_legacy_crop_code`: `import app.api.orthomosaic as o; assert not hasattr(o, "crop_tif_to_polygon") and not hasattr(o, "_new_mosaic")`.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Zone stats: `placed_ndvi(latest)`; zone polygon to the grid CRS (`pyproj`, `always_xy`), `rasterio.features.geometry_mask(..., invert=True)`; `valid = mask & isfinite(ndvi)`; `breakdown(ndvi, valid, scheme_classes(db, a.scheme_id, a.user_thresholds), float(zone.area_ha))` after `db.flush(); db.refresh(zone)`; stored in `subplots.stats` = `{"class_breakdown", "ndvi_mean", "damaged_pct", "damaged_ha", "valid_pixels", "derived_field_id"}`. No valid pixel in the zone -> stats null. Stale = `stats_analysis_id != field.latest_analysis_id`; refreshed and committed on the owner's `GET` only.
- [ ] **Step 4:** `rg "crop_tif_to_polygon|_new_mosaic|save_analysis|CLASSIFIER_SCHEME" backend/app` finds nothing; `pytest -q tests/test_subplots.py tests/test_pipeline.py tests/test_orthomosaic.py tests/test_smoke.py`: PASS.
- [ ] **Step 5:** Commit `refactor(api): Pen Tool zones read pipeline rasters; drop legacy crop code`.

### Task M4.7: Per-field analyses, timeseries and compare

**Files:** Create `backend/app/api/field_insight.py` (prefix `/api/fields`, included before `fields`); tests `backend/tests/test_field_insight.py`.

**Interfaces:** Consumes `get_owned_field(request=...)`, `_list_item` and `analysis_out` from `app.api.analyses`. Produces:
- `GET /api/fields/{id}/analyses?page=&limit=&status=` -> `{"items": [_list_item], "total"}` newest `queued_at` first (all requesters' analyses of that field).
- `GET /api/fields/{id}/timeseries?ndvi_source=` -> `{"field_id", "points": [{"analysis_id", "photo_date", "ndvi_source", "model", "ndvi_mean", "damaged_pct", "damaged_ha", "classes": [{"class", "pct", "ha"}]}]}` from `v_field_timeseries`, oldest `photo_date` first.
- `GET /api/fields/{id}/compare?a=&b=` -> `{"a": analysis_out, "b": analysis_out, "schemes_differ": bool, "diff": {"ndvi_mean", "damaged_pct", "damaged_ha", "classes": [{"class", "label", "pct_a", "pct_b", "delta"}]}}`; `delta = pct_b - pct_a` (2 dp), null when a class is missing on one side; class order = b's scheme, then a-only classes.

- [ ] **Step 1: Failing tests**
  - `test_timeseries_ordered_and_tagged`: 3 completed (one CycleGAN) + 1 failed -> 3 points ordered by `photo_date`, CycleGAN point has `ndvi_source == "synthetic_cyclegan"`; `?ndvi_source=synthetic_pix2pix` -> 2 points.
  - `test_compare_same_field_only`: `b` of another field -> 422 `not_same_field`; `b` queued -> 409 `not_ready`.
  - `test_compare_v3_vs_v4`: thesis_4 vs model_v4_5 -> `schemes_differ` true, `non_vegetasi` row `pct_a is None` and `delta is None`; `sehat` delta = exact difference.
  - `test_field_analyses_paginated`: `limit=1` -> 1 item, `total` = count.
  - `test_admin_insight_audited`: admin GET on each of the three routes -> 200 and one `admin_view` row each (entity `field`).
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(api): per-field analyses, timeseries and compare`.

### Task M4.8: Drift moves to fields, on aligned rasters

**Files:** Create `backend/app/processing/drift.py` (body of `backend/drift_detection.py`, with the class table replaced by `classes`); delete `backend/drift_detection.py`; modify `backend/app/api/field_insight.py` (`GET /api/fields/{id}/drift?from=&to=`), `backend/app/api/synthetic_ndvi.py` (delete `get_drift`, `clear_snapshots`, `_get_field`, `_rasters`; keep `/analyze` and `queue_alias`), `backend/tests/test_smoke.py` (delete `test_admin_cannot_delete_farmer_snapshots`; move `test_admin_can_read_drift` to the new route); tests `backend/tests/test_drift.py`.

**Interfaces:** Consumes `placed_ndvi` (M4.6), `scheme_classes`. Produces `compute_ndvi_drift`, `align_to` (above) and the route -> `{"field_id", "from_analysis_id", "to_analysis_id", "aligned": bool, "warning": str | None, "drift_score", "net_change", "degraded_pct", "improved_pct", "class_before": [{"class", "label", "pct"}], "class_after": [...], "hotspots": [{"pixels", "avg_change", "bbox", "bounds": [[s, w], [n, e]] | None}], "is_drifting", "summary"}`.

- [ ] **Step 1: Failing tests**
  - `test_drift_classes_follow_scheme`: before all 0.5, after all 0.1 on `model_v4_5` -> `class_before` sehat 100.0, `class_after` rusak 100.0; `degraded_pct == 100.0`; summary starts with `"Penurunan kesehatan terdeteksi"`.
  - `test_align_to_shifts_grid`: 10x10 source shifted one pixel east of the destination grid -> column 0 NaN, column 1 = source column 0.
  - `test_drift_aligned_when_georeferenced`: two ortho analyses of one field -> `aligned` true, `warning` None, each hotspot has `bounds`.
  - `test_drift_unaligned_warns`: two stripped-JPEG analyses -> `aligned` false, `warning == "Foto tidak bergeoreferensi; perbandingan per piksel hanya perkiraan."`, hotspot `bounds` None.
  - `test_drift_defaults_two_newest`: 3 completed non-CycleGAN analyses -> `from`/`to` = the 2nd and 1st newest by R11 recency; fewer than 2 with rasters -> 409 `drift_needs_two` "Butuh minimal dua analisis selesai untuk lahan ini.".
  - `test_drift_admin_audited` (200 + `admin_view` row); `test_old_drift_route_gone` (`GET /api/synthetic-ndvi/drift/1` -> 404).
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Both rasters through `placed_ndvi`; both georeferenced -> `align_to(after onto before's grid)`, hotspot bbox -> `bounds` with `rasterio.transform.array_bounds` on the bbox window and `rasterio.warp.transform_bounds(crs, "EPSG:4326", ...)`; otherwise keep the old nearest resize and set `aligned=false`. Classes = `scheme_classes(db, to.scheme_id)`.
- [ ] **Step 4:** `rg "drift_detection" backend` finds nothing; PASS.
- [ ] **Step 5:** Commit `refactor(api): drift per field on aligned rasters with scheme classes`.

### Task M4.9: Bulk re-analyse

**Files:** Modify `backend/app/api/field_insight.py` (`POST /api/fields/bulk/reanalyze`); tests `backend/tests/test_field_insight.py`.

**Interfaces:** Consumes `queue_analysis`. Produces `POST /api/fields/bulk/reanalyze {"field_ids": list[int] (1..100, unique)}` -> 202 `{"queued": [{"field_id", "analysis_id"}], "skipped": [{"field_id", "code", "detail"}]}`.

- [ ] **Step 1: Failing tests**
  - `test_bulk_requeues_latest_source`: field whose latest came from image X -> new `queued` analysis on X with `ndvi_source synthetic_pix2pix`, the default pix2pix model, `field_id` = field.
  - `test_bulk_falls_back_to_newest_source`: no analysis, one live image linked -> queued on that image; no image/ortho -> skipped `no_source` "Belum ada foto untuk lahan ini.".
  - `test_bulk_skips_real_ndvi_ortho`: latest source is an `ndvi_real` ortho -> skipped `no_source`.
  - `test_bulk_skips_already_queued`: a `queued` analysis on the same source exists -> skipped `already_queued` "Analisis lahan ini sedang diproses.".
  - `test_bulk_ownership`: other user's id -> skipped `forbidden` (not a 403 for the whole call); admin -> every id skipped `forbidden`, nothing queued.
  - `test_bulk_limits`: 101 ids -> 422; 11th call in an hour with `rate_limit_on` -> 429.
- [ ] **Step 2:** FAIL. **Step 3:** One transaction; per-field `ApiError` from `queue_analysis` becomes a `skipped` row with its code and detail. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(api): bulk re-analyse selected plots`.

### Task M4.10: Farmer groups

**Files:** Create `backend/app/api/groups.py`, `backend/app/schemas/group.py`; register in `app/main.py`; tests `backend/tests/test_groups.py`.

**Interfaces:** Consumes models `FarmerGroup`, `FarmerGroupMember`, `audit`. Produces `group_for_member(db, group_id: int, user: User, request: Request) -> FarmerGroup` (members, or admin with an audited read; else 403 `not_group_member`; missing 404) used by M4.11, and:
- `GET /api/groups/mine` -> `[{"id", "name", "regency", "village", "my_role", "members": [{"user_id", "username", "full_name", "nickname", "group_role", "joined_at"}]}]` (no email, phone, avatar).
- `POST /api/groups {name 1..100, regency?, village?}` -> 201; creator becomes `leader`; audit `group_create`.
- `POST /api/groups/{id}/members {username, group_role="member"|"leader"}` -> 201 member row; leader only (403 `not_leader` "Hanya ketua kelompok yang dapat mengubah anggota."); unknown username 404 `user_not_found`; already in -> 409 `already_member`; audit `group_member_add`.
- `DELETE /api/groups/{id}/members/{user_id}` -> 204; leader removes anyone, a member removes only self; removing the last leader -> 409 `last_leader` "Kelompok harus memiliki minimal satu ketua."; sets `farmer_group_id = NULL` on that user's fields in the group; audit `group_member_remove`.

- [ ] **Step 1: Failing tests:** `test_create_makes_leader`, `test_add_member_leader_only`, `test_add_unknown_and_duplicate`, `test_member_can_leave_and_fields_unshared`, `test_last_leader_cannot_leave`, `test_mine_hides_contacts` (no `email`/`phone` key anywhere in the body), `test_group_rate_limits` (11th create -> 429), `test_membership_changes_audited`.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS.
- [ ] **Step 5:** Commit `feat(api): farmer groups and membership`.

### Task M4.11: Dashboard overview, map, alerts and group summary

**Files:** Create `backend/app/api/dashboard.py`; modify `backend/app/services/insight.py` (`alerts`); register in `app/main.py`; tests `backend/tests/test_dashboard.py`.

**Interfaces:** Consumes `latest_rows`, `aggregate`, `dominant_class`, `pct_sehat`, `group_for_member`, `get_setting`, `scheme_classes`. Produces:
- `alerts(db, rows) -> list[{"kind", "field_id", "field_name", "analysis_id", "damaged_pct", "message", "link": {"field_id", "analysis_id"}}]` over leaf rows with a latest analysis, rules from `get_setting(db, "dashboard_alert_rules", {"damaged_pct_above": 20, "damaged_pct_increase": 10})`: `damaged_high` when `damaged_pct > damaged_pct_above`, message `f"Rusak {pct}% dari luas tanam: periksa petak {name}"` (pct with comma, 1 dp); `damaged_increase` when latest `damaged_pct` minus the previous completed non-CycleGAN analysis of that field (by `photo_date`) > `damaged_pct_increase` points, message `f"Rusak naik lebih dari {rule}% sejak foto terakhir: periksa petak {name}"`. A field can have both. Sorted by `damaged_pct` desc.
- `GET /api/dashboard/overview` -> `{"field_count", "lahan_count", "total_ha", "damaged_ha", "classes" (aggregate), "pct_only_count", "fields_needing_attention" (distinct field ids in alerts), "latest_upload_at", "latest_photo_date", "estimated_harvest_t" (sum of `field_area_ha x yield_t_per_ha` over leaf fields with yield; null when none), "alerts": first 5}`; numbers from `v_user_overview` where it has them.
- `GET /api/dashboard/map` -> GeoJSON `FeatureCollection` of own live fields with a boundary; `properties`: `id, name, parent_field_id, is_leaf, analysis_id, dominant_class, label, color` (dominant class colour; null + `label "Belum dianalisis"` without analysis), `ndvi_mean, damaged_pct, photo_date, overlay` (`{url, bounds}` of the latest, as `analysis_out`), `real_overlay` (same, newest completed `real_multispectral` analysis of the field, else null).
- `GET /api/dashboard/alerts` -> `{"items": alerts}`.
- `GET /api/dashboard/group/{group_id}` -> `v_group_overview` numbers + `aggregate` over the group's leaf rows + `fields: [{"field_id", "name", "owner_username", "area_ha", "dominant_class", "pct_sehat", "damaged_pct", "photo_date"}]` (no geometry, no photos, no contacts) + `members` as `/mine`.

- [ ] **Step 1: Failing tests**
  - `test_overview_totals`: 2 leaf Petak (1.0 ha sehat 100%; 0.5 ha rusak 40% / sehat 60%) + yield 6 t/ha on the first -> `total_ha 1.5`, `classes` sehat ha 1.3 pct 86.67, rusak ha 0.2 pct 13.33, `estimated_harvest_t 6.0`.
  - `test_alert_rules`: latest damaged 30 -> `damaged_high` with message `"Rusak 30,0% dari luas tanam: periksa petak Petak B"`; previous 5 -> latest 18 -> `damaged_increase` message `"Rusak naik lebih dari 10% sejak foto terakhir: periksa petak Petak C"`; setting `{"damaged_pct_above": 40, "damaged_pct_increase": 50}` -> no alerts; a CycleGAN run in between is ignored as "previous".
  - `test_overview_attention_matches_alerts`: `fields_needing_attention` == number of distinct fields in `GET /alerts`.
  - `test_map_geojson`: feature per bounded field, `color == "#91cf60"` for a sehat-dominant field, unanalysed field `color is None` and `label == "Belum dianalisis"`, `real_overlay` set only for the field with a real NDVI analysis.
  - `test_dashboard_only_own`: other user's fields never appear; admin's dashboard shows only admin's own.
  - `test_group_summary_members_only`: non-member 403 `not_group_member`; member 200, fields of members who set `farmer_group_id` only, no `coords`/`geometry`/`email`/`phone` key; admin 200 + `admin_view` row entity `farmer_group`.
- [ ] **Step 2:** FAIL. **Step 3:** Implement. **Step 4:** PASS.
- [ ] **Step 5:** Full suite `cd backend && export TEMP=E:/tmp TMP=E:/tmp; venv/Scripts/python -m pytest -q`: all pass. `rg "HTTPException" backend/app/api/fields.py backend/app/api/subplots.py` finds nothing.
- [ ] **Step 6:** Commit `feat(api): insight dashboard overview, map, alerts and group summary`.

---

## Rulings made while writing this plan

- R17: `v_field_latest` joins `fields.latest_analysis_id` (keeps R11) through migration 0003 (needs Devan's OK); `ndvi_std` appended for the plot table. Why: one definition of "latest" for cards, table, overview and alerts (M3 final-review M5). Cost if wrong: if Devan prefers "last finished", revert the view and drop the R11 rule in `pipeline._process`.
- R18: `synthetic_cyclegan` analyses never become a field's latest; they still appear in timeseries, compare and analyses lists, tagged. Why: CycleGAN is comparison-only (TRD 6C). Cost: one condition.
- R19: `GET /api/fields` keeps answering a JSON array (old `app.js`) with `page`/`limit` (default 100) and the total in `X-Total-Count`. Why: pagination without breaking the old screens before M5. Cost: M5 reads a header.
- R20: Admin's `GET /api/fields` lists only the admin's own fields; farmers' fields via `GET /api/admin/users/{id}/fields` or `GET /api/fields/{id}`, both audited. Why: the old unaudited "admin sees all" broke the audit rule. Cost: no admin-wide field map.
- R21: Field hierarchy may be deeper than Lahan -> Petak (split children of a Petak); parent must be an own live field, no cycles; a Lahan's summary aggregates its live leaf descendants (same `is_leaf` rule as the views). Cost: M5 shows nested Petak.
- R22: Split creates two new children `"<name> A"`/`"<name> B"` of the split field, which stays as their parent; images and analyses stay on the original. Why: BSD 2.2 "parent_field_id also set when a plot is created by splitting", no history lost. Cost: the original stays visible as a Lahan.
- R23: Import is partial-success (good features created, bad ones listed); MultiPolygon with more than one part is a per-feature error; `make_valid` stands in for `ST_MakeValid` (same GEOS); vertices must lie in lon 90..145, lat -12..7; limits 10 MiB file, 500 features, 50 MiB unzipped; KMZ not supported. Cost if wrong: a farmer splits a multi-part file in QGIS first.
- R24: Zipped SHP is read by a hand-written stdlib reader (polygon types 5/15/25, `.dbf` names, `.prj` via pyproj); no pyshp/fiona. Why: no new dependency allowed when avoidable. Cost: unusual files (multipatch, odd DBF encodings) fail with `import_invalid`; `pyshp` would fix that but needs Devan's OK.
- R25: CSV export uses `;`, decimal comma, UTF-8 BOM, `DD MMM YYYY` dates, formula-prefix escaping. Why: Indonesian-locale Excel opens it directly. Cost: scripts must parse `;` and commas.
- R26: Pen Tool zones no longer copy imagery or record a fake analysis; stats come from the field's latest georeferenced analysis raster (`stats_analysis_id`) and refresh on the owner's GET when the latest changes; `create_petak: true` still spawns a child field (old `derived_field_id`), which gets its own numbers by `POST /api/orthomosaic/{id}/clip/{field_id}`. Removes `crop_tif_to_polygon`, `_new_mosaic`, `save_analysis` (M3 parked item). Cost: a new Petak shows no NDVI until its clip analysis runs.
- R27: Drift takes analysis ids `from`/`to` (default: two newest non-CycleGAN with a raster, R11 order), aligns rasters on the first one's grid when both are georeferenced, else falls back to resize with `aligned: false` and a warning; classes from the `to` analysis's scheme. `GET /api/synthetic-ndvi/drift/{id}` and `DELETE /api/synthetic-ndvi/snapshots/{id}` are removed (old `app.js` drift view breaks until M5, as R8). Admin drift reads are now audited (M3 final-review M7). Cost: the old route must be re-added if M5 slips.
- R28: Bulk re-analyse re-queues the latest analysis's source (else the newest live image/RGB ortho of the field) as `synthetic_pix2pix` with the default model; real-NDVI sources, missing sources, other users' fields and sources already queued/running are skipped per field. Why: TRD 6C "queue new analyses with the current default model"; skipping also caps repeat clicks (M3 parked M2 queue abuse). Cost: one rule to change.
- R29: Alerts: `damaged_high` (latest `damaged_pct` > `damaged_pct_above`) and `damaged_increase` (rise in percentage points since the previous non-CycleGAN analysis > `damaged_pct_increase`), leaf fields only; the overview's attention count comes from this list, not from the view's `fields_flagged`. Why: one rule set (TRD 6A action hints, BSD 2.6). Cost: `fields_flagged` in the view stays unused.
- R30: Any user can create a group and becomes its leader; leaders add members by username; a field is shared only when its owner sets `farmer_group_id` (must be a member); leaving unshares it; the last leader cannot leave; summaries carry no geometry, photos or contacts; admin reads are audited. Why: BSD 2.1 "read-only group summary", UU PDP data minimisation. Cost: a group map needs geometry added later.
- R31: "% Sehat" = pct(`sangat_sehat`) + pct(`sehat`); dominant class = highest pct, tie -> first in `sort_order`. Cost: one function.
- R32: Dashboard class areas sum class ha from leaf fields that have ha; pct-only fields are counted in `pct_only_count`, never converted. Why: no invented hectares (ADR-005). This is also how the list-format `class_breakdown` (M3 R7) reaches the overviews: unpacked in `insight.aggregate`, so `v_user_overview`/`v_group_overview` need no change. Cost: totals look smaller when photos lack metadata.
- R33: `fields.py` and `subplots.py` move to `ApiError`; admin reads of a farmer's field write `admin_view` (entity `field`); field deletes write `field_delete`. Why: binding rules. Cost: none.
- R34: Migration 0003 is written by the implementer but applied (pytest on `sawahku_test`, then the dev DB) only after Devan's OK; until then M4.2+ tasks that depend on the new view column `ndvi_std` wait. Cost: M4 blocks at M4.1 Step 4 until Devan answers.

## Open question for Devan

- Q1 (R11, changes what "latest" means on every card and alert): a photo without a capture date currently ranks by the time its analysis was queued, so an undated photo of an old flight uploaded today replaces a dated newer one. **Proposed default: keep it** (undated = upload time; WhatsApp-forwarded photos are usually fresh). Alternative: an undated photo never replaces a dated latest. Which one?
