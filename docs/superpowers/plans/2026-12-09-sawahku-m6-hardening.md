# Sawahku M6: Hardening and Hand-over Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the finished Sawahku v1 safe to put on a server and hand over: security headers and a strict CSP, same-origin CORS with an Origin check, every parked M2-M5 security and correctness item closed with a test, retention and anonymisation housekeeping, ruff/ESLint/pip-audit clean, a GitHub Actions CI with a PostGIS service, browser/axe/Lighthouse checks, `docs/traceability.md`, a runbook, ADRs, and a `deploy/` folder (Dockerfile, compose with caddy/app/worker/db, Caddyfile, deploy.sh) that is written and tested on paper but never run.

**Architecture:** No new subsystem. HTTP hardening is three small middlewares in `backend/app/middleware.py` (security headers + static `Cache-Control`, Origin check, body size limit) plus a 500 catch in the existing `RequestIdMiddleware`. Parked items are fixed in the module that owns them, each with a pytest or `node:test` case. Public header/footer duplication is solved by one stdlib script that copies two partials into the static pages (no runtime templating). Deployment is four Docker Compose services behind Caddy; CI and the database container share one role/database init script.

**Tech Stack:** Python 3.13 venv on E: (FastAPI, SQLAlchemy, pytest, ruff 0.17.6 and pip-audit 2.10.1 already pinned in `requirements-dev.txt` and installed), Node 24 (`node:test`, ESLint 9, already installed); new and only on Devan's OK: `axe-core` (frontend dev dependency); Lighthouse through the chrome-devtools browser tool if present, else the `lighthouse` dev dependency (Devan's OK). Docker, Caddy 2, `postgis/postgis:16-3.5` and GitHub Actions appear only in files that are written, not run locally.

**Spec:** `D:\Claude Master\DocPrepWeb\` TRD.txt sections 1-3 (architecture, stack, environments), 8 (security), 9 (performance), 10 (availability, backup), 11 (QA), 12 (coding standards), 13 (compliance), 14 (ADR-001..010); IPD.txt sections 4 (CI and deployment), 5 (quality gates), 7 (release and operations), 9 (acceptance criteria), 10 (traceability); BSD.txt section 6 (data protection, retention) and 7 (backup). Plans: master `docs/superpowers/plans/2026-12-08-sawahku-v1-rebuild.md` (M6 row, Global Constraints, Target File Structure), M5b `2026-12-09-sawahku-m5b-app-screens.md` (conventions), M5c `2026-12-09-sawahku-m5c-admin.md` (R99 leaves anonymisation to M6). Parked items: `.superpowers/sdd/*/progress.md` (lines mentioning M6) and `.superpowers/sdd/2026-12-08-sawahku-m5a-shell-auth/final-review.md` (Minors 10, 13). Spec wins over plan; record conflicts in the milestone report.

**Precondition:** M5b (through M5b.15) and M5c are complete and committed on `rebuild-v1`. Task M6.1 rewrites formatting across the whole backend, so no other milestone may have work in flight when it starts. Rulings in this plan are numbered H1..H14 (the M5c plan uses R-numbers up to R102).

## Global Constraints

- All earlier Global Constraints apply unchanged (Indonesian UI and API error copy `{"detail": "<pesan Indonesia>", "code": "<code>"}`, uploads stored byte-for-byte, limits 30 MB JPEG / 1 GB GeoTIFF / 50 files per batch, no `innerHTML` family, no third-party request from page HTML except map tiles, 360/768/1024/1280 responsive, WCAG 2.2 AA, JS budget <= 200 KB gzipped per page excluding Leaflet).
- Install nothing on C:. Every cache goes to E:: `pip-audit --cache-dir E:/tmp/pip-audit-cache`, `npm ... --cache E:/tmp/npm-cache`, ruff uses `.ruff_cache/` in the repo (gitignored). A new tool is a dev dependency in `backend/venv` or `frontend/node_modules` and **needs Devan's OK before installing**; so does any pin change that pip-audit forces.
- Ask Devan before starting PostgreSQL (`scripts/pg-start.ps1`), uvicorn or the worker, before any migration, and before any push. DB tests need PostgreSQL running; a task is not done until its DB tests have run (not skipped).
- Nothing is deployed, no VM is touched, no `docker` command is run. `deploy/` files are checked by pytest only.
- Never print, read aloud, copy or commit `backend/.env` or `deploy/.env` values. Tests and CI use the dummy values already in `tests/conftest.py` or literal throwaway CI passwords.
- Playwright is not installed: browser checks are done by the controller in its browser pane (M6.15), and CI runs no browser.
- Commands (prefix every shell command with `export TEMP=E:/tmp TMP=E:/tmp;`):
  - pytest: `cd backend && venv/Scripts/python -m pytest -q <files>`
  - ruff (from the repo root): `backend/venv/Scripts/ruff check backend/app backend/tests scripts` and `backend/venv/Scripts/ruff format --check backend/app backend/tests scripts`
  - node: `cd frontend && node --test`; lint: `cd frontend && node_modules/.bin/eslint .`
- Every commit message ends with a blank line and `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Conventional Commits (`fix(security): ...`, `chore(lint): ...`, `docs: ...`).
- Do not dispatch subagents from inside a task.

## Parallel waves

Tasks in one wave touch disjoint files and may run at the same time; a wave starts when the previous one is committed.

| Wave | Tasks | Note |
|---|---|---|
| 0 | M6.1 | alone: reformats every backend file |
| 1 | M6.2, M6.3, M6.4, M6.5, M6.6, M6.7, M6.8, M6.9, M6.10 | disjoint `Touches:` lines |
| 2 | M6.11, M6.12, M6.13 | M6.11 needs M6.6 (`cli.py`), M6.12 needs M6.1 and M6.10, M6.13 cites every task |
| 3 | M6.14 | alone: test session switched to `autoflush=False` may touch any app file |
| 4 | M6.15 | controller: gates, browser, axe, Lighthouse |

## Parked items map

| Parked item (source) | Task | Test |
|---|---|---|
| Existence oracle: analyses, batches, batch PATCH, images, orthomosaics, queue `_owned` return 403 to non-owners (M4 ledger P1, M5b.1) | M6.3 | `test_existence_oracle.py` |
| Batch `file_count` stays 0 while files exist (M5b.11) | M6.3 | `test_file_count_without_autoflush` |
| lat/lng range checks, LineString point shape (M4 P2, M4.3) | M6.4 | `test_coordinates.py` |
| Rate limits on drift, subplot, export, split (M4 F7) | M6.5 | `test_rate_limits.py` |
| CSV export formula escape after leading whitespace/newline (M4.5) | M6.5 | `test_export_csv_escapes_padded_formula` |
| `list_breakdown` per-row query (M4 P3) | M6.6 | `test_list_breakdown_queries_once_per_session` |
| `reference.py` imports from `app.cli` (M5b plan) | M6.6 | `test_api_never_imports_cli` |
| Duplicate group member add returns 500 (M4 F7) | M6.7 | `test_add_member_race_returns_409` |
| Sole group leader cannot leave or dissolve (M5b.13) | M6.7 | `test_leader_dissolves_group`, `groups-flow.test.js` |
| Forgot-password reveals account existence (M5a.8, auth.py:305-321) | M6.8 | `test_forgot_same_answer_for_every_identifier` |
| verify-code resend extends client TTL via `sent_at` (M5a Minor 13) | M6.8 | `preauth.test.js` `ttl counts from issued_at` |
| SMTP port 465 / TLS-only login (M2.3) | M6.8 | `test_smtp_465_uses_ssl` |
| Request body size limit (M4.4, M4 final) | M6.2 (app), M6.10 (Caddy) | `test_body_limit_*`, `test_caddy_body_limit` |
| CORS same-origin, `:5500` Live Server origins (M4.2, TRD 8) | M6.2 | `test_no_cors_by_default`, `test_cross_origin_post_rejected` |
| Strict CSP vs inline styles in `komponen.html` (M5a Minor 10) | M6.2 (CSP), M6.9 (styles) | `test_csp_*`, `test_no_inline_style_or_script` |
| Static files: ETag but no `Cache-Control` (M5b.4, M5b.6) | M6.2 | `test_static_assets_revalidate` |
| 500 responses lack `X-Request-ID` (M2.1) | M6.2 | `test_500_has_request_id` |
| Duplicated header/footer in public pages (M5a Minor 14, M5b.15) | M6.9 | `test_public_partials_in_sync` |
| Rate limiter keys on Caddy's IP behind the proxy (M2.1) | M6.10 | `test_app_trusts_proxy_headers` |
| `sawahku_app` role must exist before migrations (M1.3) | M6.10, M6.13 | `test_db_init_creates_roles` |
| Retention purges and account anonymisation (BSD 6; M2 plan; M5c R99) | M6.11 | `test_housekeeping.py` |
| README heading order (M0.2) | M6.13 | `test_docs.py` |
| Test session `autoflush=True` hides prod `autoflush=False` bugs (found while planning, root cause of `file_count`) | M6.14 | whole suite |

Parked minors **not** taken into M6 (non-security, no user-visible effect, or needing a migration): M2 issue_code wrapper signature, duplicate otp lookup, app/DB clock mixing, FOR UPDATE concurrency test, RecursionError/cookie_policy branch tests, export showing own full phone; M3 remove_quietly traceback, XMP attribute form, sync write in async save, cache lock, `weights_only=True`, feather/band/north-up tests, largest-remainder rounding, unclosed-file and numpy deprecation warnings, stale out_dir on retry, unexpected run_analysis error leaving `running` until stale recovery, orthomosaics `(owner_id, sha256)` and `already_queued` partial unique indexes (migrations), hotspots on reprojected grid, CLI friendly ApiError, `.jpeg` suffix; M4 negative `days_after_planting`, split sort tolerance, broad except, ZipFile central-dir allocation, `allow_nan=False`, load raster once per GET, `isnan` vs `isfinite`; M5a `404.html`/`index.html` reachable by file path, `test_password_forms_post` re-parse; Bearer header kept (TRD 8 allows Bearer with a strict CSP; tests use it). These are listed in the M6 report for Devan (open question 6).

## Review Focus

1. A page that worked in M5 silently breaks under the new CSP (a tile host, a `style` attribute, a blob/data image, Swagger UI). Expected: every main page renders with zero CSP violations in the console. Tests: `test_no_inline_style_or_script` (M6.9) and the console check on every page in M6.15 Step 4.
2. A Professional user uploads a 1 GB GeoTIFF through Caddy and the app: neither the proxy nor the app body limit rejects it, while a 3 MB JSON body is refused with 413. Tests: `test_body_limit_allows_max_geotiff_multipart` (M6.2), `test_caddy_body_limit` (M6.10).
3. Behind Caddy every user shares Caddy's IP, so one person's failed logins lock or rate-limit everyone. Expected: uvicorn trusts `X-Forwarded-For` from the compose network only. Test: `test_app_trusts_proxy_headers` (M6.10).
4. The Origin check refuses the site's own requests behind the proxy (Caddy keeps `Host`, scheme differs). Expected: `Origin: https://sawahku.example` with `Host: sawahku.example` passes. Test: `test_same_host_origin_allowed_behind_proxy` (M6.2).
5. A farmer with no WhatsApp or email uses Lupa kata sandi after the uniform answer: the page must still tell them to contact the admin or group leader, and a Mitra user must still reach the code form. Tests: `reset-flow.test.js` `maybe -> code form + admin hint` (M6.8).

---

### Task M6.1: Ruff config, lint and format clean; ESLint and pip-audit gates

**Touches:** `ruff.toml` (new, repo root), `.gitignore`, `.git-blame-ignore-revs` (new), every `backend/app/**/*.py` and `backend/tests/**/*.py` (mechanical), `backend/requirements*.txt` only if pip-audit forces a pin.

**Files:**
- Create: `ruff.toml`, `.git-blame-ignore-revs`
- Modify: `.gitignore` (add `.ruff_cache/`), backend Python files (fixes and formatting only)

**Interfaces:**
- Produces: `ruff.toml` at the repo root, used by M6.12 (CI) and every later task (`ruff check` and `ruff format --check` must stay clean on touched files).

Config (exact):

```toml
target-version = "py313"
line-length = 120
src = ["backend"]

