# Sawahku M5a: Shell, Public, Legal, Auth and Profil (Frontend) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the old `login.html`/`auth.js` front door with the new Sawahku frontend: design tokens, base components and accessibility preferences; Beranda, the three legal pages and the cookie banner/modal; Masuk, Verifikasi Kode, Registrasi Akun (with guide), Lupa/Atur Ulang Kata Sandi; the `/app` shell (sidebar / drawer, Amatir/Profesional toggle); Profil & Pengaturan. Responsive at 360 / 768 / 1280.

**Architecture:** FastAPI keeps serving the frontend from the same origin. The web root moves to `frontend/public/` (tooling and tests stay outside it); clean URLs from the AFD sitemap come from one route table `backend/app/pages.py`, which also redirects `/app/*` without a session to `/auth/login?next=...`. Each page is a static HTML file with its own small native ES module; shared logic lives in pure modules under `js/lib/` (tested with Node's built-in `node:test`), DOM widgets in `js/components/`, the app chrome in `js/shell.js`. The session stays in the HttpOnly cookie from M2; JavaScript never sees it. The old frontend moves unchanged to `/lama/` until M5b replaces its screens.

**Tech Stack:** HTML5, CSS custom properties, vanilla JS (native ES modules, ES2022), no build step; FastAPI `FileResponse`/`StaticFiles`; pytest + httpx `TestClient` + stdlib `html.parser`; Node 24 `node:test` (built in); ESLint 9 (already in `frontend/node_modules`). No new dependencies.

**Spec:** `D:\Claude Master\DocPrepWeb\` PRD.txt FR-001..004, FR-014..016; AFD.txt sections 1, 2 (FLOW-01, 02, 03, 07, 08), 4, 5; DBD.txt sections 2-6; TRD.txt sections 2, 6B, 8, 9, 11. Wireframe (visual reference): `D:\Claude Master\sawahku-wireframes\index.html` (screens 01 Beranda, 02 Masuk, 03 Daftar, 04 shell + Profil). Master plan: `docs/superpowers/plans/2026-12-08-sawahku-v1-rebuild.md` (rulings R1-R34 in the M3/M4 plans). Backend used as built in M2-M4: `backend/app/api/auth.py`, `me.py`, `consents.py`, `backend/app/services/sessions.py`, `errors.py`. When spec and wireframe disagree the spec wins (R38).

## Global Constraints

- All visible text, labels, alt text, `aria-label`s, toasts and errors in Bahasa Indonesia. API errors arrive as `{"detail", "code", "errors"?}`; show `detail` (already Indonesian), never a raw status, stack or `TypeError`.
- Plain HTML/CSS/vanilla JS, native ES modules, no framework, no bundler, no CDN. Modules import each other with **relative** paths (`./api.js`, `../lib/api.js`) so Node can import them in tests. No DOM access at module top level except under `if (typeof document !== 'undefined')`.
- No `innerHTML`/`outerHTML` assignment and no `insertAdjacentHTML` (ESLint `no-restricted-syntax`, M5a.1). Build DOM with `ui.h()` / `ui.icon()` or clone a `<template>`. User data only through `textContent` and attribute setters.
- The session token is never read, stored or logged by JS; `access_token` in API responses is ignored. The 5-minute pre-auth token lives only in `sessionStorage` (`preauth.js`, R44). Never `console.log` tokens, codes, emails or phone numbers.
- No third-party request from any M5a page: no external script, stylesheet, font or image (`test_no_third_party_assets`). No analytics or marketing script exists in v1; the cookie categories are stored only.
- Responsive mobile-first, breakpoints 768 / 1024 / 1280 px; no horizontal scroll at 360 px or at text size 150%; primary controls (buttons, mode toggle, OTP boxes, cookie buttons, nav items) at least 44 x 44 CSS px; WCAG 2.2 AA; all sizes in rem; no text below 1rem on public/auth pages and in Amatir mode except `--fs-xs` (0.875rem) for badges and footer meta. Viewport meta never disables zoom.
- Every page head, in this order: `<meta charset="utf-8">`, viewport `width=device-width, initial-scale=1`, `<title>… · Sawahku</title>`, icon `/img/logo.svg`, stylesheets `/css/tokens.css`, `/css/base.css`, then `/css/public.css` or `/css/shell.css`, then `<script src="/js/boot.js"></script>` (classic, sync, first script), then the page module `<script type="module" src="/js/pages/<page>.js">` (app pages: `/js/shell.js` or a page module importing it).
- Dates `DD MMM YYYY, HH.mm WIB` with Indonesian month abbreviations (Jan Feb Mar Apr Mei Jun Jul Agu Sep Okt Nov Des); decimals with comma.
- Upload copy on Beranda step 2: "Foto disimpan utuh tanpa kompresi." and "Bila sinyal putus, tekan Coba Lagi." (no resume promise).
- NDVI class colours where shown (landing illustration): Sangat Sehat `#1a9850`, Sehat `#91cf60`, Kurang Sehat `#fee08b`, Rusak `#d73027`, Non Vegetasi `#8c8c8c`, always with their names.
- Legal document versions are `cli.SETTINGS["legal_versions"]` (`2026-12-07` for `privacy_notice`, `terms_of_use`, `cookie_policy`); each legal page prints its version.
- JS per page <= 200 KB gzipped (no Leaflet in M5a).
- Install nothing; write nothing on C:; ask Devan before starting PostgreSQL or uvicorn. Commands (prefix every shell command with `export TEMP=E:/tmp TMP=E:/tmp;`):
  - pytest: `cd backend && venv/Scripts/python -m pytest -q tests/test_frontend_pages.py`
  - node: `cd frontend && node --test`
  - lint: `cd frontend && node_modules/.bin/eslint .`

## Review Focus

1. A farmer on a rural phone loses signal and taps Masuk / Buat Akun / Simpan: the form keeps every typed value and shows "Tidak ada koneksi internet. Periksa data seluler atau Wi-Fi, lalu coba lagi." beside the form, never a blank page or "Failed to fetch". Tests: `api offline -> ApiError offline` (M5a.3); offline walk-through with the server stopped (M5a.12 Step 6).
2. A crafted link `/auth/login?next=//evil.example` or `?next=https://evil.example` sends the user to `/app/dasbor` after login, never off-site. Tests: `safeNext rejects external and non-app targets` (M5a.3); login and verify pages use only `safeNext` (M5a.6 Step 3).
3. A Mitra Industri pastes the WhatsApp code as "123 456" or "123-456", or the phone keyboard autofills it into the first box: all six boxes fill and the code submits; letters are ignored. Tests: `parseCode` (M5a.3); paste walk-through (M5a.12 Step 5).
4. At 360 px with text size 150% (and at 768 / 1280), no M5a page scrolls sideways and the cookie banner never permanently covers the form's submit button (body gets bottom padding while the banner shows). Test: scroll-width check per page and size (M5a.12 Step 4).
5. The 8-hour session ends while the user is on Profil: the next save sends them to `/auth/login?next=%2Fapp%2Fprofil&sesi=habis` with "Sesi Anda berakhir. Silakan masuk kembali." and, after login, back to Profil. Tests: `api 401 session_expired calls handler` (M5a.3); `test_login_page_copy` asserts the copy (M5a.6); walk-through (M5a.12 Step 6).

---

## Interfaces fixed by this plan

### Backend

```python
# backend/app/pages.py
WEB_ROOT: Path = BACKEND_DIR.parent / "frontend" / "public"
PAGES: dict[str, str]       # public URL -> file under WEB_ROOT, e.g. "/auth/login": "auth/login.html"
APP_PAGES: dict[str, str]   # "/app/..." -> file; served only with a valid session (get_optional_user)
REDIRECTS: dict[str, str]   # 303, e.g. "/app": "/app/dasbor", "/tentang": "/#tentang"
router = APIRouter(include_in_schema=False)  # GET+HEAD per entry; HTML with Cache-Control: no-cache
# APP_PAGES without session -> 303 Location "/auth/login?next=" + quote(path, safe="")
```

`app/main.py` includes `pages.router` after the API routers and mounts `StaticFiles(directory=pages.WEB_ROOT, html=True)` last (unknown paths get `404.html` with status 404). `app/services/codes.py` `LINK_PATH["password_reset"] = "/auth/reset-password"`.

Final route table (each task adds its rows): PAGES `/` index.html, `/komponen` komponen.html, `/legal/privasi|ketentuan|cookie` legal/*.html, `/auth/login|verify-code|register|forgot-password|reset-password` auth/*.html; APP_PAGES `/app/profil` app/profil.html, `/app/dasbor|lahan|unggah|analisis|kelompok` app/segera.html; REDIRECTS `/app` -> `/app/dasbor`, `/tentang` -> `/#tentang`, `/layanan` -> `/#layanan`, `/kontak` -> `/#kontak`, `/panduan-daftar` -> `/auth/register#panduan`.

### Frontend modules (`frontend/public/js/`)

```js
// boot.js (classic script, not a module)
window.sawahkuApplyPrefs(p)   // html.style.fontSize = p.text_scale + '%'; html.classList hc / reduce-motion;
                              // html.dataset.cursor = p.cursor; html.dataset.mode = localStorage 'sawahku_mode' || 'amateur'
                              // runs once at load with localStorage 'sawahku_prefs' (bad JSON -> defaults)
// lib/prefs.js
export const DEFAULT_PREFS = {text_scale: 100, high_contrast: false, cursor: 'normal', reduce_motion: false}
export function normalizePrefs(obj) -> Prefs          // each bad/missing key -> its default; extra keys dropped
export function mergePrefs(server, local) -> {prefs, push}  // server complete -> {server, false}; else {local, push: local != DEFAULT}
export function loadPrefs() -> Prefs                   // localStorage 'sawahku_prefs'
export function savePrefs(p) -> void                   // localStorage + window.sawahkuApplyPrefs
export function applyMode(mode /* 'amateur'|'professional' */) -> void  // html.dataset.mode + localStorage 'sawahku_mode'
// lib/api.js
export class ApiError extends Error { status; code; detail; errors /* [{field, detail, code}] */; body; retryAfter /* number|null */ }
export async function api(path, {method = 'GET', json, form, token} = {}) -> object | null   // null on 204
  // credentials 'same-origin'; json -> Content-Type application/json; form -> FormData as is; token -> Authorization: Bearer
  // network failure -> ApiError(0, 'offline', OFFLINE_MSG); non-JSON error body -> code 'server_error', SERVER_MSG
  // 401 with code unauthorized|session_expired|account_suspended and no token -> unauthorized handler, then throw
