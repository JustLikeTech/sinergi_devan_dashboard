# Sawahku v1 Rebuild Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the existing sinergi_devan prototype into the Sawahku thesis website described in DocPrepWeb (PRD v1.1, TRD v0.4, BSD v0.4, IPD v0.4, AFD v1.1, DBD v0.2): FastAPI + PostgreSQL/PostGIS backend, database-backed Pix2Pix worker, and a responsive Bahasa Indonesia HTML/JS + Leaflet frontend that follows the 14-screen wireframe.

**Architecture:** One FastAPI modular monolith (package `backend/app/`) serves `/api` and the static frontend from the same origin. PostgreSQL 16 + PostGIS 3 holds all data and is also the job queue (`ndvi_analyses`, `FOR UPDATE SKIP LOCKED`); a separate worker process from the same codebase runs tiled Pix2Pix inference. Frontend stays plain HTML/CSS/vanilla JS (native ES modules, no build step), with self-hosted Leaflet.

**Tech Stack:** Python 3.13 (existing venv on E:), FastAPI, SQLAlchemy 2.0 + GeoAlchemy2, psycopg 3, Alembic, PyTorch CPU, rasterio, shapely, pyproj, Pillow, NumPy/SciPy, pytest; PostgreSQL 16 + PostGIS 3 (portable install on E:); HTML/CSS/JS + Leaflet 1.9 + Leaflet-Geoman; ESLint.

**Spec:** `D:\Claude Master\DocPrepWeb\` (PRD.txt, TRD.txt, BSD.txt, IPD.txt, AFD.txt, DBD.txt). Wireframe: `D:\Claude Master\sawahku-wireframes\index.html`. When this plan and the spec disagree, the spec wins; record the conflict in the milestone report.

## Global Constraints

- All UI text, menus, buttons, guides, errors and system messages in Bahasa Indonesia. API errors: `{"detail": "<pesan Indonesia>", "code": "<machine code>"}`.
- Uploaded drone JPEG/GeoTIFF bytes are stored unchanged: no compression, resizing or re-encoding in browser or server. Only avatars are re-encoded (WebP 400x400 and 96x96, EXIF stripped).
- Limits: 30 MB per JPEG, 1 GB per GeoTIFF, 50 files per batch, avatar 2 MB (JPG/PNG/WebP).
- Inference never starts before the whole file (whole batch, for batches) is uploaded and validated. API returns 202 + analysis id; frontend polls every 3-5 s.
- Tiled inference: 256x256 tiles, default overlap 32 px, never resize whole image to 256.
- Active class scheme `model_v4_5`: Sangat Sehat >= 0.60 `#1a9850`; Sehat 0.40-0.60 `#91cf60`; Kurang Sehat 0.20-0.40 `#fee08b`; Rusak 0.00-0.20 `#d73027` (is_damaged); Non Vegetasi < 0.00 `#8c8c8c` (not damaged). Ranges are [min, max); top class includes 1.0. Inactive comparison scheme `thesis_4`: 0.66 / 0.33 / 0.
- Models: Pix2Pix V4 (default, 5 kelas) and Pix2Pix V3 ("Pix2Pix V3 · 4 kelas") selectable; CycleGAN comparison only, not selectable.
- Auth: farmers (`petani`, `kelompok_tani`) log in with username + password only. `mitra_industri`: email + password, then 6-digit WhatsApp code (5 min TTL, 5 tries, resend after 60 s, max 5 sends/hour/user, 20/hour/IP, email fallback, 30-day trusted device). WhatsApp provider behind a `MessageSender` interface; v1 ships a console sender and a stub.
- Codes stored as HMAC-SHA-256 hashes; constant-time compare; codes and full phone numbers never logged. Lockout: 5 failures / 15 min -> 5 min lock. Login/register: 10 per minute per IP. Uploads: 30 per hour per user (a batch counts once).
- Register: username `^[a-z0-9._]{3,20}$`; phone normalised to E.164 `^\+62[0-9]{8,13}$` from `08...` or `+62...`; password min 8 chars with upper, lower, digit, symbol and not in a common-password list; no confirm field; 21+ checkbox required (`age_confirmed_at`); `role` in the request is ignored (always `user`); consent rows `terms_of_use` and `privacy_notice` with version, time, IP.
- Session: JWT (secret from `.env`, max 8 h) in HttpOnly, Secure, SameSite=Lax cookie; JWT carries `password_changed_at`, older tokens rejected.
- `user_type` and `ui_mode` grant no permissions. Admin is read-only on farmers' fields/photos and every such view is audited. `audit_logs` is append-only.
- Upload copy: "Foto disimpan utuh tanpa kompresi." and "Bila sinyal putus, tekan Coba Lagi." (no resumable upload in v1).
- Responsive at 360 / 768 / 1024 / 1280 px; no horizontal scroll at 360 px or at 150% text size. Touch targets 44x44 px on primary controls. WCAG 2.2 AA. Body text min 16 px in Amateur mode; sizes in rem.
- Dates shown as `DD MMM YYYY, HH.mm WIB`; decimals with comma (`1,25 ha`, `78,4%`); stored as TIMESTAMPTZ UTC.
- JS budget <= 200 KB gzipped per page excluding Leaflet. No analytics/marketing script loads before cookie consent.
- Install nothing on C:. Pip cache and all tools on E:. Ask Devan before each install, migration or server start.