[lint]
select = ["E", "F", "W", "I", "B", "UP"]
ignore = ["B008", "B905"]   # B008: FastAPI Depends() defaults; B905: zip(strict=) would change behaviour

[lint.per-file-ignores]
"backend/tests/**" = ["F811"]   # pytest fixtures imported and used as parameters
"backend/tests/conftest.py" = ["E402"]
```

- [ ] **Step 1: Baseline.** From the repo root: `backend/venv/Scripts/ruff check --statistics backend/app backend/tests` with the new `ruff.toml` (planning run: about 480 findings, 147 auto-fixable; the project file replaces the user-level ruff config that selects PL/RUF rules).
- [ ] **Step 2: Fix.** `ruff check --fix` (safe fixes only), then by hand: B904 `raise ... from e` (or `from None` where the cause must not leak), E501 long strings split, E741/E702/B007/F841. Never change behaviour; a line that cannot be fixed without behaviour change gets `# noqa: <code>` with a one-line reason.
- [ ] **Step 3: Gates.** pytest full suite, `ruff check` clean. Commit `chore(lint): ruff config and lint fixes`.
- [ ] **Step 4: Format.** `ruff format backend/app backend/tests`; pytest full suite; commit `style: ruff format`; put that commit's full hash in `.git-blame-ignore-revs` with the comment `# ruff format (M6.1)`; commit.
- [ ] **Step 5: ESLint.** `cd frontend && node_modules/.bin/eslint .` exits 0 (clean at planning time); fix anything new.
- [ ] **Step 6: pip-audit.** `backend/venv/Scripts/pip-audit --cache-dir E:/tmp/pip-audit-cache --desc` (audits the installed venv; no install). Record every finding in the task report. High/Critical: propose the fixed pin to the controller; changing a pin and reinstalling **needs Devan's OK**. A finding with no fix gets a written reason in `docs/adr/0011-security-headers-and-origin.md` (M6.13 creates the file; pass the text in the report).

---

### Task M6.2: HTTP hardening: security headers, CSP, static revalidation, same-origin CORS, Origin check, body limit, request id on 500

**Touches:** `backend/app/main.py`, `backend/app/middleware.py`, `backend/.env.example`, `backend/tests/test_security_headers.py` (new).

**Files:**
- Modify: `backend/app/middleware.py`, `backend/app/main.py`, `backend/.env.example` (`ALLOWED_ORIGINS=[]`)
- Test: `backend/tests/test_security_headers.py`

**Interfaces:**
- Produces (in `app/middleware.py`): `TILE_ORIGINS: tuple[str, ...]`, `CSP: str`, `DOCS_CSP: str`, `class SecurityHeadersMiddleware`, `class OriginCheckMiddleware(allowed_origins: list[str])`, `class BodySizeLimitMiddleware(json_limit: int, multipart_limit: int)`; `RequestIdMiddleware` also turns an unhandled exception into the standard 500 body. M6.13 documents these values in ADR-011 and the runbook.

Exact values:

```python
TILE_ORIGINS = ("https://server.arcgisonline.com", "https://tile.openstreetmap.org")
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; "
       "img-src 'self' data: blob: " + " ".join(TILE_ORIGINS) + "; connect-src 'self'; font-src 'self'; "
       "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'")
DOCS_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
            "style-src 'self' https://cdn.jsdelivr.net; img-src 'self' data: https://fastapi.tiangolo.com; "
            "frame-ancestors 'none'")   # only for /docs and /redoc (Swagger/ReDoc pages from FastAPI)
```