export function setUnauthorizedHandler(fn /* (ApiError) => void */) -> void
export const OFFLINE_MSG = 'Tidak ada koneksi internet. Periksa data seluler atau Wi-Fi, lalu coba lagi.'
export const SERVER_MSG = 'Terjadi kesalahan pada server. Coba lagi beberapa saat lagi.'
// lib/format.js
export function formatDateWib(iso) -> string   // '05 Des 2026, 07.40 WIB' (UTC + 7 h, no Intl time zone data)
export function formatDecimal(x, digits = 2) -> string   // '1,25'
export function formatPct(x, digits = 1) -> string       // '78,4%'
export function formatCountdown(seconds) -> string       // 'mm:ss', floor, min 0
// lib/validate.js
export const USERNAME_RE = /^[a-z0-9._]{3,20}$/
export function normalizePhone(raw) -> string | null     // mirrors app/services/passwords.normalize_phone exactly
export function passwordRules(pw) -> {length, upper, lower, digit, symbol}   // symbol = ASCII punctuation (Python string.punctuation)
export function passwordStrength(pw) -> 'lemah' | 'sedang' | 'kuat'          // R57
export function parseCode(text) -> string | null         // strip whitespace and '-'; exactly 6 digits else null
export function safeNext(next) -> string                 // R36; default '/app/dasbor'
// lib/preauth.js   (sessionStorage 'sawahku_preauth', 5 min)
export function savePreauth({token, purpose /* 'login'|'verify_phone' */, masked_phone, full_name, email, next, just_registered}) -> void  // adds sent_at = Date.now()
export function loadPreauth() -> object | null           // null and removed when absent, corrupt or older than 300 000 ms
export function clearPreauth() -> void
// lib/ui.js   (DOM; checked in the browser, not in Node)
export function h(tag, attrs = {}, ...children) -> HTMLElement   // strings -> text nodes; on* keys -> addEventListener
export function icon(name) -> SVGElement   // <svg class="ic" aria-hidden="true" focusable="false"><use href="/img/icons.svg#name">
export function toast(message, kind = 'ok') -> void     // single #toast, role="status" aria-live="polite", 4 s
export function showFieldErrors(form, errors, fieldMap = {}) -> void  // aria-invalid, #<id>-error text, .error-summary
                                                        // "Ada kolom yang perlu diperbaiki" + links, focus first invalid field