## Review Focus

1. A JPEG forwarded through WhatsApp (EXIF/GPS stripped) must still produce synthetic NDVI and % per class with `completed_pct_only` and an Indonesian warning, never a failed upload. Test: `test_stripped_jpeg_gives_pct_only` (M3).
2. A Mitra Industri trusted-device cookie revoked by a password change must trigger the code step again. Test: `test_trusted_device_revoked_after_password_change` (M2).
3. Duplicate upload of the same file by the same user (same sha256) returns the existing image, not a 500 from the unique index. Test: `test_duplicate_upload_returns_existing` (M3).
4. GeoTIFF nodata borders never count in any class, %, or ha. Test: `test_nodata_excluded_from_breakdown` (M3).
5. A worker that crashes mid-job leaves a row in `running`; on restart, jobs in `running` > 15 min become `failed` with retry available. Test: `test_stale_running_jobs_marked_failed` (M3).

---

## Milestones

Each milestone ends with: all tests green, a commit series on branch `rebuild-v1`, a push to `origin rebuild-v1` (after Devan's OK), and a short report to Devan. M2-M6 each get their own detailed plan file at the start of the milestone, written from this outline, so names match what M0-M1 actually built.

| # | Milestone | Delivers | Spec |
|---|---|---|---|
| M0 | Stabilise repo | branch, clean tree, config via `.env`, secret out of code, admin self-registration blocked, pinned deps, README back | IPD Phase 0, TRD 8 |
| M1 | Database foundation | local PostgreSQL 16 + PostGIS on E:, `backend/app/` package, full BSD v0.4 schema as SQLAlchemy models + one Alembic migration, dashboard views, `seed` / `create-admin` CLI, pytest against a test DB, old screens running on PostgreSQL | IPD Phase 1, BSD 2-4, 8, 9 |
| M2 | Accounts, profile, legal (API) | register (farmer / mitra), one-step and two-step login, code service + `MessageSender` (console, WhatsApp stub, SMTP), trusted devices, lockout, rate limits, password reset incl. admin-assisted, `/api/me` profile + avatar + preferences + export, cookie consent API, admin API, audit log | TRD 6B, 8; BSD 5 |
| M3 | Imaging and analysis pipeline | single + batch upload (magic bytes, limits, sha256 dedupe), EXIF/GPS/XMP parse, GPS auto-link, shared `processing` module (tiled V4/V3 inference, nodata mask, classify, area for 5 sources, overlay PNG <= 2048 px, optional NDVI GeoTIFF), worker with SKIP LOCKED + heartbeat + stale-job recovery, analyses API incl. threshold recompute and retry, orthomosaic upload/clip port | TRD 4-7; BSD 2.3-2.5 |
| M4 | Fields and insight dashboard (API) | Lahan/Petak CRUD with parent_field_id, subplots, split by line, GeoJSON/KML/zipped-SHP import, CSV/GeoJSON export, bulk re-analyse, timeseries, compare, drift, dashboard overview/map/alerts, farmer groups | TRD 6A, 6C; BSD 2.2, 2.7, 5 |
| M5 | Frontend | tokens + components + a11y preferences; public + legal pages, cookie banner/modal; Masuk, Verifikasi Kode, Registrasi Akun with guide; app shell (sidebar / drawer, mode toggle); Dasbor; Lahan & Petak Amatir/Profesional; Unggah Foto Drone Amatir/Profesional; Hasil Analisis (map, threshold bar, % / ha, fallback); Riwayat; Kelompok Tani; Profil & Pengaturan; Admin. Delivered as M5a (shell, public, legal, auth, profil), M5b (dasbor, lahan, unggah, analisis, riwayat, kelompok), M5c (admin) | PRD FR-001..018; AFD; DBD; wireframe |
| M6 | Hardening and hand-over | security headers + CSP, CORS same-origin, pip-audit/ruff/ESLint clean, GitHub Actions CI with PostGIS service, browser checks at 360/768/1280, axe + Lighthouse, `docs/traceability.md`, runbook, ADRs, `deploy/` (Dockerfile, docker-compose caddy/app/worker/db, Caddyfile, deploy.sh) written but not run (no VM yet) | TRD 9-12; IPD 4-5, 10 |

Not in v1 (spec "Later" list): resumable upload, mosaicking (toggle shown disabled "segera hadir"), Google sign-in, notifications, CSV/PDF reports beyond plot export, DNG, real WhatsApp provider (stub until Devan picks one), VM deployment.

## Target File Structure

```
backend/
  app/
    __init__.py
    config.py            # Settings (pydantic-settings) from .env
    db.py                # engine, SessionLocal, get_db
    main.py              # FastAPI app, routers, StaticFiles, middleware
    cli.py               # python -m app.cli seed | create-admin | load-samples
    models/              # accounts.py, fields.py, imagery.py, analysis.py, settings.py
    migrations/          # Alembic env + versions
    api/                 # one router per BSD 5 group (M2-M4)
    services/            # otp.py, messaging.py, audit.py, ratelimit.py (M2)
    processing/          # inference.py, tiling.py, classify.py, area.py, metadata.py (M3)
    worker.py            # M3
  tests/
    conftest.py          # test DB, TestClient, factories
  alembic.ini
  requirements.txt
  .env.example
frontend/                # rebuilt in M5; old app.js kept until replaced
deploy/                  # M6
docs/                    # plans, adr/, traceability.md, runbook.md
scripts/                 # pg-start.ps1, pg-stop.ps1
```

Old modules (`backend/main.py`, `models.py`, `database.py`, `routers/`, `schemas/`, `utils/`, `ndvi_inference.py`, `cyclegan_inference.py`, `drift_detection.py`) move into `app/` when their milestone reaches them and are deleted once ported. The two generator classes in `ndvi_inference.py` move unchanged into `app/processing/inference.py`.

---

## M0: Stabilise repo

### Task M0.1: Branch and clean tree

**Files:**
- Delete: `backend/bool`, `backend/cd`, `backend/del`, `backend/dict`, `backend/py`, `backend/python`, `backend/str` (zero-byte), `backend/auth.py` (duplicate of `routers/auth.py`), `~/` folder in repo root (stray caveman download copy; untracked and ignored)
- Restore: `README.md` (`git checkout -- README.md`)
- Rename: `backend/routers/init.py` -> `backend/routers/__init__.py`

- [ ] **Step 1:** `git switch -c rebuild-v1`
- [ ] **Step 2:** Delete/restore/rename as above.
- [ ] **Step 3:** Start old app from `backend`: `venv\Scripts\python.exe -m uvicorn main:app`; `GET /api/health` returns `{"status":"ok", ...}`. Stop it.
- [ ] **Step 4:** Commit `chore: remove junk files, restore README, fix routers package name`.

### Task M0.2: Config from .env, secret out of code, block admin self-register

**Files:**
- Create: `backend/app/__init__.py`, `backend/app/config.py`, `backend/.env.example`
- Modify: `backend/utils/security.py:19` (secret from settings), `backend/routers/auth.py:112` (always `role="user"`), `backend/README.md` (remove sample JWT/password), `.gitignore` (add `backend/.env`)
- Test: `backend/tests/test_config.py`, `backend/tests/test_register_role.py`

**Interfaces:**
- Produces: `app.config.Settings` with `database_url: str`, `jwt_secret: str`, `jwt_ttl_hours: int = 8`, `otp_hmac_key: str`, `upload_dir: Path`, `pix2pix_v4_checkpoint: Path`, `pix2pix_v3_checkpoint: Path`, `cyclegan_checkpoint: Path`, `max_upload_mb: int = 30`, `max_geotiff_mb: int = 1024`, `allowed_origins: list[str] = []`, `smtp_host/smtp_port/smtp_user/smtp_password/smtp_from: str | None`, `whatsapp_provider: Literal["console","stub"] = "console"`, `whatsapp_api_token: str | None`, `whatsapp_sender_id: str | None`, `otp_ttl_seconds: int = 300`, `otp_resend_seconds: int = 60`, `trusted_device_days: int = 30`, `env: Literal["dev","test","prod"] = "dev"`. `app.config.get_settings() -> Settings` (lru_cached). No defaults for `database_url`, `jwt_secret`, `otp_hmac_key`.

- [ ] **Step 1: Failing tests**

```python
def test_settings_require_jwt_secret(monkeypatch):
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)

def test_register_ignores_role_admin(client):
    r = client.post("/api/auth/register", json={"username": "budi", "password": "Rahasia#123",
                                                "full_name": "Budi", "role": "admin"})
    assert r.status_code == 201 and r.json()["role"] == "user"
```

- [ ] **Step 2:** `pytest backend/tests -v`: both FAIL.
- [ ] **Step 3:** Implement `Settings` (`env_file=".env"`); point `security.py` at it; force `role="user"`.
- [ ] **Step 4:** PASS. Generate random `JWT_SECRET` and `OTP_HMAC_KEY` into local `backend/.env` (ignored).
- [ ] **Step 5:** Commit `fix: load JWT secret from .env and block admin self-registration`.

### Task M0.3: Dependencies pinned to what runs

**Files:** Modify `backend/requirements.txt`; Create `backend/requirements-dev.txt`

- [ ] **Step 1:** Pin `torch==2.13.0`, `torchvision==0.28.0` (what the venv runs) and the other direct deps to their installed versions; drop `passlib` if only `bcrypt` is used.
- [ ] **Step 2:** Install (with `PIP_CACHE_DIR=E:\pip-cache`): `alembic`, `psycopg[binary]`, `geoalchemy2`, `pyproj`, `slowapi`; dev: `pytest`, `httpx`, `ruff`, `pip-audit`.
- [ ] **Step 3:** `pip check` prints `No broken requirements found.`
- [ ] **Step 4:** Commit `build: pin dependencies to the working venv and add database libs`.

**M0 exit:** old app still starts; `pytest` green; `git grep -n "sawah-monitoring-dev-secret"` empty.

---

## M1: Database foundation

### Task M1.1: Local PostgreSQL 16 + PostGIS on E:

No Docker on this PC and C: has ~3 GB free, so use the official portable builds (no service, no installer, nothing on C:).

- [ ] **Step 1:** Download EnterpriseDB `postgresql-16.x-windows-x64-binaries.zip` (~300 MB) and OSGeo `postgis-bundle-pg16-3.5.x x64.zip` (~60 MB, `download.osgeo.org/postgis/windows/pg16/`) to `E:\tools\`; verify published checksums.
- [ ] **Step 2:** Extract to `E:\tools\pgsql16`; copy the PostGIS bundle into it.
- [ ] **Step 3:** `initdb -D E:\pgdata\sawahku -U postgres -E UTF8 --locale=C -A scram-sha-256 --pwfile=<temp>`; `pg_ctl -D E:\pgdata\sawahku -l E:\pgdata\log.txt start` (port 5432, localhost only).
- [ ] **Step 4:** Roles `sawahku_owner` (migrations) and `sawahku_app` (runtime); databases `sawahku` and `sawahku_test`. `SELECT postgis_full_version();` reports PostGIS 3.5.
- [ ] **Step 5:** Add `scripts/pg-start.ps1`, `scripts/pg-stop.ps1`, README section. Commit `chore: add local PostgreSQL start/stop scripts`.

### Task M1.2: SQLAlchemy models for BSD v0.4

**Files:**
- Create: `backend/app/db.py`; `backend/app/models/__init__.py`, `accounts.py` (users, consents, cookie_consents, auth_codes, trusted_devices, audit_logs, notifications, farmer_groups, farmer_group_members), `fields.py` (fields, subplots), `imagery.py` (images, upload_batches, orthomosaics, camera_profiles), `analysis.py` (model_versions, health_class_schemes, health_classes, ndvi_analyses), `settings.py` (app_settings)
- Test: `backend/tests/test_models.py`, `backend/tests/conftest.py`

**Interfaces:**
- Produces: `app.db.Base`, `engine`, `SessionLocal`, `get_db() -> Iterator[Session]`; models `User`, `Consent`, `CookieConsent`, `AuthCode`, `TrustedDevice`, `AuditLog`, `Notification`, `FarmerGroup`, `FarmerGroupMember`, `Field`, `SubPlot`, `Image`, `UploadBatch`, `OrthoMosaic`, `CameraProfile`, `ModelVersion`, `HealthClassScheme`, `HealthClass`, `NdviAnalysis`, `AppSetting`. Columns, types, CHECKs and indexes exactly as BSD section 2 and its section 4 DDL, including `model_versions.is_selectable/scheme_id/supported_tile_sizes INT[]`, `fields.import_source`, `images.batch_id`, `ndvi_analyses.batch_id/tile_size_px/ndvi_geotiff_path`.
- conftest: `db` fixture = session on `sawahku_test` wrapped in a rolled-back transaction; `user` and `scheme` factories.

- [ ] **Step 1: Failing tests**

```python
def test_mitra_requires_company_email_phone(db):
    db.add(User(username="pt.maju", user_type="mitra_industri", full_name="A",
                password_hash="x", age_confirmed_at=now()))
    with pytest.raises(IntegrityError):
        db.flush()

def test_field_area_computed_from_boundary(db, user):
    f = Field(owner_id=user.id, name="Petak A", boundary=
        "SRID=4326;POLYGON((113.6 -8.3,113.601 -8.3,113.601 -8.301,113.6 -8.301,113.6 -8.3))")
    db.add(f); db.flush(); db.refresh(f)
    assert 1.20 < float(f.area_ha_polygon) < 1.25   # ~110 m x 110 m at -8.3 deg

def test_analysis_needs_exactly_one_source(db, user, scheme): ...  # both image_id and orthomosaic_id -> IntegrityError
def test_only_one_active_scheme(db): ...                            # second is_active=True -> IntegrityError
def test_username_rule(db): ...                                     # "Budi!" -> IntegrityError
```

- [ ] **Step 2:** FAIL (no models).
- [ ] **Step 3:** Implement. `area_ha_polygon` as `Computed("ST_Area(boundary::geography)/10000.0")`; if PostGIS rejects it, use the BEFORE INSERT/UPDATE trigger the BSD note allows.
- [ ] **Step 4:** PASS. Commit `feat(db): SQLAlchemy models for BSD v0.4 schema`.

### Task M1.3: Alembic migration and dashboard views

**Files:** Create `backend/alembic.ini`, `backend/app/migrations/env.py`, `backend/app/migrations/versions/0001_initial.py`; Test `backend/tests/test_migrations.py`

**Interfaces:** Produces extensions `citext`, `postgis`; views `v_field_latest`, `v_field_timeseries`, `v_user_overview`, `v_group_overview` (BSD 2.7); FK `fk_fields_latest_analysis`; grants: `sawahku_app` gets SELECT/INSERT/UPDATE/DELETE on app tables, SELECT/INSERT only on `audit_logs`.

- [ ] **Step 1: Failing tests:** `test_upgrade_downgrade_upgrade` (empty `sawahku_test`: `upgrade head`, `downgrade base`, `upgrade head` succeed; `SELECT * FROM v_user_overview` runs); `test_app_role_cannot_update_audit_logs` (as `sawahku_app`, UPDATE raises `InsufficientPrivilege`).
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Autogenerate from models, then hand-add extensions, partial unique indexes, views, the late FK, grants.
- [ ] **Step 4:** PASS. Commit `feat(db): initial Alembic migration with dashboard views`.

### Task M1.4: Seed and admin CLI

**Files:** Create `backend/app/cli.py`; Test `backend/tests/test_cli.py`

**Interfaces:** Produces `python -m app.cli seed` (idempotent), `python -m app.cli create-admin` (env `ADMIN_USERNAME`, `ADMIN_EMAIL`, `ADMIN_PHONE`, `ADMIN_PASSWORD`; email/phone marked verified; `role='admin'`, `status='active'`), `python -m app.cli load-samples <folder>` (stub in M1, implemented in M3).

- [ ] **Step 1: Failing tests:** after `seed` twice: exactly 2 schemes; `model_v4_5` active with 5 classes and the bounds/colours of Global Constraints, `rusak.is_damaged` true; `model_versions` has `pix2pix_v4` (default, selectable, scheme `model_v4_5`, input 256, overlap 32, tile sizes `{256}`), `pix2pix_v3` (selectable, scheme `thesis_4`, display "Pix2Pix V3 · 4 kelas"), `cyclegan_v2_2` (not selectable); `camera_profiles` has DJI Phantom 3 Standard (6.17 x 4.55 mm, 3.61 mm, 4000 x 3000) and DJI Mavic 3M RGB (17.3 x 13.0 mm, 12.29 mm, 5280 x 3956); `app_settings` has every key listed in BSD 2.6.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Implement. Before writing the seed, load `checkpoints/best_G.pth` and `checkpoints/best_model.pth`, report which architecture each matches, and confirm with Devan which is V4 and which is V3; record each SHA-256.
- [ ] **Step 4:** PASS. Commit `feat: seed reference data and create-admin command`.

### Task M1.5: Run the existing API on PostgreSQL

**Files:** Move `backend/main.py` -> `backend/app/main.py` (drop `create_all` and the `PRAGMA`/`ALTER TABLE` block); routers/schemas -> `backend/app/api/` on the new models; delete `backend/database.py`, `backend/models.py`. Test: `backend/tests/test_smoke.py`.

- [ ] **Step 1: Failing smoke tests** (TestClient): `/api/health` returns `{"status":"ok","db":"ok"}`; register + login; create field with boundary; list fields; upload a sample JPEG from `citra_database/D` (inline analysis kept until M3); list images.
- [ ] **Step 2:** FAIL.
- [ ] **Step 3:** Port. Field area and GPS auto-link use PostGIS (`ST_Area`, `ST_Contains`). App serves `frontend/` via `StaticFiles` (same origin).
- [ ] **Step 4:** PASS. Manual browser check of the old screens on PostgreSQL: login, map, draw field, upload.
- [ ] **Step 5:** Commit `refactor: run existing API on PostgreSQL/PostGIS`.

**M1 exit:** fresh clone + `.env` + `alembic upgrade head` + `seed` + `create-admin` gives a working site on PostgreSQL; `pytest` green.