Headers on every response: `Content-Security-Policy` (`DOCS_CSP` when the path starts with `/docs` or `/redoc`, else `CSP`), `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin` (OSM tiles need a Referer origin), `X-Frame-Options: DENY`, `Permissions-Policy: geolocation=(self), camera=(), microphone=(), payment=(), usb=()` (GPS walk needs geolocation), `Cross-Origin-Opener-Policy: same-origin`. A non-`/api` response with no `Cache-Control` gets `Cache-Control: no-cache` (ETag revalidation, H3). HSTS is set by Caddy only (M6.10), because local runs are plain HTTP.

Origin check: `POST/PUT/PATCH/DELETE` on `/api/...` with an `Origin` header whose `urlsplit(origin).netloc` differs from the request `Host` header and that is not in `settings.allowed_origins` -> 403 `{"detail": "Permintaan dari situs lain ditolak", "code": "bad_origin"}`. No `Origin` header passes (non-browser clients, same-origin GET). `Origin: null` is refused.

Body limit: `Content-Length` above the limit -> 413 `{"detail": "Ukuran permintaan terlalu besar", "code": "payload_too_large"}` before the body is read. `multipart/form-data`: `(settings.max_geotiff_mb + 1) * 1024 * 1024`; anything else: `2 * 1024 * 1024` (H4). Requests without `Content-Length` (chunked) are bounded by Caddy.

CORS (H1): drop the `:5500` Live Server origins (the old frontend is gone since M5b); add `CORSMiddleware` only when `settings.allowed_origins` is non-empty. Middleware order: `RequestIdMiddleware` is added last (outermost), so 413/403/500 answers carry `X-Request-ID`.

- [ ] **Step 1: Write the failing tests** in `test_security_headers.py` (use `client`; for the 500 test `TestClient(app, raise_server_exceptions=False)` and `monkeypatch.setattr(app.main, "_worker_state", boom)`):

```python
def test_csp_on_pages(client):            # GET / and GET /auth/login
    assert r.headers["Content-Security-Policy"] == CSP and "'unsafe-inline'" not in CSP
def test_docs_get_docs_csp(client):       # GET /docs -> DOCS_CSP
def test_security_headers_on_api(client): # GET /api/health: nosniff, Referrer-Policy, X-Frame-Options DENY,
                                          # "geolocation=(self)" in Permissions-Policy, COOP same-origin
def test_static_assets_revalidate(client):# GET /css/base.css and /js/boot.js: Cache-Control == "no-cache", ETag present
def test_page_cache_control_kept(client): # /app/* stays no-store (pages.py), public page stays no-cache
def test_no_cors_by_default(client):      # OPTIONS /api/auth/login, Origin https://evil.example,
                                          # Access-Control-Request-Method POST -> no Access-Control-Allow-Origin
def test_cross_origin_post_rejected(client):   # POST /api/auth/login Origin https://evil.example -> 403 bad_origin
def test_null_origin_rejected(client):         # Origin: null -> 403 bad_origin
def test_same_origin_post_allowed(client):     # Origin http://testserver -> status != 403
def test_same_host_origin_allowed_behind_proxy(client):  # headers Host: sawahku.example, Origin https://sawahku.example
def test_no_origin_allowed(client):            # no Origin header -> status != 403
def test_body_limit_json(client):              # POST /api/auth/login, content=b"{" + b" " * (2*1024*1024) + b"}" -> 413 payload_too_large
def test_body_limit_allows_max_geotiff_multipart(client):  # headers Content-Type multipart/form-data; boundary=x,
    # Content-Length str(1024*1024*1024 + 65536), tiny body -> status != 413 (the route then fails on the body, not the limit)
def test_500_has_request_id():                 # 500, body {"detail": "Terjadi kesalahan pada server", "code": "server_error"},
                                               # X-Request-ID present
```

- [ ] **Step 2: Run** `pytest tests/test_security_headers.py -q`. Expected: FAIL (missing headers, 200 on cross-origin POST, no 413).
- [ ] **Step 3: Implement** the three middlewares and the 500 catch in `app/middleware.py` (pure-ASGI or `BaseHTTPMiddleware`, as `RequestIdMiddleware` does today; the 500 catch logs the traceback with the request id via `logging.getLogger("app")`), wire them in `main.py`, set `ALLOWED_ORIGINS=[]` in `.env.example`.
- [ ] **Step 4: Run** the new file, then the full suite (existing tests post without `Origin`, so they keep passing). Expected: PASS. `ruff check`/`format --check` clean.
- [ ] **Step 5: Commit** `fix(security): security headers, CSP, origin check, body limit` (Co-Authored-By line).

---

### Task M6.3: Existence oracle (404 for non-owners) and batch file count

**Touches:** `backend/app/api/analyses.py`, `backend/app/api/batches.py`, `backend/app/api/images.py`, `backend/app/api/orthomosaic.py`, `backend/app/services/analyses.py`, `backend/tests/test_existence_oracle.py` (new), `backend/tests/test_analyses.py`, `backend/tests/test_batches.py`, `backend/tests/test_images.py`, `backend/tests/test_orthomosaic.py`, `backend/tests/test_pipeline.py`.

**Interfaces:**
- Consumes: the rule already in `app/api/fields.py:get_owned_field` (H2): missing **or** someone else's row -> 404 with the same detail and code `not_found`; admin reading another user's row -> allowed and audited; admin writing -> 403 `forbidden`.
- Produces: `_analysis_for`, `_batch_for`, `_image_for`, `_mosaic_for` and `services.analyses._owned` follow that rule. Signatures unchanged.