export function clearFieldErrors(form) -> void
export function showAlert(el, kind /* 'd'|'w'|'i'|'s' */, title, body = '') -> void   // fills an .alert container, unhides it
export function setBusy(button, busy) -> void           // disabled + aria-busy; label 'Memproses…' while busy
export function confirmLeave(isDirty /* () => boolean */) -> () => void   // beforeunload guard; returns remover
// side effect when document exists: window 'offline'/'online' show/hide a top banner (role="status")
//   "Anda sedang offline. Sawahku butuh data seluler atau Wi-Fi." (AFD 4 Offline state)
// lib/consent.js
export function parseConsentCookie(cookieString) -> object | null   // R54; undoes Starlette quoting (\" and \054 octal)
export async function saveConsent(choice, flags = {}) -> object     // PUT /api/consents/cookies
export function openConsentModal() -> void
// side effect when document exists: banner after the skip link when parseConsentCookie(document.cookie) is null
// components/otp-input.js
export function createOtpInput(container, {onComplete} = {}) -> {value(), clear(), focus()}
// components/password-field.js
export function enhancePasswordField(input, {rules = true} = {}) -> void
// components/crop-dialog.js
export function cropRect(w, h, zoom, panX, panY) -> {sx, sy, size}  // zoom clamped 1..3, pan -1..1
export async function cropAvatar(file) -> Blob | null    // 400x400 JPEG q0.9; null on Batal
// components/tabs.js
export function initTabs(root) -> void                   // ARIA tabs, arrows/Home/End, location.hash sync
// shell.js
export const NAV_ITEMS   // [{key, href, label, icon}] dasbor, lahan, unggah, analisis, kelompok, profil
export function activeItem(pathname) -> string | null
export const ready       // Promise<Profile> from GET /api/me (undefined in Node)
export function setMode(mode) -> Promise<void>           // applyMode, PATCH /api/me {ui_mode}, event 'sawahku:mode'
export function updateProfileUi(profile) -> void         // avatar + name in the top bar
```

`Profile` = the `GET /api/me` body: `id, username, full_name, nickname, domicile, bio, user_type, company_name, role, status, ui_mode, preferences, email, email_verified, phone_verified, masked_phone, avatar_url, password_changed_at, created_at`.

### API routes the frontend calls (all exist; no backend API change)

| Call | Body | Success | Errors (`code`) |
|---|---|---|---|
| `POST /api/auth/register` | `{user_type, full_name, password, age_confirmed, username}` (farmers) or `{…, email, phone, company_name}` (mitra) | 201 farmer `{access_token, token_type, user}` + cookie; 201 mitra `{pre_auth_token, masked_phone, email}` | 422 `validation_error` + `errors[]` (`age_not_confirmed`, `password_*`, `username_invalid`, `email_invalid`, `phone_invalid`, `company_name_required`, pydantic `missing`/`string_too_long`); 409 `username_taken`/`email_taken`/`phone_taken`/`conflict`; 429 `rate_limited`; 503 `send_failed` |
| `POST /api/auth/login` | `{identifier, password}` (identifier trimmed, not lower-cased) | 200 `{access_token, …}` + cookie, or 200 `{pre_auth_token, masked_phone, full_name, email}` (mitra, untrusted device) | 401 `invalid_credentials`; 423 `account_locked` + `Retry-After`; 403 `account_suspended`; 403 `account_pending` + `pre_auth_token`, `masked_phone`; 429 `rate_limited`/`code_limit`; 503 |
| `POST /api/auth/login/verify` (Bearer pre-auth `login`) | `{code, trust_device}` | `{access_token, …}` + cookie | 400 `code_invalid`/`code_expired`/`code_attempts`; 401 `unauthorized` |
| `POST /api/auth/verify-phone` (Bearer pre-auth `verify_phone`) | `{code}` | `{access_token, …}` + cookie | as above |
| `POST /api/auth/code/resend` (Bearer) | `{channel: 'whatsapp'|'email'}` | `{channel, destination}` (masked) | 400 `email_unverified`/`phone_missing`; 429 `code_cooldown`/`code_limit`/`rate_limited`; 503; 401 |
| `POST /api/auth/password/forgot` | `{identifier}` | `{sent: 'whatsapp'|'email', masked}` or `{sent: null, detail}` | 429; 503 |
| `POST /api/auth/password/reset` | `{identifier, new_password, code}` or `{…, token}` | `{detail}` | 422 `validation_error` (`new_password`); 400 `code_*`/`link_invalid` |
| `POST /api/auth/logout` | – | 204, cookie cleared | – |
| `GET /api/me` | – | `Profile` | 401 `unauthorized`/`session_expired`/`account_suspended` |
| `PATCH /api/me` | changed keys of `full_name, username, nickname, domicile, bio, user_type, company_name, ui_mode` | `Profile` | 422 `validation_error` (`required`, `username_invalid`, `company_name_required`), 422 `mitra_needs_contact`, 409 `username_taken` |
| `POST /api/me/avatar` | multipart `file` | `Profile` | 413 `too_large`; 422 `avatar_type` |
| `DELETE /api/me/avatar` | – | 204 | – |
| `GET /api/me/avatar/{400,96}` | – | image/webp (used as `avatar_url`) | 404 |
| `POST /api/me/contact` | `{email}` or `{phone}` | `{sent, masked}` | 422 `contact_required`/`phone_invalid`/`email_invalid`; 409 `*_taken`; 429; 503 |
| `POST /api/me/contact/verify` | `{email|phone, code}` | `Profile` | 400 `code_*`; 409 `*_taken` |
| `POST /api/me/password` | `{current_password, new_password}` | `{access_token, …}` + new cookie | 400 `wrong_password`; 422 `validation_error` (`new_password`) |
| `PUT /api/me/preferences` | `{text_scale, high_contrast, cursor, reduce_motion}` (all four) | `Profile` | 422 |
| `GET /api/me/export` | – | JSON attachment (plain `<a download>`) | 401 |
| `POST /api/me/delete-request` | – | 202 `{detail}` | – |
| `GET /api/consents/cookies` | – | `{functional, analytics, marketing, choice, version, date}` or `{choice: null}` | – |
| `PUT /api/consents/cookies` | `{choice: 'accept_all'|'reject_non_essential'|'custom', functional?, analytics?, marketing?}` | same shape; sets `sawahku_consent` | 500 `server_error` |

`GET /api/auth/verify-email` is opened from the email and redirects to `/?email_verified=1|0`; Beranda shows the matching toast.

---

### Task M5a.1: Web root, page routes, legacy move, test harnesses

**Files:**
- Create: `backend/app/pages.py`, `frontend/public/index.html` (skeleton: charset, viewport and title only, `<h1>Sawahku</h1>`, link `/lama/`), `frontend/public/404.html` ("Halaman tidak ditemukan", links `/` and `/auth/login`), `frontend/public/app/segera.html` (skeleton `<main id="main">`), `backend/tests/test_frontend_pages.py`
- Move (`git mv`, contents unchanged): `frontend/index.html`, `app.js`, `auth.js`, `style.css`, `login.html`, `login.css` -> `frontend/public/lama/`
- Modify: `backend/app/main.py` (include `pages.router`; mount `pages.WEB_ROOT`; docstring paths), `backend/app/services/codes.py:24` (`LINK_PATH`), `frontend/package.json` (`"type": "module"`, script `"test": "node --test"`), `frontend/eslint.config.js` (ESM; `public/js/**` module + browser globals, `public/js/boot.js` script, `tests/**` and the config node globals, ignore `public/lama/**` and `node_modules/**`; rules `no-dupe-keys`, `no-redeclare`, `no-undef`, `no-unused-vars` as errors and `no-restricted-syntax` banning `AssignmentExpression[left.property.name=/^(innerHTML|outerHTML)$/]` and `CallExpression[callee.property.name='insertAdjacentHTML']`)

**Interfaces:**
- Produces: `pages.WEB_ROOT`, `PAGES = {"/": "index.html"}`, `APP_PAGES = {"/app/dasbor": "app/segera.html"}`, `REDIRECTS = {"/app": "/app/dasbor"}`, `router` (section above). Test helpers in `test_frontend_pages.py`: `parse(file: str) -> Page` (stdlib `HTMLParser` collecting tags with attributes, ancestors, text, head scripts) and `ALL_FILES = sorted(set(PAGES.values()) | set(APP_PAGES.values()))`.

- [ ] **Step 1: Failing tests** (`test_frontend_pages.py`)
  - `test_public_pages_served`: every `PAGES` path -> 200, `text/html`, `'<html lang="id">'` in body, `no-cache` in `Cache-Control`; `HEAD` -> 200.
  - `test_app_page_redirects_to_login`: `GET /app/dasbor` (`follow_redirects=False`) -> 303, `Location == "/auth/login?next=%2Fapp%2Fdasbor"`.
  - `test_app_page_with_session`: `client.cookies.set(SESSION_COOKIE, create_session_token(user))` -> 200; same user with `status="suspended"` -> 303.
  - `test_redirects`: every `REDIRECTS` item -> 303 to its target.
  - `test_unknown_path_404_page`: `GET /tidak-ada` -> 404 and `"Halaman tidak ditemukan"` in body.
  - `test_legacy_frontend_moved`: `/lama/` -> 200 containing `app.js`; `/lama/app.js` -> 200.
  - `test_tooling_not_served`: `/package.json`, `/eslint.config.js`, `/node_modules/eslint/package.json` -> 404.
  - `test_reset_link_points_to_page`: `codes.LINK_PATH["password_reset"] == "/auth/reset-password"`.
  - Parametrized over `ALL_FILES` (read from disk): `test_html_basics` (`lang="id"`, non-empty `<title>`, viewport without `maximum-scale`/`user-scalable`), `test_local_assets_exist` (each `src`/`href` starting `/` with a file extension, minus query/fragment, exists under `WEB_ROOT`), `test_no_third_party_assets` (no `script[src]`, `link[href]`, `img[src]`, `source[src]` starting `http:`, `https:` or `//`), `test_inputs_labelled` (every `input` except hidden/submit/button, `select`, `textarea` has a `label[for]` match, a `label` ancestor, `aria-label` or `aria-labelledby`), `test_images_have_alt`, `test_buttons_named` (text or `aria-label`), `test_password_forms_post` (a `form` containing `input[type=password]` has `method="post"`).
- [ ] **Step 2:** Run the pytest command: FAIL (`app.pages` missing).
- [ ] **Step 3:** Implement `pages.py` and the moves. Handlers are created in a loop over the three dicts with `router.add_api_route(path, endpoint, methods=["GET", "HEAD"])`; app-page endpoint takes `request: Request, db: Session = Depends(get_db)` and calls `get_optional_user(request, db)`.
- [ ] **Step 4:** Run pytest file + `tests/test_smoke.py tests/test_password_reset.py`: PASS. `node_modules/.bin/eslint .`: clean (no files yet besides config).
- [ ] **Step 5:** Commit `feat(web): serve frontend/public with clean page routes; old frontend moves to /lama/`.

### Task M5a.2: Design tokens, base components, accessibility preferences

**Files:**
- Create: `frontend/public/css/tokens.css`, `css/base.css`, `js/boot.js`, `js/lib/prefs.js`, `img/icons.svg` (symbols `home map upload clock users user logout menu x eye eye-off check alert info`, Lucide-style 24px strokes as in the wireframe), `img/logo.svg`, `img/cursor-large.svg` (32 px arrow), `img/cursor-xlarge.svg` (48 px), `komponen.html` (every base component in default, focus, disabled and error state; `noindex`); `frontend/tests/contrast.test.js`, `frontend/tests/prefs.test.js`
- Modify: `backend/app/pages.py` (`"/komponen"`), `frontend/public/index.html` and `app/segera.html` (full required head), `backend/tests/test_frontend_pages.py` (`test_boot_script_first`)

**Interfaces:**
- Produces: tokens in `:root { … }` and overrides in `html.hc { … }` (blocks spelled exactly so; the contrast test parses them): `--c-primary #1B5E35`, `--c-primary-deep #12331F`, `--c-primary-tint #E0F0E3`, `--c-bg #F6F6F2`, `--c-surface #FFFFFF`, `--c-ink #212624`, `--c-muted #5A625D`, `--c-line #D1D6D1` (decorative only), `--c-control #7A827C` (input/checkbox/switch borders), `--c-focus #12331F`, `--c-focus-on-dark #F0B400`, `--c-on-dark #D6E3D9`, `--c-danger #A82A1C`, `--c-danger-bg #FCE6E1`, `--c-warn #8C5C05`, `--c-warn-bg #FCF2D6`, `--c-info #1F4E79`, `--c-info-bg #E4EEF8`, `--ndvi-ss/sh/ks/rk/nv` (Global Constraints); `html.hc`: `--c-ink #000000`, `--c-muted #1F1F1F`, `--c-bg #FFFFFF`, `--c-line #000000`, `--c-control #000000`, `--c-primary #0B3B20`, `--c-focus #000000`, focus width 4px. Type `--fs-xs .875rem`, `--fs-1 1rem`, `--fs-2 1.25rem`, `--fs-3 1.5rem`, `--fs-4 2rem`, `--fs-5 2.5rem`; spacing `--sp-1 … --sp-12` on a .25rem step; radius `--r-sm 6px`, `--r 8px`, `--r-lg 12px`; z-index `--z-banner 1100`, `--z-drawer 1200`, `--z-toast 1400` (above Leaflet's 1000); `--dur 150ms` (0 under `html.reduce-motion` and `prefers-reduced-motion`); font stack `"Plus Jakarta Sans", system-ui, -apple-system, "Segoe UI", Roboto, sans-serif` (R50). Dark surfaces carry class `.on-dark` (switches `--c-focus` to `--c-focus-on-dark`).
- Base classes (`base.css`): `.btn` (`.sec`, `.danger`, `.full`; min-height 3rem), `.f` label, `.inp` wrapper, `.help`, `.help.err`, `.chk`, `.seg` (radio-based segmented control), `.switch` (`input[type=checkbox][role=switch]`), `.card`, `.alert.d|.w|.i|.s` (`[hidden]` hides), `.badge.ok|.no`, `.toast`, `dialog.modal` (full-screen sheet below 768 px), `.tabs` (`[role=tablist]` buttons stack full-width below 768 px), `.error-summary`, `.skip` link, `.visually-hidden`, `:focus-visible { outline: 3px solid var(--c-focus); outline-offset: 2px }`, `html[data-cursor=large|xlarge] *` cursor images, `html.reduce-motion *` no transitions/animations.
- `boot.js`, `prefs.js`: section above.

- [ ] **Step 1: Failing tests**
  - `contrast.test.js` (WCAG relative-luminance formula inside the test): from `:root` text pairs >= 4.5: ink/bg, ink/surface, muted/bg, muted/surface, muted/primary-tint, primary/surface, primary/bg, surface/primary, danger/danger-bg, warn/warn-bg, info/info-bg, on-dark/primary-deep; UI pairs >= 3: control/surface, control/bg, focus/surface, focus/bg, focus-on-dark/primary-deep; from `html.hc` >= 7: ink/surface, muted/surface, primary/surface.
  - `prefs.test.js`: `normalizePrefs({text_scale: 125, high_contrast: true, cursor: 'large', reduce_motion: true})` deep-equals itself; `normalizePrefs({text_scale: 130, cursor: 'huge', x: 1})` -> `DEFAULT_PREFS`; `normalizePrefs(null)` -> `DEFAULT_PREFS`; `mergePrefs({}, local150)` -> `{prefs: local150, push: true}`; `mergePrefs(serverFull, local150)` -> `{prefs: serverFull, push: false}`; `mergePrefs({}, DEFAULT_PREFS).push === false`; `loadPrefs()` with `globalThis.localStorage = {getItem: () => '{bad'}` -> `DEFAULT_PREFS`.
  - `test_boot_script_first` (pytest, all files): the first `<script>` in `<head>` has `src="/js/boot.js"` and no `type`, `defer` or `async`.
- [ ] **Step 2:** `node --test` and the pytest command: FAIL.
- [ ] **Step 3:** Implement. `prefs.js` imports nothing; `savePrefs` calls `window.sawahkuApplyPrefs` only when `window` exists.
- [ ] **Step 4:** `node --test`, pytest, eslint: PASS/clean. The visual check of `/komponen` happens in M5a.12 Step 4.
- [ ] **Step 5:** Commit `feat(web): design tokens, base components and accessibility preferences`.

### Task M5a.3: Shared libraries

**Files:**
- Create: `frontend/public/js/lib/api.js`, `format.js`, `validate.js`, `preauth.js`, `ui.js`; `frontend/tests/api.test.js`, `format.test.js`, `validate.test.js`, `preauth.test.js`

**Interfaces:** Produces the `api`, `format`, `validate`, `preauth`, `ui` exports listed above.

- [ ] **Step 1: Failing tests** (`globalThis.fetch` replaced by a stub returning `new Response(...)`)
  - `api returns json`: request made with `credentials: 'same-origin'`; `json` body sent as string with `Content-Type: application/json`; result is the parsed body. `api 204 returns null`.
  - `api error carries code, detail, errors, retryAfter`: 423 `{detail: 'Akun dikunci…', code: 'account_locked'}` + `Retry-After: 299` -> rejects `ApiError` with `status 423`, `code 'account_locked'`, `retryAfter 299`; 422 with `errors` -> `err.errors` equals them; `err.body` is the whole body.
  - `api offline -> ApiError offline`: fetch rejects `TypeError` -> `status 0`, `code 'offline'`, `detail === OFFLINE_MSG`.
  - `api non-json error`: 502 `text/html` -> `code 'server_error'`, `detail === SERVER_MSG`.
  - `api 401 session_expired calls handler`: handler spy called once with the error, error still thrown; same 401 with `token` option -> not called; 401 `invalid_credentials` -> not called.
  - `api token sends bearer`; `api form leaves content-type unset`.
  - `format`: `formatDateWib('2026-12-05T00:40:00Z') === '05 Des 2026, 07.40 WIB'`; `formatDateWib('2026-12-31T17:30:00Z') === '01 Jan 2027, 00.30 WIB'`; `formatDateWib('2026-08-01T00:00:00Z')` contains `'Agu'`; `formatDecimal(1.25) === '1,25'`; `formatPct(78.4) === '78,4%'`; `formatCountdown(299) === '04:59'`; `formatCountdown(-3) === '00:00'`.
  - `validate`: `USERNAME_RE` accepts `budi_01`, `pak.tris`; rejects `Bu`, `budi!`, 21 chars. `normalizePhone`: `'0812-3456-7890'` and `'+62 812 3456 7890'` and `'6281234567890'` -> `'+6281234567890'`; `'08123'`, `'+6208123456789'`, `'abc'` -> `null`. `passwordRules('Rahasia#123')` all true; `passwordRules('abc')` only `lower`. `passwordStrength`: `'abc'` lemah, `'rahasia#12345'` lemah, `'Rahasia#123'` sedang, `'Rahasia#12345'` kuat. `parseCode`: `'123456'`, `' 123 456 '`, `'123-456'` -> `'123456'`; `'12345'`, `'12a456'`, `'1234567'` -> `null`. `safeNext rejects external and non-app targets`: `'/app/profil#keamanan'` and `'/app/lahan?x=1'` kept; `null`, `''`, `'//evil.example'`, `'https://evil.example'`, `'/\\evil'`, `'/app/../auth/login'`, `'/auth/login'`, `'/app'` -> `'/app/dasbor'`.
  - `preauth`: round trip with a stub `sessionStorage`; `Date.now` + 300 001 ms -> `loadPreauth() === null` and the key is removed; corrupt JSON -> `null`.
- [ ] **Step 2:** `node --test`: FAIL.
- [ ] **Step 3:** Implement. `safeNext` keeps only values matching `^/app/[A-Za-z0-9\-_/#?=&.%]*$` that contain neither `//`, `\` nor `..`. `normalizePhone` mirrors the Python steps (strip spaces and `-`; `+62` -> `62`; leading `0` -> `62`; full match `62[1-9][0-9]{7,12}`; prefix `+`). `ui.showFieldErrors` maps an API field name to an input by `fieldMap[field] || field` (the input's `name`), error text into `#<input id>-error` linked by `aria-describedby`.
- [ ] **Step 4:** `node --test`, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): api client, formatting, validation and UI helpers`.

### Task M5a.4: Beranda and legal pages

**Files:**
- Create: `frontend/public/css/public.css` (public nav, hero, bands, footer, legal layout with side menu, auth two-panel layout used by M5a.6-8), `legal/privasi.html`, `legal/ketentuan.html`, `legal/cookie.html` (static content; controls wired in M5a.5), `js/pages/public.js`
- Modify: `frontend/public/index.html` (full Beranda), `backend/app/pages.py` (three legal pages; REDIRECTS `/tentang`, `/layanan`, `/kontak`), `backend/tests/test_frontend_pages.py`

**Interfaces:**
- Consumes: tokens/base (M5a.2), `ui.toast` (M5a.3).
- Produces: public header (logo, links Beranda `/`, Tentang `/#tentang`, Layanan `/#layanan`, Panduan Daftar `/auth/register#panduan`, Kontak `/#kontak`; buttons Masuk `/auth/login`, Daftar `/auth/register`) and footer (Situs links; Legal: Kebijakan Privasi `/legal/privasi`, Ketentuan Penggunaan `/legal/ketentuan`, Preferensi Cookie `/legal/cookie`, Bantuan `/#kontak`) copied into every public, auth and legal page (dark surfaces carry `.on-dark`); `js/pages/public.js` (entry for Beranda and legal pages).

- [ ] **Step 1: Failing tests**
  - `test_footer_links_on_public_pages` (parametrized over `PAGES` minus `/komponen`): hrefs `/legal/privasi`, `/legal/ketentuan`, `/legal/cookie`, `/#kontak` present.
  - `test_legal_pages_show_seed_versions`: privasi contains `cli.SETTINGS["legal_versions"]["privacy_notice"]`, ketentuan `terms_of_use`, cookie `cookie_policy`; each contains `"Terakhir diperbarui"` and links to the other two legal pages.
  - `test_legal_pages_cover_required_sections`: privasi contains `"UU No. 27 Tahun 2022"`, `"Data yang kami kumpulkan"`, `"Tujuan pemrosesan"`, `"Penyimpanan dan keamanan"`, `"Berbagi dengan pihak ketiga"`, `"tidak menjual"`, `"Esri"`, `"OpenStreetMap"`, `"WhatsApp"`, `"Hak Anda"`, `"Kontak pelindungan data"`; ketentuan contains `"Kelayakan"`, `"21 tahun"`, `"Larangan penggunaan"`, `"Hak kekayaan intelektual"`, `"lisensi non-eksklusif"`, `"Batasan tanggung jawab"`, `"perkiraan"`, `"Pengakhiran"`, `"Hukum yang berlaku"`, `"musyawarah"`, `"Pengadilan Negeri Jember"`; cookie contains `"Wajib"`, `"Selalu Aktif"`, `"Fungsional & Preferensi"`, `"Analitik & Kinerja"`, `"Pemasaran & Penargetan"`.
  - `test_landing_copy`: `index.html` contains `"Foto disimpan utuh tanpa kompresi."`, `"Bila sinyal putus, tekan Coba Lagi."`, `"di atas 21 tahun"`, ids `tentang`, `layanan`, `cara`, `kontak`, and all five class names with their colours.
- [ ] **Step 2:** pytest: FAIL.
- [ ] **Step 3:** Implement following wireframe screen 01 (hero with eyebrow, h1 "Lihat kesehatan padi Anda dari foto drone biasa", CTA "Daftar Gratis" / "Lihat Cara Kerja", the aerial plot illustration as **inline static SVG** with the floating "Luas efektif 78,4%" card labelled "contoh", facts band, Cara kerja 3 steps with step 2 copy per R39, "Satu akun, dua cara melihat" (Amatir/Profesional cards = `#layanan`), Tentang (`#tentang`: TA research, RGB -> synthetic NDVI, Jember), guide band -> `/auth/register#panduan`, Kontak (`#kontak`, R53)). Legal pages: side menu of the three pages (`aria-current="page"`), numbered `<h2>` sections covering FR-015 in plain Indonesian; privasi lists data categories (identity; contact and company only for Mitra Industri or farmers who add them; account/auth incl. trusted devices; fields and drone photos incl. GPS/EXIF; technical data and necessary cookies), states "no KTP/NIK, no tanggal lahir", names every recipient (hosting, Esri and OpenStreetMap tiles, WhatsApp provider, email provider), rights mapped to Profil actions ("Unduh data saya", edit, "Minta hapus akun"). `public.js`: read `?email_verified=1|0` -> toast "Email berhasil diverifikasi." / "Tautan verifikasi tidak valid atau sudah kedaluwarsa.", then `history.replaceState` without the query.
- [ ] **Step 4:** pytest, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): Beranda and legal pages`.

### Task M5a.5: Cookie banner, preferences modal and cookie page

**Files:**
- Create: `frontend/public/js/lib/consent.js`, `js/pages/cookie.js`; `frontend/tests/consent.test.js`
- Modify: `css/base.css` (banner, category rows), `js/pages/public.js` (`import '../lib/consent.js'`), `legal/cookie.html` (status line + form slot, module `cookie.js`)

**Interfaces:**
- Consumes: `api`, `ui.h`, `ui.toast`, `format.formatDateWib`.
- Produces: `consent.js` exports (section above). Banner: `<section class="cookie-banner on-dark" role="region" aria-label="Persetujuan cookie">` inserted right after the `.skip` link (or as body's first child), text "Sawahku memakai cookie wajib agar situs berjalan (sesi masuk dan pilihan tampilan). Cookie lain hanya dipakai bila Anda setuju." + link Preferensi Cookie; three equal-size buttons "Terima Semua", "Tolak Non-Esensial", "Atur Preferensi" (one row from 768 px, stacked full-width below); while shown `document.body.style.paddingBottom` = banner height (ResizeObserver). Modal `dialog.modal` "Preferensi Cookie": Wajib ("Selalu Aktif", checked + disabled switch), Fungsional & Preferensi, Analitik & Kinerja, Pemasaran & Penargetan (switches off by default, each with a one-line Indonesian description), buttons "Simpan Preferensi" (`custom` + flags) and "Terima Semua"; focus returns to the opener on close. Cookie page: "Pilihan Anda: belum memilih" or "Pilihan Anda: <Terima Semua|Tolak Non-Esensial|Pilihan sendiri> · disimpan <formatDateWib(date)>" from `GET /api/consents/cookies`, the same switches and "Simpan Preferensi".

- [ ] **Step 1: Failing tests** (`consent.test.js`)
  - `parseConsentCookie handles Starlette-quoted value`: input `'x=1; sawahku_consent="{\\"functional\\":false\\054\\"analytics\\":false\\054\\"marketing\\":false\\054\\"choice\\":\\"reject_non_essential\\"\\054\\"version\\":\\"2026-12-07\\"\\054\\"date\\":\\"2026-12-08T01:02:03+00:00\\"}"'` (exactly what Starlette 1.3 `set_cookie` emits) -> `{functional: false, analytics: false, marketing: false, choice: 'reject_non_essential', version: '2026-12-07', date: '2026-12-08T01:02:03+00:00'}`.
  - also unquoted plain JSON value -> parsed; no cookie, bad JSON, `choice: 'maybe'`, a non-boolean flag, missing `version`, value longer than 1024 chars -> `null`.
- [ ] **Step 2:** `node --test`: FAIL.
- [ ] **Step 3:** Implement. Unquote: strip surrounding `"`, replace `\\([0-7]{3})` with the octal char, then `\\(.)` with the char; then the same checks as `consents._cookie_consent`. Buttons map to `saveConsent('accept_all')`, `saveConsent('reject_non_essential')`, modal save `saveConsent('custom', flags)`; on success remove banner and padding, toast "Pilihan cookie disimpan."; on `ApiError` keep the banner and toast `err.detail`.
- [ ] **Step 4:** `node --test`, pytest, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): cookie banner, preferences modal and cookie page`.

### Task M5a.6: Masuk and Verifikasi Kode

**Files:**
- Create: `frontend/public/auth/login.html`, `auth/verify-code.html`, `js/pages/login.js`, `js/pages/verify-code.js`, `js/components/otp-input.js`
- Modify: `backend/app/pages.py` (`/auth/login`, `/auth/verify-code`), `backend/tests/test_frontend_pages.py`, `css/public.css` (OTP boxes)

**Interfaces:**
- Consumes: `api`, `ApiError`, `safeNext`, `parseCode`, `formatCountdown`, `savePreauth`/`loadPreauth`/`clearPreauth`, `ui.*`, consent side effect.
- Produces: `createOtpInput` (reused by M5a.8, M5a.10); login query flags `?next=`, `?sesi=habis`, `?reset=1` (set by M5a.8, M5a.9).

- [ ] **Step 1: Failing tests**
  - `test_login_page_copy`: contains `"Masuk ke Sawahku"`, label `"Nama pengguna atau email"` bound to an input with `autocomplete="username"`, password input `autocomplete="current-password"`, button `"Masuk"`, links `/auth/forgot-password` ("Lupa kata sandi?") and `/auth/register`, and the hidden alert texts `"Sesi Anda berakhir. Silakan masuk kembali."` and `"Kata sandi berhasil diubah. Silakan masuk."`.
  - `test_verify_page_copy`: contains `"Verifikasi Kode"`, `"Verifikasi & Masuk"`, `"Percayai perangkat ini selama 30 hari"`, `"Kirim ulang"`, `"Kirim kode lewat email"`, `"Bukan Anda?"`, link `/auth/login` ("Kembali ke Login"), an element `id="otp"` (OTP slot).
- [ ] **Step 2:** pytest: FAIL.
- [ ] **Step 3: Implement** (layout: wireframe screen 02, two panels from 1024 px, art panel hidden below 768 px).
  - `login.js`: empty field -> alert d "Nama pengguna/email atau kata sandi belum diisi" / "Isi keduanya, lalu tekan Masuk lagi."; `POST /api/auth/login`. Response with `pre_auth_token` -> `savePreauth({token, purpose: 'login', masked_phone, full_name, email, next})`, go to `/auth/verify-code`; else `location.assign(safeNext(next))`. `account_locked` -> alert d "Akun dikunci sementara" / "Terlalu banyak percobaan masuk. Coba lagi dalam <mm:ss> menit, atau atur ulang kata sandi." (link `/auth/forgot-password`), countdown from `retryAfter` ticking each second, submit disabled until 0. `account_pending` -> `savePreauth({token: err.body.pre_auth_token, purpose: 'verify_phone', masked_phone: err.body.masked_phone, next})`, go to verify. Any other error -> alert d with `err.detail`. Inputs keep their values on every error.
  - `otp-input.js`: `<fieldset><legend>Kode verifikasi (6 angka)</legend>` + six `input` (`inputmode="numeric"`, `maxlength="1"`, `pattern="[0-9]"`, `aria-label="Angka ke-N dari 6"`, first has `autocomplete="one-time-code"`); typing a digit moves forward; Backspace on empty moves back; ArrowLeft/Right move; `paste` and multi-character `input` run `parseCode` and fill all six; `onComplete(code)` when full.
  - `verify-code.js`: no pre-auth -> alert w "Waktu verifikasi habis. Silakan masuk lagi." with link, form hidden. Shows "Kode dikirim ke WhatsApp <masked_phone>" (+ "<full_name> · <email>" for `login`), toast "Akun dibuat. Kode verifikasi dikirim ke nomor HP Anda." when `just_registered`. Trust checkbox only for `login`. Submit: fewer than 6 digits -> "Kode belum lengkap. Isi keenam angka kode, lalu tekan Verifikasi."; `login` -> `POST /api/auth/login/verify {code, trust_device}`, `verify_phone` -> `POST /api/auth/verify-phone {code}`, both with `token`; success -> `clearPreauth()`, `location.assign(safeNext(p.next))`; `code_*` -> alert d `err.detail`, clear and focus the boxes; 401 -> the "Waktu verifikasi habis" state. "Kirim ulang" disabled with label "Kirim ulang (mm:ss)" until 60 s after `sent_at`; `POST /api/auth/code/resend {channel}` -> toast "Kode terkirim ke <destination>", reset `sent_at`; errors -> alert with `err.detail`. "Bukan Anda?" -> `clearPreauth()`, `/auth/login`.
- [ ] **Step 4:** pytest, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): Masuk and Verifikasi Kode pages`.

### Task M5a.7: Registrasi Akun with guide

**Files:**
- Create: `frontend/public/auth/register.html`, `js/pages/register.js`, `js/components/password-field.js`
- Modify: `backend/app/pages.py` (`/auth/register`; REDIRECTS `/panduan-daftar`), `backend/tests/test_frontend_pages.py`, `css/public.css`

**Interfaces:**
- Consumes: `api`, `USERNAME_RE`, `normalizePhone`, `passwordRules`, `passwordStrength`, `savePreauth`, `ui.*`.
- Produces: `enhancePasswordField` (reused by M5a.8, M5a.11): adds after the input's `.inp` a toggle button (visible text "Tampilkan"/"Sembunyikan", `aria-pressed`, `aria-controls`), and when `rules` is true a meter `<p id="<id>-meter" aria-live="polite">Kekuatan kata sandi: Lemah|Sedang|Kuat</p>` with a three-step bar and `<ul id="<id>-rules">` items "Minimal 8 karakter", "Huruf besar (A–Z)", "Huruf kecil (a–z)", "Angka (0–9)", "Simbol (mis. # ! @)", each with a ✓/✗ icon and `data-ok`; both ids appended to the input's `aria-describedby`.

- [ ] **Step 1: Failing tests**
  - `test_register_page_copy`: contains `"Buat Akun Sawahku"`, fieldset legend `"Daftar sebagai"` with radios `value="petani"`, `"kelompok_tani"`, `"mitra_industri"`; inputs named `username`, `full_name`, `password`, `email`, `phone`, `company_name`, checkbox `age_confirmed` labelled `"Saya berusia di atas 21 tahun."`; button `"Buat Akun"`; `"Dengan mendaftar, Anda menyetujui"` followed by links `/legal/ketentuan` and `/legal/privasi`; element `id="panduan"`; `"Hubungi admin lewat WhatsApp (08.00–16.00 WIB) atau minta bantuan ketua kelompok tani"`.
  - `test_register_has_no_birth_date_or_confirm`: no `input[type=date]`, exactly one `input[type=password]`, no input named `ui_mode`.
- [ ] **Step 2:** pytest: FAIL.
- [ ] **Step 3: Implement** (layout: wireframe screen 03 with public header; form + guide side by side from 1024 px, guide under the form below).
  - Role switch: farmers show `username`; Mitra Industri shows `email`, `phone` (help "Contoh: 0812 3456 7890"), `company_name`; hidden groups get `hidden` and their inputs `disabled`. `username`: `autocapitalize="none"`, `spellcheck="false"`, lower-cased on blur.
  - Live validation on blur and 300 ms after typing stops: username (backend message "Nama pengguna 3-20 karakter: huruf kecil, angka, titik, atau garis bawah"), phone ("Nomor telepon tidak valid"), email (`input.validity`, "Alamat email tidak valid"), full name required ("Kolom wajib diisi"), password via the component.
  - Submit: client errors -> `showFieldErrors` (summary "Ada kolom yang perlu diperbaiki", focus first wrong field); age box unticked -> "Anda harus menyatakan berusia 21 tahun atau lebih". `POST /api/auth/register` with only the visible fields + `age_confirmed`. `access_token` in response -> `location.assign('/app/dasbor')`; `pre_auth_token` -> `savePreauth({token, purpose: 'verify_phone', masked_phone, email, just_registered: true})`, go to `/auth/verify-code`. 422 -> `showFieldErrors(err.errors)`; 409 `*_taken` -> field error with `err.detail` plus a "Masuk" link to `/auth/login`; others -> alert d. `confirmLeave` while any field is filled and the form not submitted.
  - Guide `<aside id="panduan" aria-label="Panduan daftar">`, header "Panduan Daftar Langkah demi Langkah", `<details>` steps (first open): 1 "Pilih Daftar sebagai", 2 "Buat nama pengguna" (rule text), 3 "Tulis nama lengkap", 4 "Buat kata sandi" (five rules), 5 "Centang pernyataan usia 21+ lalu tekan Buat Akun", 6 "Khusus Mitra Industri: masukkan kode dari WhatsApp dan buka tautan di email"; help card as tested.
- [ ] **Step 4:** pytest, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): Registrasi Akun with live validation and guide`.

### Task M5a.8: Lupa and Atur Ulang Kata Sandi

**Files:**
- Create: `frontend/public/auth/forgot-password.html`, `auth/reset-password.html`, `js/pages/forgot.js`, `js/pages/reset.js`
- Modify: `backend/app/pages.py` (two pages), `backend/tests/test_frontend_pages.py`

**Interfaces:** Consumes `api`, `createOtpInput`, `enhancePasswordField`, `ui.*`. Uses `sessionStorage['sawahku_reset_identifier']` (never the URL) to carry the identifier.

- [ ] **Step 1: Failing tests**
  - `test_forgot_page_copy`: `"Lupa kata sandi"`, label `"Nama pengguna atau email"`, button `"Kirim"`, text `"Hubungi admin atau ketua kelompok tani"`, link `/auth/reset-password` ("Saya punya kode dari admin").
  - `test_reset_page_copy`: `"Atur Ulang Kata Sandi"`, inputs `identifier`, `new_password` (`autocomplete="new-password"`), element `id="otp"`, button `"Simpan Kata Sandi Baru"`.
- [ ] **Step 2:** pytest: FAIL.
- [ ] **Step 3: Implement.** Forgot: `POST /api/auth/password/forgot {identifier}`; `sent: 'whatsapp'` -> store identifier, go to `/auth/reset-password`; `sent: 'email'` -> alert s "Tautan untuk mengatur ulang kata sandi dikirim ke <masked>. Tautan berlaku 30 menit."; `sent: null` -> alert i with `res.detail`. Reset: read `token` from the query, then `history.replaceState` to drop it; with a token hide the OTP; identifier prefilled from sessionStorage; `POST /api/auth/password/reset {identifier, new_password, code | token}`; success -> clear storage, `location.assign('/auth/login?reset=1')`; 422 -> field errors; 400 -> alert d `err.detail` with link "Minta kode baru" to `/auth/forgot-password`.
- [ ] **Step 4:** pytest, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): forgot and reset password pages`.

### Task M5a.9: App shell

**Files:**
- Create: `frontend/public/js/shell.js`, `css/shell.css`; `frontend/tests/shell.test.js`
- Modify: `frontend/public/app/segera.html` (shell slots + "Segera hadir" content), `backend/app/pages.py` (APP_PAGES `/app/lahan`, `/app/unggah`, `/app/analisis`, `/app/kelompok` -> `app/segera.html`), `backend/tests/test_frontend_pages.py`

**Interfaces:**
- Consumes: `api`, `setUnauthorizedHandler`, `prefs.*`, `clearPreauth`, `ui.h/icon/toast`, consent side effect.
- Produces: `shell.js` exports (section above). App page body contract: `<a class="skip" href="#main">Langsung ke konten utama</a>`, `<div id="shell-nav"></div>`, `<div class="app-col"><header id="shell-top"></header><main id="main" tabindex="-1">…</main></div>`; optional `body[data-title]` (else the active nav label).

- [ ] **Step 1: Failing tests**
  - `shell.test.js`: `activeItem('/app/profil') === 'profil'`; `activeItem('/app/lahan/12') === 'lahan'`; `activeItem('/auth/login') === null`; `NAV_ITEMS.map(i => i.label)` equals `['Dasbor', 'Lahan & Petak', 'Unggah Foto Drone', 'Riwayat Analisis', 'Kelompok Tani', 'Profil & Pengaturan']`.
  - `test_app_pages_have_shell_slots` (parametrized over `APP_PAGES` files): skip link to `#main` with text "Langsung ke konten utama", `id="shell-nav"`, `id="shell-top"`, `<main id="main"`, a `type="module"` script.
  - `test_segera_links_lama`: `segera.html` contains `href="/lama/"` and `"sedang dibangun"`.
- [ ] **Step 2:** `node --test`, pytest: FAIL.
- [ ] **Step 3: Implement** (wireframe screen 04 chrome).
  - From 1024 px: sidebar 15.5rem, `.on-dark`, logo, `<nav aria-label="Menu aplikasi">` list of `NAV_ITEMS` (icon + text, `aria-current="page"` on the active one), spacer, "Keluar" button. Below 1024 px: sidebar hidden; top bar shows "Menu" button (`aria-expanded`, `aria-controls`) opening `<dialog class="drawer" aria-label="Menu aplikasi">` (same nav built from `NAV_ITEMS`, close button "Tutup menu"; closes on link, Esc, backdrop).
  - Top bar: `<h1>` title, mode group `role="group" aria-label="Mode tampilan"` with buttons "Amatir"/"Profesional" (`aria-pressed`), avatar link to `/app/profil` (`aria-label="Profil & Pengaturan"`, 44 px image from `avatar_url` with `alt=""`, else initials).
  - `setUnauthorizedHandler(() => location.assign('/auth/login?next=' + encodeURIComponent(location.pathname + location.hash) + '&sesi=habis'))`.
  - `ready = api('/api/me')`, then `updateProfileUi`, `applyMode(me.ui_mode)`, `mergePrefs(me.preferences, loadPrefs())` -> `savePrefs(prefs)`; `push` -> `PUT /api/me/preferences` (failure ignored).
  - `setMode`: apply at once, `PATCH /api/me {ui_mode}`; failure -> revert and toast `err.detail`; success toast "Mode Amatir aktif." / "Mode Profesional aktif."; dispatch `sawahku:mode` `{detail: {mode}}`.
  - Keluar: `POST /api/auth/logout`, `clearPreauth()`, `location.assign('/auth/login')`.
  - `segera.html`: "Halaman <label> sedang dibangun." + "Sementara itu, pakai tampilan lama:" link `/lama/` + "Tampilan lama memakai halaman masuk sendiri."
- [ ] **Step 4:** `node --test`, pytest, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): app shell with sidebar, drawer and mode toggle`.

### Task M5a.10: Profil & Pengaturan — page, tabs and Profil Publik

**Files:**
- Create: `frontend/public/app/profil.html` (all three tab panels' markup), `js/pages/profil.js`, `js/components/tabs.js`, `js/components/crop-dialog.js`; `frontend/tests/crop.test.js`
- Modify: `backend/app/pages.py` (APP_PAGES `/app/profil`), `backend/tests/test_frontend_pages.py`, `css/shell.css`

**Interfaces:**
- Consumes: `ready`, `updateProfileUi` (M5a.9), `api`, `createOtpInput`, `USERNAME_RE`, `normalizePhone`, `ui.*`.
- Produces: `initTabs`, `cropRect`, `cropAvatar`; panel ids `profil-publik`, `keamanan`, `preferensi` (M5a.11 fills the last two).

- [ ] **Step 1: Failing tests**
  - `crop.test.js`: `cropRect(1000, 500, 1, 0, 0)` -> `{sx: 250, sy: 0, size: 500}`; `(1000, 500, 2, 0, 0)` -> `{sx: 375, sy: 125, size: 250}`; `(1000, 500, 1, 1, 0)` -> `{sx: 500, sy: 0, size: 500}`; `(1000, 500, 2, -1, -1)` -> `{sx: 0, sy: 0, size: 250}`; `(1000, 500, 9, 5, 0)` equals `(1000, 500, 3, 1, 0)`.
  - `test_profil_page_structure`: `role="tablist"` with three `role="tab"` buttons "Profil Publik", "Keamanan & Login", "Preferensi & Tampilan" whose `aria-controls` are `profil-publik`, `keamanan`, `preferensi`; inputs `full_name`, `username`, `nickname`, `domicile`, `bio` (`textarea maxlength="160"`), `select name="user_type"` with options `petani`/`kelompok_tani`/`mitra_industri` ("Petani", "Kelompok Tani", "Mitra Industri"), `company_name`; file input `accept="image/jpeg,image/png,image/webp"`; buttons "Simpan Perubahan" and "Batal".
- [ ] **Step 2:** `node --test`, pytest: FAIL.
- [ ] **Step 3: Implement.**
  - `cropRect`: `size = min(w, h) / zoom`; `sx = (w - size) / 2 * (1 + panX)`; same for `sy`. `cropAvatar`: `dialog.modal` "Potong foto profil" with a 280 px canvas preview, range inputs "Perbesar" (1–3), "Geser kiri–kanan", "Geser atas–bawah" (−1..1), buttons "Terapkan"/"Batal"; image from `createImageBitmap(file, {imageOrientation: 'from-image'})`; output 400x400 JPEG quality 0.9.
  - Profil Publik: fill from `ready`; "Simpan Perubahan" sends only changed keys to `PATCH /api/me`, then `updateProfileUi` + toast "Profil disimpan."; 422/409 -> `showFieldErrors`; `mitra_needs_contact` -> alert d `err.detail` next to Role. Choosing Mitra Industri shows `company_name` (required) and, when email or phone is not verified, alert w "Untuk menjadi Mitra Industri, tambahkan dan verifikasi email serta nomor WhatsApp di bagian Kontak terlebih dahulu." and blocks save. Bio counter "<n>/160" (`aria-live="polite"`). "Batal" restores the loaded values. `confirmLeave` while dirty.
  - Avatar: client check type (JPG/PNG/WebP) and size (<= 2 MB) with the backend messages "Foto harus berformat JPG, PNG, atau WebP" / "Ukuran foto maksimal 2 MB"; `cropAvatar` -> `FormData('file', blob, 'avatar.jpg')` -> `POST /api/me/avatar` -> new `avatar_url`; "Hapus foto" -> `DELETE /api/me/avatar`.
  - Kontak: rows Email and WhatsApp with value (email in full, phone as `masked_phone`, or "Belum diisi"), badge "Terverifikasi" / "Belum diverifikasi", buttons "Verifikasi sekarang" (unverified value; email prefilled, phone retyped), "Ubah" / "Tambah". Inline editor: value -> "Kirim kode" -> `POST /api/me/contact` -> "Kode dikirim ke <masked>" + OTP -> "Verifikasi" -> `POST /api/me/contact/verify {email|phone, code}` -> refresh, toast "Email terverifikasi." / "Nomor WhatsApp terverifikasi.".
  - `tabs.js`: one tab panel visible; ArrowLeft/Right, Home, End; `location.hash` selects the tab on load and is updated on change.
- [ ] **Step 4:** `node --test`, pytest, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): Profil & Pengaturan page with Profil Publik, avatar crop and contact verification`.

### Task M5a.11: Keamanan & Login and Preferensi & Tampilan

**Files:**
- Create: `frontend/public/js/pages/profil-keamanan.js`, `js/pages/profil-preferensi.js` (each exports `init(panel, profile)`, called from `profil.js`)
- Modify: `frontend/public/app/profil.html` (panels `keamanan`, `preferensi`), `js/pages/profil.js`, `backend/tests/test_frontend_pages.py`

**Interfaces:** Consumes `api`, `enhancePasswordField`, `prefs.*`, `setMode`, `ui.*`.

- [ ] **Step 1: Failing tests** (`test_profil_security_and_prefs_markup`)
  - keamanan: inputs `current_password` (`autocomplete="current-password"`), `new_password` and `confirm_password` (`autocomplete="new-password"`), button "Perbarui Kata Sandi", link `/auth/forgot-password` "Lupa kata sandi saat ini?", link `href="/api/me/export"` with `download` ("Unduh data saya"), button "Minta hapus akun".
  - preferensi: radios `text_scale` 100/112/125/150, `cursor` normal/large/xlarge ("Normal", "Besar", "Sangat besar"), `ui_mode` amateur/professional ("Amatir", "Profesional"); checkboxes `high_contrast` and `reduce_motion` with `role="switch"`; button "Kembalikan ke bawaan"; sample text "Contoh teks: Padi di Petak C perlu dicek minggu ini.".
- [ ] **Step 2:** pytest: FAIL.
- [ ] **Step 3: Implement.**
  - Password: confirm mismatch -> field error "Kata sandi baru tidak sama. Ketik ulang di kedua kolom."; `POST /api/me/password` -> toast "Kata sandi diperbarui. Perangkat lain sudah dikeluarkan.", form cleared; 400 `wrong_password` -> error on `current_password`; 422 -> `new_password`.
  - "Minta hapus akun": `dialog.modal` "Minta hapus akun?" / "Admin akan menghapus akun dan data Anda. Permintaan ini tidak bisa dibatalkan lewat situs." buttons "Ya, kirim permintaan" / "Batal" -> `POST /api/me/delete-request` -> toast `res.detail`.
  - Preferences apply on every change: `normalizePrefs` -> `savePrefs` -> `PUT /api/me/preferences`; failure -> toast "Tersimpan di perangkat ini, belum tersimpan ke akun.". `ui_mode` -> `setMode`. "Kembalikan ke bawaan" -> `DEFAULT_PREFS` (mode unchanged).
- [ ] **Step 4:** pytest, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): Keamanan & Login and Preferensi & Tampilan tabs`.

### Task M5a.12: Links, responsive and accessibility verification

**Files:** Modify `backend/tests/test_frontend_pages.py` (`test_page_links_resolve`); fixes in M5a files as the checks require.

- [ ] **Step 1: Failing test** `test_page_links_resolve` (all files): every `href` starting `/` without a file extension, minus `#…`/`?…`, is a key of `PAGES`, `APP_PAGES` or `REDIRECTS`, or is `/lama/` or `/api/me/export`.
- [ ] **Step 2:** Run: FAIL on any dangling link, else PASS; fix links.
- [ ] **Step 3:** Full gates: `cd backend && venv/Scripts/python -m pytest -q` (whole suite), `cd frontend && node --test`, `node_modules/.bin/eslint .`; JS budget per page: `cat <page module and every module it imports> | gzip -c | wc -c` < 204800 for each page module.
- [ ] **Step 4: Controller gate (Devan's OK to start PostgreSQL and `venv/Scripts/python -m uvicorn app.main:app`).** In the Browser pane, for `/`, `/komponen`, `/legal/privasi`, `/legal/cookie`, `/auth/login`, `/auth/verify-code`, `/auth/register`, `/auth/forgot-password`, `/app/dasbor`, `/app/profil` (each tab) at 360x800, 768x1024, 1280x800: `document.documentElement.scrollWidth <= innerWidth` is `true`; again at 360x800 after `sawahkuApplyPrefs({text_scale: 150, high_contrast: true, cursor: 'large', reduce_motion: true})`; with the cookie banner showing, the page's primary button can be scrolled fully into view above it. Screenshot each page at 360 and 1280 for Devan.
- [ ] **Step 5: Keyboard and flows.** Tab order follows the visual order with a visible ring on every stop; skip link works; drawer and both modals trap focus, close on Esc and return focus; tabs respond to arrows. Farmer: register -> lands on `/app/dasbor` -> Profil changes text size (applies at once, survives reload) -> mode toggle persists after logout/login. Mitra: register (code read from the uvicorn log, dev console sender) -> verify by pasting "123 456"-style text into the first box -> dashboard; logout; login -> code step -> trust device -> logout/login skips the code.
- [ ] **Step 6: Failure paths.** Stop uvicorn, submit Masuk: offline message, inputs kept (Review Focus 1). Open `/auth/login?next=//evil.example`, log in: lands on `/app/dasbor` (2). On `/app/profil` run `fetch('/api/auth/logout', {method: 'POST'})` in the console, then Simpan: redirected with "Sesi Anda berakhir…", log in, back on `/app/profil` (5). Five wrong passwords: lock alert with a running countdown.
- [ ] **Step 7:** Commit fixes `fix(web): responsive and accessibility pass for M5a`; report to Devan with screenshots and any deviations.

---

## Rulings made while writing this plan

- R35: Web root becomes `frontend/public/`; the old frontend moves there unchanged as `/lama/` (own `login.html`, Bearer token in localStorage) and is deleted in M5b when its screens are replaced. Why: `/` must be Beranda and `package.json`, `node_modules` and tests must stop being served. Cost: during M5a the old screens need their own login at `/lama/login.html`.
- R36: Clean AFD URLs come from the route table `app/pages.py` (FileResponse, `no-cache`); `/app/*` without a valid session -> 303 `/auth/login?next=<path>`; after login only `safeNext` targets (`/app/...`, no `//`, `\`, `..`) are followed. Why: no trailing-slash redirects, no flash of protected pages, no open redirect. Cost: one route row per new page (M5b/M5c).
- R37: M5b pages (Dasbor, Lahan & Petak, Unggah, Riwayat, Kelompok Tani) route to one "Segera hadir" page inside the new shell that links to `/lama/`. Why: complete navigation and a post-login landing page now. Cost: Dasbor is empty until M5b.
- R38: Spec wins over the wireframe for auth and profil: login label "Nama pengguna atau email"; registration per FR-001 (Daftar sebagai, no birth date, no email/phone for farmers, no confirm field, no mode choice, accounts start Amatir); Profil is the `/app/profil` page with three tabs (AFD), not the wireframe's slide-in panel. Why: PRD v1.1 / AFD v1.1 / TRD v0.4 are newer, and TRD 13 forbids collecting birth dates. Cost: visual drift from the wireframe on these screens.
- R39: Beranda step 2 says "Foto disimpan utuh tanpa kompresi. Bila sinyal putus, tekan Coba Lagi." instead of the wireframe's "Unggahan bisa lanjut walau sinyal putus". Why: no resumable upload in v1 (DBD 6). Cost: none.
- R40: "Ingat saya" is not shown: the backend accepts `remember` but ignores it (cookie always 8 h). Why: no control without an effect. Cost: FR-002 item missing until `set_session_cookie` honours it (then add the checkbox).
- R41: No pre-expiry session warning; a 401 `unauthorized`/`session_expired`/`account_suspended` on an app page sends the user to login with `next` and `sesi=habis`. Why: JS cannot read the HttpOnly cookie's expiry and no API reports it. Cost: unsaved input is lost at the 8-hour mark.
- R42: The "email belum diverifikasi" reminder lives in Profil (badge + "Verifikasi sekarang" through `/api/me/contact`), not on the login screen. Why: the login API does not report it and there is no resend-link endpoint. Cost: Mitra users see it only in Profil.
- R43: No CSRF token: same origin, SameSite=Lax HttpOnly cookie, state changes only through POST/PUT/PATCH/DELETE with JSON or multipart. Why: M2 built none and Lax withholds the cookie on cross-site POSTs. Cost: a future state-changing GET would be exposed; M6 may add an Origin check with the CSP.
- R44: The pre-auth token travels from login/register to `/auth/verify-code` in `sessionStorage` (5 min, cleared on success, "Bukan Anda?", logout). Why: AFD has a separate verify page and the API takes it as Bearer only. Cost: an XSS within those 5 minutes could use it for the code step only.
- R45: The top-bar toggle and "default mode after login" are one value, `users.ui_mode`, saved by `PATCH /api/me`. Why: one source of truth, no new column. Cost: no temporary mode that differs from the default.
- R46: Accessibility preferences live in localStorage `sawahku_prefs` and are applied before first paint by the classic script `/js/boot.js` (no inline script, CSP-friendly); on app pages the account's preferences win when set, otherwise the device's are pushed once (`mergePrefs`). Why: TRD 6B (device + `users.preferences`). Cost: logging in on a device with other local settings replaces them with the account's.
- R47: Tablets (768–1023 px) use the phone drawer instead of a collapsible icon rail; Profil keeps ARIA tabs on phones (tab buttons stack full width) instead of an accordion. Why: one markup each, fewer states to test. Cost: small deviation from DBD 4 patterns.
- R48: Light theme plus high-contrast theme only; the wireframe's `light-dark()` dark theme is dropped. Why: DBD 3 lists light + high-contrast tokens only. Cost: none per spec.
- R49: Wireframe colours adjusted for WCAG AA: muted text `#5A625D` (wireframe `#666e69` is 4.44:1 on the green tint), control borders `#7A827C` (`#D1D6D1` stays for decorative borders, 1.47:1), focus ring `#12331F` on light and `#F0B400` only on dark surfaces (yellow on white is 1.87:1). Pinned by `contrast.test.js`. Cost: slightly darker greys than the wireframe.
- R50: Font stack starts with "Plus Jakarta Sans" but no font file ships in M5a: system UI fonts render until Devan approves downloading the OFL WOFF2 files (about 100 KB) into `frontend/public/fonts/`. No Google Fonts link (a third-party request before consent). Cost: system-font look until then.
- R51: Tentang, Layanan and Kontak are Beranda sections and Panduan Daftar is the guide on `/auth/register`; `/tentang`, `/layanan`, `/kontak`, `/panduan-daftar` redirect there. Why: FR-004 content is short. Cost: separate pages later if content grows.
- R52: Lupa/Atur Ulang Kata Sandi (FLOW-03) is part of M5a, and `LINK_PATH["password_reset"]` becomes `/auth/reset-password`. Why: Masuk must link somewhere and M2 built the API; AFD sitemap path. Cost: one extra task; existing test still passes (substring).
- R53: No spec gives the admin WhatsApp/email or a data-protection contact; Kontak and the privacy page say "Kontak pengelola akan diumumkan sebelum situs dibuka untuk umum." Why: no invented personal data. Cost: Devan fills two snippets before public launch (M6 hand-over list).
- R54: The cookie banner shows when `sawahku_consent` is absent or invalid (parsed client-side, including Starlette's quoted cookie format, same checks as `consents._cookie_consent`); a policy-version bump does not re-prompt in v1. Category names are Indonesian only (Wajib, Fungsional & Preferensi, Analitik & Kinerja, Pemasaran & Penargetan). Why: no extra request per page; DBD "zero foreign jargon". Cost: a re-prompt rule is needed if the policy changes.
- R55: Testing without Playwright: Node 24's built-in `node:test` for pure modules, pytest + stdlib `html.parser` for served HTML (lang, labels, alt, button names, assets, no third-party sources, footer links, POST password forms, legal versions = seed, links resolve), and a controller walk-through in the Browser pane at 360/768/1280. Why: Playwright is not installed and would need Devan's OK. Cost: DOM regressions are caught by the manual pass only.
- R56: Table, pagination and breadcrumb components are built in M5b where first used. Cost: none.
- R57: Strength meter: Lemah while any rule is unmet; Sedang when all five are met and length < 12; Kuat at 12+. The common-password list stays server-side only. Cost: a common password shows Sedang/Kuat until the server rejects it on submit.
- R58: Admins land on `/app/dasbor` like everyone; the Admin nav item arrives with M5c. Cost: none in M5a.
- R59: `innerHTML`, `outerHTML` and `insertAdjacentHTML` are banned by ESLint; DOM is built with `ui.h()`/`<template>`. Why: profile text (name, bio) is user input; this rules out XSS by construction. Cost: slightly more verbose DOM code.

## Open questions for Devan

None that change the goal. Items that need Devan's OK when reached: starting PostgreSQL and uvicorn for the browser checks (M5a.12 Step 4), and optionally downloading the Plus Jakarta Sans WOFF2 files (R50).