- [ ] **Step 1: Write the failing tests** in `test_existence_oracle.py` (two farmers `budi`, `sari`; one admin; one row of each kind owned by `budi`). Parametrise over: `GET /api/analyses/{id}`, `PATCH /api/analyses/{id}/thresholds`, `GET /api/batches/{id}`, `PATCH /api/batches/{id}`, `POST /api/batches/{id}/files`, `POST /api/batches/{id}/start`, `GET /api/images/{id}`, `GET /api/images/{id}/file`, the orthomosaic detail/preview routes, and the queue route that calls `_owned` (`POST /api/analyses` with `budi`'s `image_id`).

```python
def test_non_owner_gets_same_404_as_missing(client, ...):
    other = client.request(method, url_for(budi_row), headers=sari_auth, ...)
    missing = client.request(method, url_for(999999), headers=sari_auth, ...)
    assert other.status_code == missing.status_code == 404
    assert other.json() == missing.json()          # same detail and code "not_found"
def test_admin_write_still_403(client, ...):        # admin PATCH thresholds / PATCH batch on budi's rows -> 403 forbidden
def test_admin_read_audited(client, db, ...):       # admin GET analysis -> 200 and one audit_logs row "admin_view"
def test_file_count_without_autoflush(client, db, auth):
    db.autoflush = False                            # app.db.SessionLocal uses autoflush=False
    # create batch, add one JPEG -> GET batch: file_count == 1 and len(files) == 1
```

- [ ] **Step 2: Run** the new file. Expected: FAIL (403 for non-owners; `file_count == 0`).
- [ ] **Step 3: Implement.** In each helper, a non-admin non-owner raises the helper's own 404 `not_found`; `_owned` raises 404 for non-admins and keeps 403 for admins (they may read, never queue). `_recount` starts with `db.flush()` (root cause: `SessionLocal(autoflush=False)` and the count query ran before `img.batch_id` was flushed).
- [ ] **Step 4: Update** existing assertions that expected 403 for a non-owner farmer in the five listed test files (grep `403`); admin-write 403 assertions stay. Run them plus the new file. Expected: PASS. Frontend needs no change (`stateForError` already maps 404 to "Data tidak ditemukan").
- [ ] **Step 5: Commit** `fix(security): 404 for other users' analyses, batches, images, mosaics; batch file count`.

---

### Task M6.4: Coordinate validation

**Touches:** `backend/app/schemas/field.py`, `backend/tests/test_coordinates.py` (new).

**Interfaces:**
- Produces: `Point` (one `[lat, lng]`, used by `FieldCreate.coords`, `FieldUpdate.coords`, `SubPlotCreate.coords`) rejects `lat` outside -90..90 and `lng` outside -180..180; `LineStringIn.coordinates: list[LngLat]` where `LngLat` is exactly two finite floats `[lng, lat]` (GeoJSON order) with the same ranges. Message (422 `validation_error`, field error detail): "Koordinat di luar jangkauan: lintang -90 sampai 90, bujur -180 sampai 180."

- [ ] **Step 1: Write the failing tests:**

```python
@pytest.mark.parametrize("pt", [[91, 110], [-91, 110], [-8.1, 181], [-8.1, -181]])
def test_field_point_out_of_range(client, auth, pt):     # POST /api/fields with one bad point -> 422, message above
def test_field_point_edges_ok(client, auth):              # [-90, -180] .. [90, 180] accepted by the schema (polygon may still fail later rules)
def test_subplot_point_out_of_range(client, auth, field): # POST /api/fields/{id}/subplots -> 422
def test_split_line_point_shape(client, auth, field):     # coordinates [[110.1], [110.2, -8.1]] -> 422
def test_split_line_out_of_range(client, auth, field):    # [[200, -8.1], [110.2, -8.1]] -> 422
def test_split_line_nan(client, auth, field):             # JSON NaN literal rejected -> 422
```

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** with `Annotated[..., AfterValidator(...)]` on `Point` and a new `LngLat` in `schemas/field.py`.
- [ ] **Step 4: Run** the new file plus `test_fields.py test_subplots.py`. Expected: PASS.
- [ ] **Step 5: Commit** `fix(api): latitude/longitude range checks`.

---

### Task M6.5: Rate limits on heavy field routes; CSV formula escape

**Touches:** `backend/app/api/field_insight.py`, `backend/app/api/subplots.py`, `backend/app/api/field_io.py`, `backend/app/api/fields.py`, `backend/tests/test_rate_limits.py` (new), `backend/tests/test_field_io.py`.

**Interfaces:**
- Consumes: `limiter`, `user_key` from `app.services.ratelimit`; the existing decorator pattern (`@limiter.limit("10/hour", key_func=user_key)` with `request: Request, response: Response` parameters, as in `groups.create_group`); fixture `rate_limit_on`.
- Produces (H5): `GET /api/fields/{id}/drift` `30/hour`; `POST /api/fields/{id}/subplots` `60/hour`; `GET /api/fields/export` `20/hour`; `POST /api/fields/{id}/split` `30/hour`; all per user (`user_key`), answered 429 `rate_limited` by the existing handler.

- [ ] **Step 1: Write the failing tests:**

```python
@pytest.mark.parametrize("method,path,limit", [("GET", "/api/fields/{fid}/drift", 30),
    ("POST", "/api/fields/{fid}/subplots", 60), ("GET", "/api/fields/export", 20), ("POST", "/api/fields/{fid}/split", 30)])
def test_route_rate_limited(client, auth, field, rate_limit_on, method, path, limit):
    # limit calls (any status: bodies may be invalid, the limit counts requests), then one more -> 429, code "rate_limited"
def test_limit_is_per_user(...):     # after budi hits the export limit, sari still gets 200
def test_export_csv_escapes_padded_formula(client, auth, ...):
    # plots named " =1+1" and "\n=HYPERLINK(1)" -> CSV cells start with "'" (existing rule checked v[:1]; check v.lstrip()[:1])
```

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** the four decorators and change the CSV escape in `field_io.py:70` to test the first non-whitespace character (keep the original value after the `'`).
- [ ] **Step 4: Run** the new file plus `test_field_io.py test_field_insight.py test_subplots.py test_fields.py`. Expected: PASS.
- [ ] **Step 5: Commit** `fix(api): rate limits on drift, subplots, export, split; CSV escape`.

---

### Task M6.6: Service clean-ups: class lookup once per session, settings defaults out of the CLI

**Touches:** `backend/app/services/insight.py`, `backend/app/services/appsettings.py`, `backend/app/cli.py`, `backend/app/api/reference.py`, `backend/tests/test_insight.py`, `backend/tests/test_reference.py`.

**Interfaces:**
- Produces: `app.services.appsettings.DEFAULTS: dict` (the dict that is `app.cli.SETTINGS` today, moved unchanged); `app.cli` imports `DEFAULTS` (keep the name `SETTINGS = DEFAULTS` in `cli.py` only if a test or caller still uses it); `reference.py` reads `DEFAULTS["map_tile_url"]`. `list_breakdown(db, breakdown)` keeps its signature and caches the active class lookup in `db.info["active_classes"]` (H6: one query per session; request-scoped sessions make staleness irrelevant). M6.11 adds a subcommand to `cli.py` after this task.

- [ ] **Step 1: Write the failing tests:**

```python
def test_list_breakdown_queries_once_per_session(db, ...):
    # count SELECTs with sqlalchemy event "before_cursor_execute"; 5 calls of list_breakdown on dict breakdowns -> 1 health_classes query
def test_api_never_imports_cli():
    # no file in backend/app/api/ contains "from app.cli" or "import app.cli" (read text, check lines)
def test_map_tiles_default_from_appsettings(client, auth):   # GET /api/map-tiles with no app_settings row -> DEFAULTS["map_tile_url"]
```

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** the move and the cache.
- [ ] **Step 4: Run** `test_insight.py test_reference.py test_cli.py test_dashboard.py test_field_insight.py`. Expected: PASS.
- [ ] **Step 5: Commit** `refactor: settings defaults in appsettings, class lookup cached per session`.

---

### Task M6.7: Groups: duplicate member race, dissolve group

**Touches:** `backend/app/api/groups.py`, `backend/tests/test_groups.py`, `frontend/public/js/pages/kelompok.js`, `frontend/public/js/lib/groups-flow.js`, `frontend/tests/groups-flow.test.js`.

**Interfaces:**
- Produces: `DELETE /api/groups/{group_id}` -> 204. Leader only (`_require_leader`: non-member or admin 404 `not_found`, plain member 403 `not_leader`). Under the group row lock: set `fields.farmer_group_id = NULL` for the group, delete all `farmer_group_members` rows, delete the `farmer_groups` row, audit `group_dissolve` (`details: {"members": n}`). `add_member` turns an `IntegrityError` on flush into rollback + 409 `already_member`. `last_leader` message becomes "Kelompok harus memiliki minimal satu ketua. Bila semua ingin berhenti, bubarkan kelompok."
- Frontend: leader card gets a secondary danger button "Bubarkan kelompok" that opens the existing confirm dialog (`ui.openDialog`, errors in `.modal-err`) with title "Bubarkan kelompok?", text "Semua anggota keluar dan lahan tidak lagi terhubung ke kelompok ini. Tindakan ini tidak bisa dibatalkan.", confirm label "Bubarkan"; success toast "Kelompok dibubarkan." and the list reloads. `groups-flow.js` gains `canDissolve(group, me) -> boolean` (true only when `me` is a leader of `group`).

- [ ] **Step 1: Write the failing tests:**

```python
def test_add_member_race_returns_409(client, db, leader_auth, group, other, monkeypatch):
    # pre-insert other's membership, then make the pre-check miss it:
    # monkeypatch groups' membership lookup (db.get for FarmerGroupMember) to return None -> 409 already_member, not 500
def test_leader_dissolves_group(client, db, ...):   # 204; group and members gone; member's field farmer_group_id is NULL; audit row
def test_sole_leader_can_dissolve(client, ...):     # group with only the leader -> 204
def test_member_cannot_dissolve(client, ...):       # 403 not_leader
def test_non_member_dissolve_404(client, ...):      # outsider and admin -> 404 not_found
def test_last_leader_message(client, ...):          # leader leaves -> 409 last_leader with the new message
```

```js
test('canDissolve: leader only', () => { /* leader -> true, member -> false, not in group -> false */ });
```

- [ ] **Step 2: Run** pytest file and `node --test`. Expected: FAIL.
- [ ] **Step 3: Implement** backend, then `canDissolve` and the button in `kelompok.js` (capture `e.currentTarget` before the first `await`).
- [ ] **Step 4: Run** `test_groups.py`, `node --test`, eslint. Expected: PASS; budget test still passes.
- [ ] **Step 5: Commit** `fix(groups): dissolve group, 409 on duplicate member race`.

---

### Task M6.8: Auth: forgot-password without account enumeration, verify-code TTL, SMTP 465

**Touches:** `backend/app/api/auth.py`, `backend/app/services/messaging.py`, `backend/tests/test_password_reset.py`, `backend/tests/test_messaging.py` (new unless SMTP tests already live elsewhere; then that file), `frontend/public/js/pages/forgot.js`, `frontend/public/js/lib/reset-flow.js`, `frontend/public/js/lib/preauth.js`, `frontend/public/js/pages/verify-code.js`, `frontend/tests/reset-flow.test.js`, `frontend/tests/preauth.test.js`. No `.html` file (M6.9 owns public HTML).

**Interfaces:**
- Produces (H7): `POST /api/auth/password/forgot` answers every identifier, known or not, with exactly `{"sent": "maybe", "detail": FORGOT_DETAIL}`, where `FORGOT_DETAIL = "Bila akun ditemukan dan memiliki WhatsApp atau email yang sudah diverifikasi, kode atau tautan atur ulang sudah dikirim. Akun tanpa WhatsApp atau email: hubungi admin atau ketua kelompok tani."` The sending logic and the cooldown handling stay; only the response changes. Timing still differs by the provider call: accepted residual, documented in ADR-012 with a `shortcut:` comment ("send runs inline; move to a background task when a real WhatsApp provider is configured").
- `reset-flow.js`: `resetNext(res)` for `sent === 'maybe'` returns `{ kind: 'maybe', message: res.detail }`; `forgot.js` shows the message in its status region plus a link button "Saya sudah menerima kode" to `/auth/reset-password` (identifier kept in `sessionStorage` as today; `RESET_MASK_KEY` no longer written).
- `preauth.js`: `savePreauth` stores `issued_at` and `sent_at`; `loadPreauth` expires on `Date.now() - (data.issued_at ?? data.sent_at) > TTL_MS`; `patchPreauth({ sent_at })` (resend) never moves `issued_at`.
- `messaging.SmtpEmailSender`: port 465 -> `smtplib.SMTP_SSL`; 587 -> `SMTP` + `starttls()`; anything else -> plain `SMTP`.

- [ ] **Step 1: Write the failing tests:**

```python
@pytest.mark.parametrize("ident", ["tidakada", "budi_tanpa_kontak", "mitra@example.com", "mitra_terverifikasi"])
def test_forgot_same_answer_for_every_identifier(client, ..., ident):
    r = client.post("/api/auth/password/forgot", json={"identifier": ident})
    assert r.status_code == 200 and r.json() == {"sent": "maybe", "detail": FORGOT_DETAIL}
def test_forgot_still_sends_to_verified_contact(client, ..., sent_messages):  # code still issued for the verified Mitra
def test_smtp_465_uses_ssl(monkeypatch):    # fake smtplib.SMTP_SSL records the call; SMTP not used
def test_smtp_587_starttls(monkeypatch):
```

```js
test('maybe -> code form + admin hint', () => { /* resetNext({sent:'maybe', detail}) -> {kind:'maybe', message: detail}; message includes 'hubungi admin' */ });
test('ttl counts from issued_at', () => { /* save at t0, patchPreauth({sent_at: t0+200_000}); at t0+301_000 loadPreauth() === null */ });
```

Update existing tests in `test_password_reset.py` that asserted `sent: "whatsapp"`/`"email"` and `masked` to the uniform body (keep their assertions on the issued code or link token).

- [ ] **Step 2: Run** the pytest files and `node --test`. Expected: FAIL.
- [ ] **Step 3: Implement** backend, then frontend.
- [ ] **Step 4: Run** pytest files, `node --test`, eslint. Expected: PASS.
- [ ] **Step 5: Commit** `fix(security): forgot-password answers the same for every account; code TTL; SMTP SSL`.

---

### Task M6.9: Public pages: shared header/footer partials, no inline style or script

**Touches:** `frontend/partials/pub-head.html` (new), `frontend/partials/pub-foot.html` (new), `scripts/sync_partials.py` (new), every `frontend/public/**/*.html` that contains `<header class="pub-head">` (planning count: `index.html`, `404.html`, 5 under `auth/`, 3 under `legal/`; plus `403.html` from M5c), `frontend/public/komponen.html`, `frontend/public/css/komponen.css` (new), `backend/tests/test_public_partials.py` (new).

**Interfaces:**
- Produces: `scripts/sync_partials.py` (stdlib only): `sync(check: bool = False) -> list[pathlib.Path]` returns the pages that differ (`check=True`) or were rewritten; CLI `python scripts/sync_partials.py [--check]` exits 1 when `--check` finds drift. It replaces the block from `<header class="pub-head">` to `</header>` and from `<footer class="pub-foot` to `</footer>` with the partial, and sets `aria-current="page"` only on the `ul.pub-links a` whose `href` equals the page route (`index.html` -> `/`, `legal/privasi.html` -> `/legal/privasi`, etc.). Partials start as the current block from `index.html` with `aria-current` removed (the blocks are identical across pages apart from that attribute, checked while planning). M6.13 documents "edit the partial, run the script" in the runbook.

- [ ] **Step 1: Write the failing tests** (load the script with `importlib.util.spec_from_file_location`):

```python
def test_public_partials_in_sync():
    assert sync_partials.sync(check=True) == []
def test_aria_current_only_on_own_route():   # index: Beranda has aria-current; legal/privasi header has none
def test_no_inline_style_or_script():
    # every *.html under frontend/public (excluding vendor/) and frontend/app: no "<style", no " style=" attribute,
    # no <script> without src, no on*= attribute (html.parser)
```

- [ ] **Step 2: Run.** Expected: FAIL (script missing; `komponen.html` has a `<style>` block and `style=` attributes at :12 and :87-91).
- [ ] **Step 3: Implement** the partials and script, run `python scripts/sync_partials.py` (no diff expected except whitespace), move `komponen.html` styles into `css/komponen.css` as classes and link it after `app`/`public` CSS.
- [ ] **Step 4: Run** the new file plus `test_frontend_pages.py`. Expected: PASS. Open `/komponen` in M6.15 to confirm it looks unchanged.
- [ ] **Step 5: Commit** `refactor(web): public header/footer partials, no inline styles`.

---

### Task M6.10: deploy/ files (written, never run)

**Touches:** `deploy/Dockerfile`, `deploy/docker-compose.yml`, `deploy/Caddyfile`, `deploy/deploy.sh`, `deploy/backup.sh`, `deploy/db-init.sh`, `deploy/.env.example` (all new), `.dockerignore` (new, repo root), `.gitignore` (add `deploy/.env`), `backend/tests/test_deploy_files.py` (new).

**Interfaces:**
- Produces: `deploy/db-init.sh`, run by the db container (`/docker-entrypoint-initdb.d/`) and by CI (M6.12). Env in: `POSTGRES_USER` (default `postgres`), `SAWAHKU_OWNER_PASSWORD`, `SAWAHKU_APP_PASSWORD`, `SAWAHKU_CREATE_TEST_DB` (`1` creates `sawahku_test` too); `PGHOST`/`PGPASSWORD` honoured when set (CI). Creates roles `sawahku_owner` and `sawahku_app` (`LOGIN NOSUPERUSER NOCREATEDB`), database `sawahku` (and `sawahku_test`) owned by `sawahku_owner`, `CREATE EXTENSION IF NOT EXISTS postgis` and `citext` in each; uses `psql -v ON_ERROR_STOP=1` with passwords passed as psql variables, never echoed.
- `deploy/.env.example` keys (dummy values): `SITE_DOMAIN`, `POSTGRES_PASSWORD`, `SAWAHKU_OWNER_PASSWORD`, `SAWAHKU_APP_PASSWORD`, `BACKUP_DIR=/var/backups/sawahku`. The app and worker read `backend/.env` (`env_file: ../backend/.env`), whose `DATABASE_URL`/`OWNER_DATABASE_URL` point at host `db`.

Contents (exact decisions; bodies are the implementer's):
- `Dockerfile`: `python:3.13-slim`; system packages only as rasterio/psycopg wheels need (none expected); `pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu -r backend/requirements.txt` (CPU torch); copy `backend/` and `frontend/` (not `frontend/node_modules`); non-root user `sawahku`; `WORKDIR /srv/backend`; `EXPOSE 8000`; `HEALTHCHECK` with `python -c` urllib on `http://127.0.0.1:8000/api/health`; `CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]` (H8: only Caddy can reach `app`, no port is published).
- `docker-compose.yml`: services `caddy` (`caddy:2`, ports `80:80`, `443:443`, volumes `./Caddyfile:/etc/caddy/Caddyfile:ro`, `caddy_data`, `caddy_config`), `app` (build context `..`, dockerfile `deploy/Dockerfile`; volumes `storage:/srv/backend/storage`, `../backend/checkpoints:/srv/backend/checkpoints:ro`; `depends_on: db: condition: service_healthy`), `worker` (same image, `command: ["python", "-m", "app.worker"]`, same volumes), `db` (`postgis/postgis:16-3.5`, volume `pgdata`, `./db-init.sh:/docker-entrypoint-initdb.d/10-sawahku.sh:ro`, healthcheck `pg_isready`); every service `restart: unless-stopped` (TRD 10); only `caddy` publishes ports; `env_file: .env` for caddy/db, `../backend/.env` for app/worker.
- `Caddyfile`: site `{$SITE_DOMAIN}`; `encode zstd gzip`; `request_body { max_size 1100MB }` (H4: 1 GiB GeoTIFF + multipart overhead); `header Strict-Transport-Security "max-age=31536000; includeSubDomains"` and `header -Server`; `reverse_proxy app:8000`.
- `deploy.sh` (IPD 4): `set -euo pipefail`; `cd` to repo root; `git pull --ff-only`; `./deploy/backup.sh` (a dump before every deploy, IPD 4 rollback rule); `docker compose -f deploy/docker-compose.yml build`; `docker compose ... run --rm app alembic upgrade head`; `docker compose ... up -d`; `curl -fsS --retry 10 --retry-delay 3 https://$SITE_DOMAIN/api/health`.
- `backup.sh` (TRD 10, BSD 7): `set -euo pipefail`; `pg_dump -Fc` as `sawahku_owner` through `docker compose exec -T db` into `$BACKUP_DIR/sawahku-$(date +%Y%m%d-%H%M).dump`; delete dumps older than 14 days (`find -mtime +14 -delete`). The weekly offsite copy is a runbook step.
- `.dockerignore`: `.git`, `**/venv`, `**/node_modules`, `**/.env`, `backend/storage`, `backend/uploads`, `backend/checkpoints`, `backend/data.db`, `citra_database`, `.superpowers`, `.claude`, `**/__pycache__`, `backend/.pytest-tmp`.

- [ ] **Step 1: Write the failing tests** (`yaml.safe_load` from PyYAML, already installed through `uvicorn[standard]`):

```python
def test_compose_services():          # exactly {"caddy","app","worker","db"}; all restart "unless-stopped"; only caddy has ports
def test_db_image_and_init():         # db image "postgis/postgis:16-3.5"; db-init.sh mounted into /docker-entrypoint-initdb.d/
def test_app_trusts_proxy_headers():  # Dockerfile CMD contains "--proxy-headers" and "--forwarded-allow-ips"
def test_dockerfile_non_root_cpu_torch():  # "USER sawahku" and "download.pytorch.org/whl/cpu"
def test_caddy_body_limit():          # "max_size 1100MB" and "Strict-Transport-Security" in Caddyfile
def test_scripts_strict_and_ordered():# deploy.sh: "set -euo pipefail"; backup before build; "alembic upgrade head" before "up -d"; curl /api/health last
def test_db_init_creates_roles():     # db-init.sh mentions sawahku_owner, sawahku_app, postgis, citext, ON_ERROR_STOP
def test_scripts_parse():             # bash -n on each .sh when shutil.which("bash"), else skip
def test_no_secrets_in_deploy():      # no file under deploy/ except .env.example contains "PASSWORD=" with a value; .env.example values are CHANGE_ME
def test_dockerignore_excludes_env(): # ".env" pattern and "checkpoints" present
```

- [ ] **Step 2: Run.** Expected: FAIL (files missing).
- [ ] **Step 3: Write** the files. Do not run docker, compose, caddy or the scripts.
- [ ] **Step 4: Run** the test file. Expected: PASS.
- [ ] **Step 5: Commit** `feat(deploy): Dockerfile, compose, Caddyfile, deploy and backup scripts (not run)`.

---

### Task M6.11: Retention and account anonymisation (`app.cli housekeeping`)

**Touches:** `backend/app/services/housekeeping.py` (new), `backend/app/cli.py`, `backend/tests/test_housekeeping.py` (new).

**Interfaces:**
- Consumes: `DEFAULTS` move from M6.6 (do not re-touch it); `storage.remove_quietly`; `audit`.
- Produces: `run_housekeeping(db: Session, now: datetime, dry_run: bool = False) -> dict[str, int]` returning counts for keys `auth_codes`, `trusted_devices`, `cookie_consents`, `audit_logs`, `accounts_anonymised`; CLI `python -m app.cli housekeeping [--db dev|test] [--dry-run]` prints the counts and connects with `OWNER_DATABASE_URL` (`OWNER_TEST_DATABASE_URL` for `--db test`) because `audit_logs` is INSERT-only for `sawahku_app` (BSD 6). M6.13 puts the nightly cron line in the runbook.

Rules (BSD 6, exact): delete `auth_codes` with `created_at < now - 7 days`; delete `trusted_devices` where `coalesce(revoked_at, expires_at) < now - 30 days`; delete `cookie_consents` with `created_at < now - 730 days`; delete `audit_logs` with `created_at < now - 365 days`; anonymise every user whose latest `audit_logs` row with action `delete_request` is older than 30 days and who has `deleted_at IS NULL`: `username = f"dihapus.{id}"`, `full_name = "Pengguna dihapus"`, `nickname`, `domicile`, `bio` -> NULL, `email` -> `f"dihapus.{id}@sawahku.invalid"` if set, `phone` -> `f"+620{id:011d}"` if set (keeps the Mitra contact CHECK and phone format), `company_name` -> `"Dihapus"` if set, `password_hash = hash_password(secrets.token_urlsafe(32))`, `status = "suspended"`, `deleted_at = now`; avatar files removed and `avatar_path` (and any other avatar column) NULL; the user's images soft-deleted (`deleted_at = now`) and their image, raster and overlay files removed from disk; trusted devices deleted; audit row `account_anonymised` (actor NULL, entity `user`). The anonymisation audit row is written after the purge, so it survives. `dry_run` counts and rolls back.

- [ ] **Step 1: Write the failing tests** (an `owner_db` savepoint session on `pg_engine`, local to the file, because the app role cannot delete audit rows):

```python
def test_purges_by_age(owner_db): # rows just inside and just outside each window -> only the old ones gone; counts match
def test_anonymises_after_30_days(owner_db, tmp_path):  # delete_request 31 days ago -> fields replaced as listed, files gone, audit row
def test_recent_request_untouched(owner_db):           # delete_request 29 days ago -> unchanged
def test_mitra_anonymised_keeps_constraints(owner_db): # Mitra with email/phone/company -> commit succeeds
def test_anonymised_user_cannot_log_in(client, ...):   # login with the old password -> 401 (status suspended)
def test_dry_run_changes_nothing(owner_db):
def test_cli_housekeeping_dry_run(...):                # app.cli main(["housekeeping", "--db", "test", "--dry-run"]) prints the five keys
```

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** `services/housekeeping.py` and the subcommand.
- [ ] **Step 4: Run** the new file plus `test_cli.py test_me.py test_login.py`. Expected: PASS.
- [ ] **Step 5: Commit** `feat(privacy): retention purge and account anonymisation command`.

---

### Task M6.12: GitHub Actions CI with a PostGIS service

**Touches:** `.github/workflows/ci.yml` (new), `backend/tests/test_ci_workflow.py` (new).

**Interfaces:**
- Consumes: `ruff.toml` (M6.1), `deploy/db-init.sh` and its env contract (M6.10).

Workflow (IPD 4 order: ruff -> pytest -> pip-audit -> ESLint): `on: [push, pull_request]`. Job `backend` on `ubuntu-latest`: service `postgres` image `postgis/postgis:16-3.5`, env `POSTGRES_PASSWORD: postgres`, port `5432:5432`, health `pg_isready`; steps: checkout; `actions/setup-python` 3.13 with pip cache on `backend/requirements*.txt`; `pip install --extra-index-url https://download.pytorch.org/whl/cpu -r backend/requirements-dev.txt`; run `deploy/db-init.sh` with `PGHOST=localhost PGPASSWORD=postgres SAWAHKU_OWNER_PASSWORD=ci-owner SAWAHKU_APP_PASSWORD=ci-app SAWAHKU_CREATE_TEST_DB=1` (throwaway CI values, not secrets); `ruff check backend/app backend/tests scripts`; `ruff format --check backend/app backend/tests scripts`; `cd backend && pytest -q` with env `OWNER_TEST_DATABASE_URL=postgresql+psycopg://sawahku_owner:ci-owner@localhost:5432/sawahku_test`, `TEST_DATABASE_URL=postgresql+psycopg://sawahku_app:ci-app@localhost:5432/sawahku_test`, `JWT_SECRET`/`OTP_HMAC_KEY` dummy, `ENV=test` (sample-photo and checkpoint tests skip, as designed); `pip-audit --desc` (audits the installed env; fails the job on any finding without an ignore listed in the workflow with a reason). Job `frontend`: `actions/setup-node` 24 with npm cache; `npm ci` in `frontend`; `npx eslint .`; `node --test`.

- [ ] **Step 1: Write the failing tests** (`yaml.safe_load`; note PyYAML parses the key `on` as `True`):

```python
def test_ci_triggers():            # push and pull_request
def test_postgis_service():        # backend job services.postgres.image == "postgis/postgis:16-3.5"
def test_step_order():             # in backend steps, first indexes of "ruff check" < "pytest" < "pip-audit"; frontend job runs eslint and node --test
def test_cpu_torch_index():        # "download.pytorch.org/whl/cpu" in the install step
def test_db_init_used():           # a step runs deploy/db-init.sh with SAWAHKU_CREATE_TEST_DB=1
def test_no_secrets_refs_needed(): # workflow uses no ${{ secrets.* }} (CI needs none)
```

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Write** `ci.yml`.
- [ ] **Step 4: Run** the test file. Expected: PASS. The workflow first runs on GitHub at the M6 push (M6.15 Step 8, needs Devan's OK).
- [ ] **Step 5: Commit** `ci: GitHub Actions with PostGIS, ruff, pytest, pip-audit, ESLint`.

---

### Task M6.13: Hand-over docs: traceability, runbook, ADRs, changelog, README

**Touches:** `docs/traceability.md`, `docs/runbook.md`, `docs/adr/0001-*.md` .. `docs/adr/0012-*.md`, `CHANGELOG.md`, `README.md`, `docs/RUNNING-LOCALLY.md` (only the `ALLOWED_ORIGINS` note), `backend/tests/test_docs.py` (all new except README and RUNNING-LOCALLY).

**Interfaces:**
- Consumes: names from every Interfaces block above (`CSP`, `TILE_ORIGINS`, `bad_origin`, `payload_too_large`, `DELETE /api/groups/{id}`, `app.cli housekeeping`, `deploy/*.sh`, `scripts/sync_partials.py`).

Content decisions:
- `traceability.md` (IPD 10): one table `Requirement | Endpoint / screen | Test (pytest name or manual check) | Thesis section`, rows FR-001..FR-008, FR-013..FR-018, RQ1 (model quality), RQ2 (system integration), RQ3 (class accuracy and damaged area). Test cells name real test functions (`test_file.py::test_name`) or "Manual: M6.15 Step N". Thesis section cells are `—` for Devan to fill (open question 4).
- `runbook.md` (IPD 7, one page): first deploy (create `deploy/.env` and `backend/.env` with mode 600, `docker compose up -d db` runs `db-init.sh`, `alembic upgrade head`, `python -m app.cli seed`, `create-admin`, copy checkpoints and record SHA-256 in `model_versions`), deploy (`deploy/deploy.sh`), rollback (IPD 4: `git checkout <previous tag>` + `up -d`; restore the pre-deploy dump only if a migration damaged data), restart services, read logs (`docker compose logs -f app worker`), restore a backup (`pg_restore`, and the one restore test TRD 10 requires before the defense), rotate the JWT secret (all sessions end), replace a model checkpoint, nightly cron (`backup.sh` and `python -m app.cli housekeeping` at 02:00, weekly offsite copy of the newest dump and `storage/`), daily worker check (no analysis `running` > 15 min, `/api/health` `worker: ok`), uptime monitor on `/api/health`, changing tile providers (edit `TILE_ORIGINS` together with `map_tile_url`), editing the public header/footer (edit `frontend/partials/`, run `python scripts/sync_partials.py`).
- ADRs: `0001`..`0010` restate TRD 14 ADR-001..010 (title, status, date, decision, consequences, 5-15 lines each, pointing to TRD 14 for context). `0011-security-headers-and-origin.md`: CSP/headers/Origin check/body limit values, Bearer kept, pip-audit exceptions from M6.1. `0012-no-existence-oracle.md`: 404 rule (H2), uniform forgot-password answer and its timing residual (H7).
- `CHANGELOG.md` (IPD 7): `v0.5.0` with one line per milestone M0..M6.
- `README.md`: headings in order Ringkasan, Menjalankan secara lokal (link `docs/RUNNING-LOCALLY.md`), Tes dan lint, Deploy (link `docs/runbook.md`), Dokumen (traceability, ADRs); no secrets.

- [ ] **Step 1: Write the failing tests:**

```python
def test_traceability_rows():         # every id FR-001..FR-008, FR-013..FR-018, RQ1..RQ3 appears in the first column
def test_traceability_tests_exist():  # every "test_x.py::test_y" cited exists as "def test_y" in backend/tests/test_x.py
                                      # (or "test(" name in frontend/tests/*.test.js for .js cites)
def test_runbook_sections():          # headings for restart, logs, restore, JWT rotation, checkpoint replacement, deploy, rollback
def test_adrs_complete():             # docs/adr has 12 files numbered 0001..0012, each with "Status:"
def test_readme_heading_order():      # the five README headings in the order above
```

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Write** the documents.
- [ ] **Step 4: Run** the test file. Expected: PASS.
- [ ] **Step 5: Commit** `docs: traceability, runbook, ADRs, changelog`.

---

### Task M6.14: Test session matches production autoflush

**Touches:** `backend/tests/conftest.py`, plus whichever `backend/app/**` files the failures point to (runs alone).

**Interfaces:**
- Consumes: `app.db.SessionLocal = sessionmaker(..., autoflush=False)`.
- Produces: the `db` fixture builds `Session(bind=conn, join_transaction_mode="create_savepoint", autoflush=False)`; M6.3's `db.autoflush = False` line becomes redundant (leave it; it documents the case).

- [ ] **Step 1:** Change the fixture; run the full suite. Each new failure is a production bug of the `file_count` kind (a query that relied on a pending change being flushed).
- [ ] **Step 2:** Fix each at its root with `db.flush()` right before the dependent query in app code (never in tests). If more than 10 tests fail, stop and report the list to the controller before fixing.
- [ ] **Step 3:** Full suite PASS; ruff clean. Commit `fix: flush before dependent queries (test session now autoflush=False like prod)`.

---

### Task M6.15: Verification and hand-over gates (controller)

**Touches:** fixes only, in the file a check points to (one small commit per fix); `frontend/package.json` and `package-lock.json` if axe-core/lighthouse are approved.

- [ ] **Step 1: Gates.** Full pytest, `node --test` (record gzip size of every page from `budget.test.js`), eslint, `ruff check`, `ruff format --check`, `python scripts/sync_partials.py --check`, pip-audit (as M6.1 Step 6).
- [ ] **Step 2: Secrets search** (IPD 5, no gitleaks install): `git log -p --all | grep -nE "JWT_SECRET=|OTP_HMAC_KEY=|PASSWORD=|BEGIN (RSA|OPENSSH) PRIVATE KEY"` and review each hit without printing values (only file, commit, key name); any real secret -> stop and tell Devan (rotation and history rewrite are his call). Optional gitleaks **needs Devan's OK** (install on E: only).
- [ ] **Step 3: Start the app (needs Devan's OK):** `scripts/pg-start.ps1`, `venv/Scripts/python -m uvicorn app.main:app`, `venv/Scripts/python -m app.worker`; seed as in M5b.15 Step 2 (farmer with Lahan and 3 Petak, Mitra, group, one analysis done, one stripped JPEG, one GeoTIFF).
- [ ] **Step 4: Browser pane, sizes and CSP.** For `/`, `/auth/login`, `/auth/register`, `/auth/verify-code` (as the Mitra after step 1), `/auth/forgot-password`, `/legal/privasi`, `/legal/ketentuan`, `/legal/cookie`, `/komponen`, `/app/dasbor`, `/app/lahan`, `/app/lahan/<id>`, `/app/unggah`, `/app/unggah/batch/<id>`, `/app/analisis`, `/app/analisis/<id>`, `/app/kelompok`, `/app/profil`, the M5c admin pages: at 360x800, 768x1024, 1280x800, and 640x800 (1280 at 200% zoom, TRD 9 reflow) check `document.documentElement.scrollWidth <= innerWidth`; console has no `Content-Security-Policy` violation and no error (`read_console_messages`, pattern `Content Security Policy`); map tiles load; response headers of one page and one `/css` file match M6.2. Repeat at 360x800 after `sawahkuApplyPrefs({text_scale: 150, high_contrast: true, reduce_motion: true})`. Flows: Lupa kata sandi as farmer and as Mitra (uniform message, code form reachable), dissolve a group, `/app/analisis/<other user's id>` shows "Data tidak ditemukan".
- [ ] **Step 5: axe (needs Devan's OK to install):** `cd frontend && npm install --save-dev axe-core --cache E:/tmp/npm-cache` (record the exact version). In the browser pane inject `node_modules/axe-core/axe.min.js` through the JavaScript tool (DevTools evaluation is not bound by the page CSP) and run `axe.run()` on Beranda, registrasi, verifikasi kode, dasbor, Lahan & Petak, unggah, Profil & Pengaturan, the three legal pages and Hasil Analisis (IPD 5 list). Pass: no `serious` or `critical` violations; fix or record each.
- [ ] **Step 6: Lighthouse.** Use the chrome-devtools Lighthouse tool if available (no install); otherwise `npm install --save-dev lighthouse --cache E:/tmp/npm-cache` **needs Devan's OK** and uses the installed Chrome. Mobile, Fast 4G: Beranda Performance >= 80 and LCP <= 2.5 s, one public auth page LCP <= 2.5 s, `/app/dasbor` LCP <= 4 s (IPD 5, TRD 9). Record scores in the report; local numbers are indicative (no VM).
- [ ] **Step 7: Keyboard walk-through** (TRD 11): Beranda -> Masuk -> Dasbor -> Unggah -> Hasil Analisis by keyboard only; focus visible everywhere, dialogs trap and return focus.
- [ ] **Step 8: Push (needs Devan's OK)** `git push origin rebuild-v1`; watch the first CI run; fix a red job in a small commit. Report to Devan: gates, sizes, axe and Lighthouse results, pip-audit findings, the deferred minors list, open questions.

---

## Rulings

- H1: No CORS middleware unless `ALLOWED_ORIGINS` is non-empty; the null origin and Live Server ports are gone. Why: TRD 1 same origin, TRD 8; the old frontend was deleted in M5b. Cost: a future cross-origin client must set `ALLOWED_ORIGINS`.
- H2: Non-owners get the same 404 as a missing row on every owned resource; admins still get 403 on writes. Why: `get_owned_field` already does this (M4 R30 line); M4 ledger P1. Cost: support staff cannot tell "not yours" from "gone" without admin rights.
- H3: Static assets get `Cache-Control: no-cache` (revalidate with ETag) instead of versioned URLs. Why: no build step; fixes the stale `base.css` seen in M5b.4. Cost: one conditional request per asset per page view (304s).
- H4: App body limit 2 MiB for non-multipart, `(max_geotiff_mb + 1)` MiB for multipart; Caddy `max_size 1100MB`. Why: TRD 1 puts the size limit at Caddy; the app limit protects JSON parsing when run without Caddy. Cost: a JSON body above 2 MiB (none today) needs the constant raised.
- H5: Rate limits drift 30/h, subplots 60/h, export 20/h, split 30/h per user. Why: M4 F7; spec gives no numbers; values sit between the existing 10/h import and 30/h members. Cost: a power user splitting many plots in one hour waits.
- H6: `list_breakdown` caches the active class lookup in `db.info`. Why: fixes the N+1 without changing any caller. Cost: a scheme switch is seen by the next request, not the current one.
- H7: Forgot-password gives one answer for every identifier; the masked contact is no longer shown. Why: M5a.8 enumeration finding; OWASP ASVS L1 2.5. Cost: users no longer see where the code went; the page says to check WhatsApp or email, or contact the admin.
- H8: uvicorn trusts forwarded headers from any peer (`--forwarded-allow-ips *`). Why: `app` publishes no port, only Caddy on the compose network reaches it. Cost: exposing port 8000 later would allow IP spoofing; the runbook says never publish it.
- H9: Header/footer de-duplication is a copy script plus a sync test, not runtime templating. Why: pages stay static files (404 handling, StaticFiles unchanged). Cost: one command after editing a partial.
- H10: `/docs` and `/redoc` stay available with their own CSP. Why: TRD lists the generated OpenAPI as a deliverable. Cost: API shape is public (open question 3).
- H11: Ruff `line-length = 120`, rules E/F/W/I/B/UP; `ruff format` in one commit listed in `.git-blame-ignore-revs`. Why: TRD 12 "ruff for lint and format"; 120 matches the existing style. Cost: one large mechanical diff.
- H12: Housekeeping runs as a CLI command from cron with the owner role, not inside the worker. Why: `audit_logs` is INSERT-only for `sawahku_app` (BSD 6). Cost: a cron line on the VM (runbook).
- H13: Anonymisation replaces contact fields with `*.invalid` placeholders instead of NULL. Why: the Mitra contact CHECK constraint (`users_mitra_contact`) and BSD 6 "replaced". Cost: anonymised rows still look like Mitra accounts in counts by `user_type`.
- H14: Coverage (IPD 5, >= 70% on processing and area) is not measured in M6 unless Devan approves `pytest-cov`. Why: new dependency. Cost: the gate is reported as "not measured".

## Open questions for Devan

1. Cloudflare's free plan rejects request bodies above 100 MB, so a 1 GB GeoTIFF upload through Cloudflare (TRD 1) fails. Options: DNS-only (grey cloud) for an upload subdomain, a paid plan, or lower `MAX_GEOTIFF_MB` for the deployed site.
2. Forgot-password (H7) no longer shows "kode dikirim ke 0812 •••• 7890". Acceptable for senior users, or keep the masked contact and accept the enumeration risk?
3. Hide Swagger `/docs` and `/redoc` in production (H10)?
4. Thesis section numbers for the traceability table: fill now, or leave `—` for later?
5. Install `pytest-cov` (coverage gate, H14), `axe-core`, and (if the browser tool lacks it) `lighthouse` as dev dependencies on E:?
6. The deferred parked minors listed under "Parked items map": any to pull into M6?
