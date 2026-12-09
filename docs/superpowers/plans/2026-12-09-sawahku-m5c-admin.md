# Sawahku M5c: Admin Screens Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the admin area from the AFD sitemap (`/admin/users`, `/admin/roles`, `/admin/content`, `/admin/reports`, `/admin/audit-log`) on top of the existing `/api/admin` routes. Admins can search accounts, suspend and restore them, grant or remove admin access, and issue an admin-assisted reset code. They can read a farmer's fields and analyses (read-only, audited), switch the active health-class scheme, edit the system settings the backend actually reads, and view aggregate reports and the audit log.

**Architecture:** Same as M5a/M5b. Admin pages are protected HTML files in `frontend/app/admin/`, served only by new admin-guarded rows in `backend/app/pages.py` (`ADMIN_PAGES`, `ADMIN_DYNAMIC`). No session gives a 303 to login, and a session without the admin role gives a 403 page. Each page has one ES module entry in `js/pages/admin-*.js`. The pure logic (queries, permitted actions, setting forms, labels, report rows, audit text) goes in `js/lib/admin-flow.js` and `js/lib/labels.js` and is tested with `node:test`. The account-action dialogs are one shared component (`js/components/user-actions.js`) used by the list page and the detail page. The shell gets a second nav list for `/admin/*` and an "Admin" entry in the `/app` nav when `me.role === 'admin'`. The backend gains five small additive admin routes. Farmers' data stays read-only.

**Tech Stack:** HTML5, CSS custom properties, vanilla JS (native ES modules, no build step, no framework); FastAPI, SQLAlchemy 2.0; pytest + httpx `TestClient` + stdlib `html.parser`; Node 24 `node:test`; ESLint 9. Nothing new to install.

**Spec:** `D:\Claude Master\DocPrepWeb\`: PRD.txt FR-003, FR-005, personas Admin and Super Admin (lines 94, 125-137, 239); AFD.txt section 1 (sitemap `/admin/...`), FLOW-05 (Admin User & Role Management), section 3 (authorization matrix), section 4 (No-Permission state), section 5 (breadcrumbs on `/admin` sub-pages); TRD.txt section 8 (roles `user | admin` only, admin read-only on farmers' data, every view audited, admin-assisted reset); BSD.txt section 5 (Admin API list), section 2.1 (`audit_logs`). The wireframe has no admin screen, so there is no visual reference. Plans: master `2026-12-08-sawahku-v1-rebuild.md`; M2 `2026-12-08-sawahku-m2-accounts.md` (M2.6, M2.9: the admin API as built); M5b `2026-12-09-sawahku-m5b-app-screens.md` (Interfaces and R60-R92, reused unchanged). The spec wins over the plan; record conflicts in the milestone report. The spec conflicts already found are listed at the end of this plan.

**Precondition:** M5b (through M5b.15) is committed on `rebuild-v1`.

## Global Constraints

- All M5a and M5b Global Constraints apply unchanged. In particular: Indonesian copy; no `innerHTML`/`outerHTML`/`insertAdjacentHTML`; no DOM access at module top level outside `if (typeof document !== 'undefined')`; capture `e.currentTarget` before the first `await`; every dialog uses `ui.openDialog`, with errors inside the dialog through `setError` (R86); pages never replace the children of `#main` and render into their own containers (F25); JS has no colour literals: API colours, or CSS custom properties through `cssVar` (R85); `DD MMM YYYY, HH.mm WIB`; decimal comma; 44x44 px primary controls; no horizontal scroll at 360 px or at 150% text; WCAG 2.2 AA; `table.cards` turns into cards through the `#main` container query below 48rem.
- Admin is read-only on farmers' data. M5c adds no route and no UI control that creates, changes or deletes a farmer's field, subplot, photo, batch, analysis or group. Every admin read of another user's fields or analyses writes an `admin_view` audit row (the existing `_field_for`/`_analysis_for`/... paths, plus the new list route in M5c.1). The pages say so in visible text: "Tampilan ini dicatat di log audit."
- The only admin writes are the ones the backend already offers: `PATCH /api/admin/users/{id}` (`status` active/suspended, `role` user/admin), `POST /api/admin/users/{id}/password-reset`, `PUT /api/admin/settings/{key}` (only the keys in `SETTING_FORMS`, R97), `PUT /api/admin/health-class-schemes/{id}/activate`. Each one asks for confirmation in `ui.openDialog` first.
- No self-registration as admin: `POST /api/auth/register` ignores `role` (existing `test_register_role_ignored`), the register page has no role control (M5c.2 test), and the only ways to make an admin are `python -m app.cli create-admin` and an existing admin's role change.
- A reset code is shown once, inside its dialog only: never in a toast, a live region, the URL, `console`, `sessionStorage` or the DOM after the dialog closes.
- API failures on admin pages: 403 shows `stateCard({kind: 'forbidden', title: 'Akses ditolak', body: 'Halaman ini hanya untuk admin.'})` (`adminState`). Every other error uses `stateForError`.
- List bodies from `/api/admin/*` are already `{items, total, page, limit}`, the same `{items, total}` shape `apiPage` returns. Read them with `api()` and pass `total` to `renderPager` (LIMIT 20; 10 on the detail page's analysis list).
- No new dependency. Backend changes only where a task's Files list says so. Ask Devan before starting PostgreSQL or uvicorn. Prefix every shell command with `export TEMP=E:/tmp TMP=E:/tmp;`:
  - pytest: `cd backend && venv/Scripts/python -m pytest -q <files>`
  - node: `cd frontend && node --test`
  - lint: `cd frontend && node_modules/.bin/eslint .`
- Commits end with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **A farmer types `/admin/users` (or a stale bookmark after being demoted).** Expected: a 403 page in Indonesian with a link back to the Dasbor. The farmer never sees the admin skeleton, never sees a blank page, and is not sent to login. The same happens to `/app/admin/users.html` through the `/app` file fallback. Tests: `test_admin_pages_guard`, `test_app_fallback_hides_admin_files` (M5c.2).
2. **An admin demotes or suspends themselves, or resets another admin's password.** Expected: the button is not offered. If a crafted request is sent anyway, the server's Indonesian error (`self_change`, `forbidden`) shows inside the dialog, never as a toast behind it. Test: `userActions` (M5c.3).
3. **A settings value outside the server's range, such as `max_batch_files: 60`, `otp.ttl_seconds: 30`, or `"1,5"` typed with a decimal comma for an integer field.** Expected: the form shows the same limit the server enforces, sends nothing, and a server `setting_invalid` 422 still lands in the dialog. Test: `settingValue` (M5c.3).
4. **The reset code leaks.** Expected: the code appears only in the result dialog. It is gone from the DOM after close and never reaches a toast or `role=status` region. Tests: `test_reset_code_not_logged` (M5c.4, a static check on `user-actions.js`) and `test_admin_reset_code_for_farmer` (existing).
5. **An admin opens a farmer's account detail twice, or pages through the analyses.** Expected: one `admin_view` row per farmer-data request, carrying the target user id. Reading the account row itself (`GET /api/admin/users/{id}`) and the aggregate report write none. Tests: `test_admin_user_analyses_audited`, `test_admin_user_detail_not_audited`, `test_reports_summary_aggregates_only` (M5c.1).

---

## Interfaces fixed by this plan

### Backend

```python
# backend/app/api/admin.py (additions, all Depends(require_admin))
GET /api/admin/users?role=user|admin         # new optional filter next to status, user_type, q (R95)
GET /api/admin/users/{user_id} -> _user_row(u) # 404 not_found for missing/deleted; no audit (account row, as in the list)
GET /api/admin/users/{user_id}/analyses?page=1&limit=10 (limit 1..100)
    -> {"items": [analyses._list_item(a)], "total", "page", "limit"}   # requested_by == user_id, newest first (queued_at desc, id desc)
    # writes audit("admin_view", entity="user", entity_id=user_id, details={"view": "analyses", "page": page})
GET /api/admin/health-class-schemes
    -> [{"id", "code", "name", "is_active", "classes": [reference.class_row(c)]}]   # ordered by id; classes by sort_order
GET /api/admin/reports/summary
    -> {"users": {"total", "admins", "by_status": {"pending","active","suspended"}, "by_type": {"petani","kelompok_tani","mitra_industri"}},
        "fields": int,                                   # live (deleted_at IS NULL)
        "analyses": {"by_status": {"queued","running","completed","completed_pct_only","failed"}, "last_7_days": int},
        "delete_requests": int}                          # distinct entity_id of audit action delete_request whose user is not deleted
    # every key present with 0 when empty; counts only, no audit row (R98)
GET /api/admin/audit-logs                        # each item gains "actor_username": str | None (one IN query per page)

# backend/app/api/reference.py (refactor, same output)
def class_row(c: HealthClass) -> dict            # {code, label_id, ndvi_min, ndvi_max, color_hex, is_damaged, sort_order}

# backend/app/pages.py (additions)
ADMIN_PAGES = {"/admin/users": "admin/users.html", "/admin/content": "admin/content.html",
               "/admin/reports": "admin/reports.html", "/admin/audit-log": "admin/audit-log.html"}   # relative to APP_ROOT
ADMIN_DYNAMIC = {"/admin/users/{item_id:int}": "admin/user.html"}
REDIRECTS += {"/admin": "/admin/users", "/admin/roles": "/admin/users?role=admin"}   # R94
def _admin_only(file: str)   # no session -> 303 /auth/login?next=<quoted path + ?query>; role != admin -> 403 403.html;
                             # else _html(file, APP_ROOT) (no-store)
# _app_fallback: a path whose first segment is "admin" -> 404 page for everyone (R93)
```

### Frontend (`frontend/public/js/`), new or changed

```js
// lib/validate.js (changed)
export function safeNext(next)   // also accepts /admin/... (same character and '..' / '//' / '\\' rules)

// shell.js (changed)
export const ADMIN_NAV_ITEMS = [
  { key: 'users', href: '/admin/users', label: 'Pengguna', icon: 'users' },
  { key: 'content', href: '/admin/content', label: 'Konten & Pengaturan', icon: 'shield' },
  { key: 'reports', href: '/admin/reports', label: 'Laporan', icon: 'chart' },
  { key: 'audit-log', href: '/admin/audit-log', label: 'Log Audit', icon: 'clock' },
  { key: 'back', href: '/app/dasbor', label: 'Kembali ke Aplikasi', icon: 'home' },
];
export const ADMIN_LINK = { key: 'admin', href: '/admin/users', label: 'Admin', icon: 'shield' };
export const isAdminArea = (pathname) => /^\/admin(\/|$)/.test(pathname);
export function activeItem(pathname)          // also '/admin/users/5' -> 'users', '/admin/audit-log' -> 'audit-log'
export function navItemsFor(pathname, role)   // admin area -> ADMIN_NAV_ITEMS; else NAV_ITEMS plus ADMIN_LINK
                                              // (before 'profil') when role === 'admin'
export const crumbItems = (items) -> items    // unchanged when items[0].label is 'Dasbor' or 'Admin', else Dasbor prepended
// In the admin area the top bar has no mode toggle (AFD 5 puts it on /app screens) and the nav is built from
// ADMIN_NAV_ITEMS at once. In /app the nav is rebuilt from navItemsFor(location.pathname, me.role) after /api/me.

// lib/labels.js (additions)
export const USER_STATUS_LABEL = { pending: 'Menunggu verifikasi', active: 'Aktif', suspended: 'Ditangguhkan' };
export const USER_TYPE_LABEL = { petani: 'Petani', kelompok_tani: 'Kelompok Tani', mitra_industri: 'Mitra Industri' };
export const ROLE_LABEL = { user: 'Pengguna', admin: 'Admin' };
export const AUDIT_ACTION_LABEL = {
  account_locked: 'Akun terkunci', admin_password_reset: 'Kode atur ulang oleh admin', admin_view: 'Admin melihat data',
  contact_change: 'Kontak diubah', delete_request: 'Permintaan hapus akun', field_delete: 'Lahan dihapus',
  field_split: 'Lahan dibelah', group_create: 'Kelompok dibuat', group_member_add: 'Anggota kelompok ditambah',
  group_member_remove: 'Anggota kelompok dikeluarkan', login_failed: 'Gagal masuk', password_change: 'Kata sandi diubah',
  password_reset: 'Kata sandi diatur ulang', register: 'Pendaftaran', role_change: 'Akses sistem diubah',
  scheme_change: 'Skema kelas diaktifkan', setting_change: 'Pengaturan diubah', status_change: 'Status akun diubah',
  user_type_change: 'Peran profil diubah',
};
export const ENTITY_LABEL = { user: 'Pengguna', field: 'Lahan', ndvi_analysis: 'Analisis', image: 'Foto',
  orthomosaic: 'Ortomosaik', upload_batch: 'Batch unggah', farmer_group: 'Kelompok tani', app_setting: 'Pengaturan',
  health_class_scheme: 'Skema kelas' };

// lib/admin-flow.js (new, pure)
export const ADMIN_FORBIDDEN = { kind: 'forbidden', title: 'Akses ditolak', body: 'Halaman ini hanya untuk admin.' };
export const adminState = (err) => (err?.status === 403 ? ADMIN_FORBIDDEN : stateForError(err));
export function userQuery({ q, status, user_type, role }, page, limit) -> string   // '?page=1&limit=20&…', empty keys dropped
export function filtersFromSearch(search /* location.search */) -> { q, status, user_type, role }   // unknown values -> ''
export function auditQuery({ action, actor_id }, page, limit) -> string
export function userActions(user, me) -> { suspend, restore, reset, promote, demote }   // booleans:
  // suspend: status !== 'suspended' && user.id !== me.id;   restore: status === 'suspended' && user.id !== me.id
  // reset: role !== 'admin';   promote: role === 'user' && status === 'active' && user.id !== me.id
  // demote: role === 'admin' && user.id !== me.id
export function userRow(u) -> { id, cells: string[] }   // USER_COLUMNS order, '–' for empty
export const USER_COLUMNS = ['Nama', 'Nama pengguna', 'Peran', 'Akses', 'Status', 'Kontak', 'Terakhir masuk', 'Aksi'];
  // Kontak = email || phone || '–'; Terakhir masuk = formatDateWib or 'Belum pernah'
export const SETTING_FORMS = [ /* order = order on the page; R97 */
  { key: 'dashboard_alert_rules', title: 'Aturan peringatan dasbor', fields: [
    { name: 'damaged_pct_above', label: 'Peringatkan bila luas rusak di atas (%)', type: 'number', min: 0, max: 100 },
    { name: 'damaged_pct_increase', label: 'Peringatkan bila luas rusak naik lebih dari (poin %)', type: 'number', min: 0, max: 100 }] },
  { key: 'max_upload_mb', title: 'Batas ukuran foto JPEG', fields: [{ name: null, label: 'Ukuran maksimal (MB)', type: 'int', min: 1, max: 30 }] },
  { key: 'max_batch_files', title: 'Batas foto per batch', fields: [{ name: null, label: 'Jumlah foto maksimal', type: 'int', min: 1, max: 50 }] },
  { key: 'default_tile_overlap_px', title: 'Tumpang tindih tile bawaan', fields: [{ name: null, label: 'Tumpang tindih (px)', type: 'int', min: 0, max: 128 }] },
  { key: 'lockout', title: 'Penguncian akun', fields: [
    { name: 'max_failures', label: 'Gagal masuk sebelum dikunci', type: 'int', min: 1, max: 20 },
    { name: 'window_minutes', label: 'Jendela hitung (menit)', type: 'int', min: 1, max: 1440 },
    { name: 'lock_minutes', label: 'Lama penguncian (menit)', type: 'int', min: 1, max: 1440 }] },
  { key: 'otp', title: 'Kode verifikasi WhatsApp', fields: [
    { name: 'ttl_seconds', label: 'Masa berlaku kode (detik)', type: 'int', min: 60, max: 900 },
    { name: 'resend_seconds', label: 'Jeda kirim ulang (detik)', type: 'int', min: 30, max: 600 },
    { name: 'max_sends_per_hour', label: 'Pengiriman maksimal per jam', type: 'int', min: 1, max: 20 }] },
  { key: 'trusted_device_days', title: 'Perangkat tepercaya', fields: [{ name: null, label: 'Lama percaya (hari)', type: 'int', min: 1, max: 90 }] },
];
export const READONLY_SETTINGS = ['legal_versions', 'map_tile_url'];   // shown, not editable (R97)
export function settingValue(form /* SETTING_FORMS entry */, raw /* {name|'value': string} */)
  -> { value } | { error: string, name }   // name null -> a scalar; else an object with exactly the field names;
  // accepts '1,5' as 1.5 for 'number'; 'int' needs /^\d+$/; messages:
  // 'Isi dengan bilangan bulat.' | 'Isi dengan angka.' | `Nilai harus antara ${min} dan ${max}.` (decimal comma)
export function settingInputs(form, value) -> [{ id, name, label, value, min, max, step }]   // id `set-${key}-${name ?? 'value'}`;
  // step '1' for int, '0.1' for number; value shown with a decimal comma
export function auditRow(a) -> { id, cells: string[] }   // AUDIT_COLUMNS order
export const AUDIT_COLUMNS = ['Waktu', 'Pelaku', 'Aksi', 'Objek', 'Rincian', 'IP'];
  // Pelaku: actor_username ? `@${actor_username}` : (actor_id ? `Pengguna #${actor_id}` : 'Sistem')
  // Aksi: AUDIT_ACTION_LABEL[action] ?? action;  Objek: `${ENTITY_LABEL[entity] ?? entity} #${entity_id}` or '–'
export function auditDetailText(a) -> string
  // status_change: 'Aktif → Ditangguhkan' (USER_STATUS_LABEL); role_change: 'Pengguna → Admin' (ROLE_LABEL);
  // setting_change: `${details.key}: ${JSON.stringify(from)} → ${JSON.stringify(to)}`; admin_view with details.view: 'daftar analisis';
  // else ''
export function reportSections(summary) -> [{ title, rows: [{ label, value: string }] }]   // 4 sections, R98

// components/user-actions.js (new, DOM)
export function renderUserActions(container, user, me, { onChange /* (updatedUser) => void */ }) -> void
  // buttons from userActions(); each opens ui.openDialog (copy in M5c.4); PATCH / POST; on success
  // ctx.close() then onChange(res) (onChange re-renders and moves focus, see M5c.4)
```

### API routes the screens call (all exist unless marked new)

| Screen | Calls |
|---|---|
| Pengguna `/admin/users` | `GET /api/admin/users?q&status&user_type&role (new filter)&page&limit`, `PATCH /api/admin/users/{id}`, `POST /api/admin/users/{id}/password-reset`, `GET /api/me` (shell) |
| Detail pengguna `/admin/users/{id}` | `GET /api/admin/users/{id}` (new), `GET /api/admin/users/{id}/fields` (audited), `GET /api/admin/users/{id}/analyses` (new, audited), links to `/app/lahan/{id}` and `/app/analisis/{id}` (read-only, audited, R78) |
| Konten & Pengaturan `/admin/content` | `GET /api/admin/health-class-schemes` (new), `PUT /api/admin/health-class-schemes/{id}/activate`, `GET` and `PUT /api/admin/settings/{key}` |
| Laporan `/admin/reports` | `GET /api/admin/reports/summary` (new) |
| Log Audit `/admin/audit-log` | `GET /api/admin/audit-logs?action&actor_id&page&limit` (+ `actor_username`) |

Error codes the screens handle by name: `self_change`, `status_invalid`, `forbidden`, `not_found`, `setting_invalid`. Everything else shows `err.detail`.

---

### Task M5c.1: Backend admin additions

**Files:**
- Modify: `backend/app/api/admin.py` (role filter; `GET /users/{user_id}`; `GET /users/{user_id}/analyses`; `GET /health-class-schemes`; `GET /reports/summary`; `actor_username` on audit rows), `backend/app/api/reference.py` (`class_row`, used by `health_classes` and by admin)
- Test: `backend/tests/test_admin.py`, `backend/tests/test_reference.py` (existing tests stay green)

**Interfaces:** Produces the Backend block above. Consumes `analyses._list_item`, `services.audit.audit`, `require_admin`.

- [ ] **Step 1: Failing tests** (`test_admin.py`, existing fixtures `admin`, `farmer`, `_h`)
  - `test_list_users_role_filter`: `GET /api/admin/users?role=admin` -> every item has `role == "admin"` and `admin1` is among them; `?role=user` -> no admin; `?role=boss` -> 422.
  - `test_admin_user_detail_not_audited`: `GET /api/admin/users/{farmer.id}` -> 200, keys equal `_user_row` keys, no `password_hash`; `admin_view` row count unchanged; unknown id -> 404 `not_found`.
  - `test_admin_user_analyses_audited`: farmer with 3 analyses (`queued_at` t0 < t1 < t2) and one analysis of another user; `GET …/analyses?limit=2` -> `total == 3`, ids `[a2, a1]`, item keys equal `_list_item` keys; `page=2` -> `[a0]`; exactly 2 new `admin_view` rows with `entity == "user"`, `entity_id == farmer.id`, `details == {"view": "analyses", "page": 1}` then `{"view": "analyses", "page": 2}`; `limit=101` -> 422.
  - `test_admin_health_class_schemes`: after `seed`, 2 schemes; `model_v4_5` has `is_active` true and 5 classes in sort order whose first item equals `/api/health-classes` `classes[0]`; `thesis_4` has 4 classes and `is_active` false.
  - `test_reports_summary_aggregates_only`: one admin, two farmers (one suspended), one mitra pending, one field (plus one with `deleted_at`), analyses `completed` x2 (one queued 8 days ago) and `failed` x1, two `delete_request` rows for the same farmer. Expect `users == {"total": 4, "admins": 1, "by_status": {"pending": 1, "active": 2, "suspended": 1}, "by_type": {"petani": 3, "kelompok_tani": 0, "mitra_industri": 1}}` (the admin is a `petani` user_type), `fields == 1`, `analyses["by_status"] == {"queued": 0, "running": 0, "completed": 2, "completed_pct_only": 0, "failed": 1}`, `analyses["last_7_days"] == 2`, `delete_requests == 1`; audit row count unchanged; the body text contains no username.
  - `test_audit_log_actor_username`: after a `status_change` by `admin1`, the first `/api/admin/audit-logs` item has `actor_username == "admin1"`; a row with `actor_id` NULL has `actor_username is None`.
  - `ROUTES` (for `test_non_admin_forbidden`) gains `("get", "/api/admin/users/1")`, `("get", "/api/admin/users/1/analyses")`, `("get", "/api/admin/health-class-schemes")`, `("get", "/api/admin/reports/summary")`.
- [ ] **Step 2:** pytest `test_admin.py test_reference.py`: FAIL.
- [ ] **Step 3: Implement.** The analyses route checks `_target` first (404), then `select(NdviAnalysis).where(NdviAnalysis.requested_by == target.id).order_by(queued_at.desc(), id.desc())` through `_page`, then audit and commit. The summary is `GROUP BY` counts that start from a dict with every enum key set to 0, and `users` excludes `deleted_at`. `audit_logs` fills `actor_username` after `_page` with one `select(User.id, User.username).where(User.id.in_(ids))`. `class_row` is moved out of `health_classes` unchanged.
- [ ] **Step 4:** pytest `test_admin.py test_reference.py test_analyses.py test_smoke.py`: PASS.
- [ ] **Step 5:** Commit `feat(api): admin user detail, user analyses, schemes list, report summary and audit actor names`.

### Task M5c.2: Admin page routes, 403 page and skeletons

**Files:**
- Modify: `backend/app/pages.py` (`ADMIN_PAGES`, `ADMIN_DYNAMIC`, `_admin_only`, two `REDIRECTS`, `_app_fallback` refuses `admin/…`, `_html` uses `no-store` for every `APP_ROOT` file as today), `frontend/public/js/lib/validate.js` (`safeNext`), `backend/tests/test_frontend_pages.py` (`ALL_FILES` and `APP_FILES` include `ADMIN_PAGES.values()` and `ADMIN_DYNAMIC.values()` with the `app/` prefix, plus `"403.html"` in `ALL_FILES`), `frontend/tests/validate.test.js`
- Create: `frontend/public/403.html` (a copy of `404.html` with title `Akses ditolak · Sawahku`, `<h1>Akses ditolak</h1>`, `<p>Halaman ini hanya untuk admin. Bila Anda merasa seharusnya bisa membukanya, hubungi admin.</p>`, `<a class="btn" href="/app/dasbor">Kembali ke Dasbor</a>`), and the admin skeletons `frontend/app/admin/users.html`, `user.html`, `content.html`, `reports.html`, `audit-log.html` (the head of `app/kelompok.html` with its own `<title>` and module `/js/pages/admin-<name>.js`; `<body data-area="admin">`; shell slots; skip link "Langsung ke konten utama"; `<main id="main" tabindex="-1">` holding only the page's section containers; filled by later tasks; the module file is created as a stub that imports `../shell.js`)
- Create: `frontend/public/js/pages/admin-users.js`, `admin-user.js`, `admin-content.js`, `admin-reports.js`, `admin-audit-log.js` (stubs: `import { ready } from '../shell.js';`)

**Interfaces:** Produces the admin routes and skeleton files that M5c.3-7 fill.

- [ ] **Step 1: Failing tests**
  - `test_admin_pages_guard` (parametrized over `ADMIN_PAGES` and `/admin/users/5`): no session (`follow_redirects=False`) -> 303 with `Location == "/auth/login?next=" + quote(path, safe="")`. Farmer session -> 403, `text/html`, body contains `Akses ditolak` and not `id="shell-nav"`. Admin session -> 200, `cache-control == "no-store"`, body is the mapped file. Also `/admin/users/abc` with an admin session -> 404 page, and `GET /admin/users?role=admin` with no session -> `Location == "/auth/login?next=%2Fadmin%2Fusers%3Frole%3Dadmin"`.
  - `test_admin_redirects`: `/admin` -> 303 `/admin/users`; `/admin/roles` -> 303 `/admin/users?role=admin`.
  - `test_app_fallback_hides_admin_files`: farmer session `GET /app/admin/users.html` -> 404 page; admin session -> 404 page too (admin pages only through `/admin/...`).
  - `test_403_page`: `403.html` passes the `ALL_FILES` checks (automatic through the list) and links `/app/dasbor`.
  - `test_register_page_has_no_role_field`: `auth/register.html` has no `input`/`select` with `name` or `id` in `{"role", "is_admin"}` and no text `Admin`.
  - `validate.test.js`: `safeNext('/admin/users?role=admin') === '/admin/users?role=admin'`; `safeNext('/admin/users/5') === '/admin/users/5'`; `safeNext('/adminx') === '/app/dasbor'`; `safeNext('/admin/../app') === '/app/dasbor'`; `safeNext('//evil.example/admin/') === '/app/dasbor'`; existing cases unchanged.
- [ ] **Step 2:** pytest `test_frontend_pages.py`, `node --test`: FAIL.
- [ ] **Step 3: Implement.** `_admin_only` mirrors `_protected_dynamic` (the path plus `?query` in `next`) and adds `user.role != "admin"` -> `FileResponse(WEB_ROOT / "403.html", status_code=403, media_type="text/html", headers={"Cache-Control": "no-store"})`. Register the `ADMIN_PAGES` and `ADMIN_DYNAMIC` rows (GET, HEAD) before the `/app/{path:path}` fallback. `_app_fallback` checks `Path(path).parts[:1] == ("admin",)` after the session check and returns the 404 page. `safeNext` regex: `^\/(app|admin)\/[A-Za-z0-9\-_/#?=&.%]+$`.
- [ ] **Step 4:** pytest `test_frontend_pages.py test_smoke.py`, `node --test`, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): admin page routes with 403 page and skeletons`.

### Task M5c.3: Shell admin navigation, labels and admin-flow helpers

**Files:**
- Modify: `frontend/public/js/shell.js` (`ADMIN_NAV_ITEMS`, `ADMIN_LINK`, `isAdminArea`, `activeItem`, `navItemsFor`, `crumbItems`, admin area without mode toggle, `/app` nav rebuilt after `/api/me`), `frontend/public/js/lib/labels.js` (five maps), `frontend/public/img/icons.svg` (symbols `shield` and `chart`, 24x24 viewBox, `stroke="currentColor"` like the others), `frontend/public/css/app.css` (`.code-big`: `font: 700 2rem/1.2 var(--font-mono, monospace)`, `letter-spacing: .2em`; `.kv` definition-list grid)
- Create: `frontend/public/js/lib/admin-flow.js`; `frontend/tests/admin-flow.test.js`
- Modify: `frontend/tests/shell.test.js`, `frontend/tests/labels.test.js`, `backend/tests/test_frontend_pages.py`

**Interfaces:** Produces the `shell.js`, `labels.js` and `admin-flow.js` exports in the section above. Consumes `stateForError` and `format` (M5b.3).

- [ ] **Step 1: Failing tests**
  - `shell.test.js`: `ADMIN_NAV_ITEMS.map(i => i.label)` deep-equals `['Pengguna', 'Konten & Pengaturan', 'Laporan', 'Log Audit', 'Kembali ke Aplikasi']`; `activeItem('/admin/users/5') === 'users'`, `activeItem('/admin/audit-log') === 'audit-log'`, `activeItem('/adminx') === null`; `isAdminArea('/admin') === true`, `isAdminArea('/app/dasbor') === false`; `navItemsFor('/app/dasbor', 'admin').map(i => i.key)` deep-equals `['dasbor', 'lahan', 'unggah', 'analisis', 'kelompok', 'admin', 'profil']`; `navItemsFor('/app/dasbor', 'user')` deep-equals `NAV_ITEMS`; `navItemsFor('/admin/users', 'admin')` deep-equals `ADMIN_NAV_ITEMS`; `crumbItems([{label: 'Admin', href: '/admin/users'}, {label: 'Pengguna'}])` keeps length 2; `crumbItems([{label: 'Lahan & Petak'}])[0].label === 'Dasbor'`.
  - `labels.test.js`: `Object.keys(USER_STATUS_LABEL)` = the three statuses; `ROLE_LABEL.admin === 'Admin'`; `AUDIT_ACTION_LABEL` has 19 keys, all non-empty.
  - `admin-flow.test.js`:
    - `userQuery({q: 'budi', status: '', user_type: 'petani', role: ''}, 2, 20) === '?page=2&limit=20&q=budi&user_type=petani'`; `filtersFromSearch('?role=admin&status=nope')` deep-equals `{q: '', status: '', user_type: '', role: 'admin'}`; `auditQuery({action: 'admin_view', actor_id: ''}, 1, 20) === '?page=1&limit=20&action=admin_view'`.
    - `userActions` (`me = {id: 1}`): `({id: 2, role: 'user', status: 'active'})` -> `{suspend: true, restore: false, reset: true, promote: true, demote: false}`; `({id: 2, role: 'user', status: 'suspended'})` -> `{suspend: false, restore: true, reset: true, promote: false, demote: false}`; `({id: 2, role: 'admin', status: 'active'})` -> `{suspend: true, restore: false, reset: false, promote: false, demote: true}`; `({id: 1, role: 'admin', status: 'active'})` -> all false (self); `({id: 3, role: 'user', status: 'pending'})` -> `promote: false`, `suspend: true`.
    - `userRow({id: 7, full_name: 'Budi', username: 'budi', user_type: 'petani', role: 'user', status: 'active', email: null, phone: '+6281234567890', last_login_at: null})` cells deep-equal `['Budi', 'budi', 'Petani', 'Pengguna', 'Aktif', '+6281234567890', 'Belum pernah', '']` (Aksi cell left for the component).
    - `settingValue(form('max_batch_files'), {value: '60'})` deep-equals `{error: 'Nilai harus antara 1 dan 50.', name: null}`; `{value: '1,5'}` -> `{error: 'Isi dengan bilangan bulat.', name: null}`; `{value: ' 20 '}` -> `{value: 20}`; `settingValue(form('otp'), {ttl_seconds: '30', resend_seconds: '60', max_sends_per_hour: '5'})` -> `{error: 'Nilai harus antara 60 dan 900.', name: 'ttl_seconds'}`; valid otp -> `{value: {ttl_seconds: 300, resend_seconds: 60, max_sends_per_hour: 5}}` (exactly three keys); `settingValue(form('dashboard_alert_rules'), {damaged_pct_above: '12,5', damaged_pct_increase: '5'})` -> `{value: {damaged_pct_above: 12.5, damaged_pct_increase: 5}}`; `'abc'` -> `'Isi dengan angka.'`; `''` -> `'Isi dengan angka.'`. `SETTING_FORMS` keys are a subset of `SETTING_RULES` keys (cross-checked in pytest below); `READONLY_SETTINGS` is disjoint from them.
    - `settingInputs(form('dashboard_alert_rules'), {damaged_pct_above: 12.5, damaged_pct_increase: 5})[0]` deep-equals `{id: 'set-dashboard_alert_rules-damaged_pct_above', name: 'damaged_pct_above', label: 'Peringatkan bila luas rusak di atas (%)', value: '12,5', min: 0, max: 100, step: '0.1'}`.
    - `auditRow({id: 9, actor_id: 1, actor_username: 'admin1', action: 'status_change', entity: 'user', entity_id: 5, details: {from: 'active', to: 'suspended'}, ip: '127.0.0.1', created_at: '2026-12-09T02:00:00Z'})` cells deep-equal `['09 Des 2026, 09.00 WIB', '@admin1', 'Status akun diubah', 'Pengguna #5', 'Aktif → Ditangguhkan', '127.0.0.1']`; `actor_id: null` -> `'Sistem'`; unknown action `'x_y'` shows `'x_y'`; `auditDetailText({action: 'setting_change', details: {key: 'max_upload_mb', from: 30, to: 20}}) === 'max_upload_mb: 30 → 20'`.
    - `reportSections(summary)` with the M5c.1 summary fixture: titles `['Pengguna', 'Lahan', 'Analisis', 'Permintaan hapus akun']`; the Pengguna rows start `{label: 'Total pengguna', value: '4'}`, `{label: 'Admin', value: '1'}`, then one row per status and type with `USER_STATUS_LABEL`/`USER_TYPE_LABEL` labels; the Analisis rows use `STATUS_LABEL` plus `{label: 'Diantrekan 7 hari terakhir', value: '2'}`.
    - `adminState(new ApiError(403, 'forbidden', 'x'))` deep-equals `ADMIN_FORBIDDEN`; a 404 gives `kind 'missing'`.
  - `test_audit_action_labels_cover_backend` (pytest): the set of `audit(db, "<action>"` literals in `backend/app/**/*.py` plus `{"status_change", "role_change"}` equals the keys of `AUDIT_ACTION_LABEL` parsed from `labels.js` with a regex; the `ENTITY_LABEL` keys equal the set of `entity="…"` literals.
  - `test_setting_forms_match_rules` (pytest): the `key: '…'` values parsed from `admin-flow.js` are a subset of `admin.SETTING_RULES`. For each key, the form's `min` and `max` values pass the backend rule and `min - 1` and `max + 1` fail it (`SETTING_RULES[key](v)`, with scalar keys built as `v` and object keys built from the other fields at their `min`).
  - `test_icons_have_admin_symbols`: `icons.svg` contains `id="shield"` and `id="chart"`.
- [ ] **Step 2:** `node --test`, pytest `test_frontend_pages.py`: FAIL.
- [ ] **Step 3: Implement.** In `init()`: when `isAdminArea(location.pathname)`, build the nav from `ADMIN_NAV_ITEMS` and leave out `modeGroup()` (the stored mode still applies through `notifyMode`). Otherwise build `NAV_ITEMS` first, and once `load()` resolves with `role === 'admin'`, replace both `.nav-list` elements (sidebar and drawer) with `navList(active, navItemsFor(location.pathname, me.role))`. `buildTop` takes the title from `navItemsFor(...)` labels or `body.dataset.title`. `settingValue` trims and replaces one `,` by `.`, and for `int` tests `/^\d+$/` before `Number`.
- [ ] **Step 4:** `node --test`, pytest, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): admin navigation, labels and admin helpers`.

### Task M5c.4: Pengguna list and account actions

**Files:**
- Create: `frontend/public/js/components/user-actions.js`
- Modify: `frontend/app/admin/users.html`, `frontend/public/js/pages/admin-users.js`, `frontend/public/css/app.css` (filter row reuse; nothing new unless a check fails), `backend/tests/test_frontend_pages.py`

**Interfaces:**
- Consumes: `userQuery`, `filtersFromSearch`, `userRow`, `USER_COLUMNS`, `userActions`, `adminState` (M5c.3); `renderPager` (M5b.3); `openDialog`, `stateCard`, `setBusy`, `toast`, `h` (ui.js); `setBreadcrumb`, `ready` (shell).
- Produces: `renderUserActions` (Interfaces above), reused by M5c.5.

- [ ] **Step 1: Failing tests**
  - `test_admin_users_markup`: `app/admin/users.html` has `form#user-filter` with `input#uf-q` (`type="search"`, label "Cari nama, nama pengguna, atau email"), `select#uf-status` with options `["Semua status", "Menunggu verifikasi", "Aktif", "Ditangguhkan"]`, `select#uf-type` with `["Semua peran", "Petani", "Kelompok Tani", "Mitra Industri"]`, `select#uf-role` with `["Semua akses", "Pengguna", "Admin"]`, a submit button "Cari"; `table#users-table` with class `cards` and `th` texts equal to `USER_COLUMNS`; ids `users-state`, `users-live` (`role="status"`), `users-pager`; module `/js/pages/admin-users.js`.
  - `test_reset_code_not_logged`: the text of `components/user-actions.js` has no `console.`, `sessionStorage`, `localStorage` or `history.`; `.code` occurs exactly once, inside `function codeDialog(`; no line contains both `toast(` and `code`.
- [ ] **Step 2:** pytest: FAIL.
- [ ] **Step 3: Implement.**
  - Page: `setBreadcrumb([{label: 'Admin', href: '/admin/users'}, {label: 'Pengguna'}])`; `await ready` gives `me`; filters start from `filtersFromSearch(location.search)`; submit -> page 1 and `history.replaceState` to `/admin/users` plus only the non-empty filters (no `page`/`limit`, so a bookmark opens page 1); `api('/api/admin/users' + userQuery(...))`; rows from `userRow`, last cell gets a "Lihat" link `/admin/users/<id>` plus `renderUserActions`; stale-response guard (`seq`) as in Riwayat; `users-live` gets `"<total> pengguna ditemukan."`; empty -> `stateCard({kind: 'empty', title: 'Tidak ada pengguna yang cocok.', action: {label: 'Hapus filter', onClick}})`; error -> `stateCard(adminState(err))` in `#users-state`.
  - `renderUserActions` dialogs (button label -> dialog title / body / confirm label / request):
    - "Tangguhkan" -> `Tangguhkan akun?` / `<nama> (@<username>) tidak dapat masuk sampai akun dipulihkan. Sesi yang sedang berjalan langsung berakhir.` / "Tangguhkan" (kind `danger`) / `PATCH {status: 'suspended'}`.
    - "Pulihkan" -> `Pulihkan akun?` / `<nama> dapat masuk lagi. Akun Mitra Industri yang nomor WhatsApp-nya belum terverifikasi kembali ke langkah verifikasi.` / "Pulihkan" / `PATCH {status: 'active'}`; after success `toast(\`Akun dipulihkan. Status: ${USER_STATUS_LABEL[res.status]}.\`)`.
    - "Jadikan admin" -> `Jadikan <nama> admin?` / `Admin dapat melihat semua pengguna serta lahan dan hasil analisis mereka (baca saja, tercatat di log audit), menangguhkan akun dan mengubah pengaturan sistem. <nama> perlu masuk lagi.` / "Jadikan Admin" / `PATCH {role: 'admin'}`.
    - "Cabut akses admin" -> `Cabut akses admin <nama>?` / `<nama> kembali menjadi pengguna biasa dan perlu masuk lagi.` / "Cabut Akses" (`danger`) / `PATCH {role: 'user'}`.
    - "Atur ulang kata sandi" -> `Buat kode atur ulang?` / `Pastikan identitas <nama> sudah dicek langsung atau lewat telepon. Kode berlaku 24 jam dan hanya ditampilkan sekali.` / "Buat Kode" / `POST …/password-reset`. On success: close, then `codeDialog(user, res)` opens the result dialog `Kode atur ulang untuk <nama>` whose body is `<p class="code-big">` with the six digits grouped `123 456` (the visual group is a CSS gap, and an `aria-label` reads the digits one by one), `Berlaku sampai <formatDateWib(expires_at)>.` and `Sampaikan kode ini sendiri kepada pengguna. Kode tidak akan ditampilkan lagi.`, with the single action "Selesai". `openDialog` removes the dialog on close, so the code leaves the DOM.
    - Every dialog: actions `[{label: 'Batal', kind: 'sec', autofocus: true, onClick: (c) => c.close()}, {label: <confirm>, onClick}]`; `ctx.setBusy(true)` while the request runs; on error `ctx.setBusy(false); ctx.setError(err)` (shows `self_change`, `status_invalid`, `forbidden`, `not_found` detail); on success `ctx.setBusy(false); ctx.close(); onChange(res)`.
  - `onChange` on the list replaces the user in `items`, re-renders, and focuses `#users-table tr[data-id="<id>"] a` (or the matching card link below 48rem). This runs from the dialog's `onClose`, so the old opener is gone and focus does not drop to body. After a reset, `onChange` is not called and focus returns to the reset button.
- [ ] **Step 4:** pytest, `node --test`, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): admin Pengguna list with suspend, restore, admin access and reset code`.

### Task M5c.5: Detail pengguna (read-only farmer data)

**Files:**
- Modify: `frontend/app/admin/user.html`, `frontend/public/js/pages/admin-user.js`, `backend/tests/test_frontend_pages.py`

**Interfaces:** Consumes `renderUserActions` (M5c.4); `USER_*` labels, `PHASE_LABEL`, `adminState` (M5c.3); `statusText`, `sourceText`, `areaText`, `badgeClass` (`lib/riwayat-flow.js`); `renderPager`; `formatDateWib`, `formatHa`, `formatPct`.

- [ ] **Step 1: Failing test** `test_admin_user_markup`: `app/admin/user.html` has `section#account` (heading "Akun"), `section#user-fields` (heading "Lahan") containing `table#fields-table.cards` with `th` texts `["Nama lahan", "Fase", "Lokasi", "Luas", "Dibuat", "Aksi"]`, `section#user-analyses` (heading "Riwayat analisis") with `table#analyses-table.cards` and `th` texts `["Tanggal", "Lahan", "Sumber", "Status", "Rusak", "Luas", "Aksi"]` and `div#analyses-pager`; the text `Tampilan ini dicatat di log audit.`; no `form`, no `input` and no button whose text is in `{"Hapus", "Ubah", "Simpan", "Unggah"}` (read-only page).
- [ ] **Step 2:** pytest: FAIL.
- [ ] **Step 3: Implement.** The id comes from `location.pathname` (`/admin/users/(\d+)`). Breadcrumb `Admin > Pengguna > <full_name>`; the last crumb is set after the account loads. Requests:
  - `GET /api/admin/users/{id}` -> `dl.kv`: Nama, Nama pengguna, Peran, Akses, Status, Email, Nomor WhatsApp, Terdaftar, Terakhir masuk ('–' when empty); then `renderUserActions` (its `onChange` re-renders the account section and focuses the section heading, `tabindex="-1"`); plus a link "Lihat aktivitas akun ini di log audit" -> `/admin/audit-log?actor_id=<id>`.
  - `GET …/fields` -> rows with Nama lahan, `PHASE_LABEL[growth_phase] ?? '–'`, Lokasi `[village, district, regency].filter(Boolean).join(', ') || '–'`, `formatHa(area_ha)`, `formatDateWib(created_at)`, link "Lihat" `/app/lahan/<id>` (R78 read-only view); empty -> `Pengguna ini belum punya lahan.`
  - `GET …/analyses?page&limit=10` -> rows as in Riwayat, Lahan from the fields list by `field_id` (else `Lahan #<id>`, or `Belum ditautkan` when null), link "Lihat" `/app/analisis/<id>`; pager; empty -> `Belum ada analisis.`
  - The three loads run in parallel. A failure in one section shows `stateCard(adminState(err))` in that section only. A 404 on the account shows `Data tidak ditemukan` for the whole page in `#account`, and the other two sections are not requested.
- [ ] **Step 4:** pytest, `node --test`, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): admin user detail with read-only fields and analyses`.

### Task M5c.6: Konten & Pengaturan (schemes and settings)

**Files:**
- Modify: `frontend/app/admin/content.html`, `frontend/public/js/pages/admin-content.js`, `backend/tests/test_frontend_pages.py`

**Interfaces:** Consumes `SETTING_FORMS`, `READONLY_SETTINGS`, `settingValue`, `settingInputs`, `adminState` (M5c.3); `openDialog`, `stateCard`, `toast`, `h`; `formatDateWib`, `formatDecimal`.

- [ ] **Step 1: Failing test** `test_admin_content_markup`: `app/admin/content.html` has `section#schemes` (heading "Skema kelas kesehatan"), `section#settings` (heading "Pengaturan sistem"), `section#settings-readonly` (heading "Diatur lewat server"), and the texts `Perubahan langsung berlaku untuk semua pengguna dan dicatat di log audit.` and `Skema aktif dipakai untuk legenda dan ringkasan dasbor serta analisis NDVI asli. Analisis sintetis tetap memakai skema model masing-masing; hasil lama tidak berubah.`
- [ ] **Step 2:** pytest: FAIL.
- [ ] **Step 3: Implement.**
  - Schemes: one `.card` per scheme with the name, code, an "Aktif" badge on the active one, and a table (Kelas, Rentang NDVI, Rusak?). Each row has a swatch whose `style.background` is the API `color_hex` (R85; 1px `--c-control` border) next to `label_id`. The range text is `≥ 0,60` for the top class, `< 0,00` when `ndvi_min` is null, else `0,40–0,60`. Inactive schemes get "Aktifkan skema". Dialog: `Aktifkan skema <name>?`, body = the scheme note above, confirm "Aktifkan", `PUT …/activate`. On success, reload the schemes section, focus its heading, and `toast('Skema <name> aktif.')`.
  - Settings: `Promise.all(SETTING_FORMS.map(f => api('/api/admin/settings/' + f.key)))`. Each key gets its own `<form>` (`fieldset` + `legend` = `title`; inputs from `settingInputs`, `type="text" inputmode="decimal"` (`numeric` for int), `<label for>`, help `Antara <min> dan <max>.`, per-field `.help.err`), a note `Terakhir diubah <formatDateWib(updated_at)>`, and a submit "Simpan". Submit runs `settingValue`. An error goes on its field (`aria-invalid`, focus) and nothing is sent. Otherwise `openDialog` `Simpan <title>?`, body `Perubahan langsung berlaku untuk semua pengguna dan dicatat di log audit.`, confirm "Simpan", `PUT {value}`. On success, toast `Pengaturan disimpan.` and update the note; `setting_invalid` goes in the dialog.
  - Read-only: for `READONLY_SETTINGS`, `GET` each and show `legal_versions` as three `dl.kv` rows (Kebijakan Privasi, Ketentuan Penggunaan, Kebijakan Cookie) and `map_tile_url` as each layer name and URL as text, with the note `Diubah bersama berkas situs oleh pengembang.`
- [ ] **Step 4:** pytest, `node --test`, eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): admin content and settings with scheme activation`.

### Task M5c.7: Laporan and Log Audit

**Files:**
- Modify: `frontend/app/admin/reports.html`, `frontend/app/admin/audit-log.html`, `frontend/public/js/pages/admin-reports.js`, `frontend/public/js/pages/admin-audit-log.js`, `backend/tests/test_frontend_pages.py`

**Interfaces:** Consumes `reportSections`, `auditQuery`, `auditRow`, `AUDIT_COLUMNS`, `AUDIT_ACTION_LABEL`, `adminState` (M5c.3); `renderPager`; `stateCard`.

- [ ] **Step 1: Failing tests**
  - `test_admin_reports_markup`: `app/admin/reports.html` has `div#report`, a button "Muat ulang", and the text `Angka gabungan, tanpa data pribadi.`
  - `test_admin_audit_markup`: `app/admin/audit-log.html` has `form#audit-filter` with `select#af-action` (first option "Semua aksi"; the other options are built by JS from `AUDIT_ACTION_LABEL`, sorted by label) and `input#af-actor` (`inputmode="numeric"`, label "ID pelaku"), submit "Terapkan"; `table#audit-table.cards` with `th` texts equal to `AUDIT_COLUMNS`; `div#audit-pager`; `p#audit-live[role=status]`.
- [ ] **Step 2:** pytest: FAIL.
- [ ] **Step 3: Implement.**
  - Laporan: breadcrumb `Admin > Laporan`. `GET /api/admin/reports/summary` gives one `.card` per `reportSections` section, each with a two-column table (`th scope="row"` label, value). The "Permintaan hapus akun" card adds a link `Lihat di log audit` -> `/admin/audit-log?action=delete_request` and the note `Penghapusan akun dikerjakan pengembang (belum ada tombol di v1).` "Muat ulang" re-fetches and announces `Diperbarui <HH.mm> WIB` in a status line.
  - Log Audit: breadcrumb `Admin > Log Audit`. The filters start from `location.search` (`action`, `actor_id`, digits only). Submit goes to page 1 and calls `history.replaceState`. Rows come from `auditRow`. The Objek cell for `entity === 'user'` links to `/admin/users/<entity_id>`; nothing else links, so the log itself never opens farmer data. Pager, `audit-live` `"<total> catatan."`, empty -> `Tidak ada catatan yang cocok.`, error -> `adminState`.
- [ ] **Step 4:** pytest, `node --test` (`budget.test.js` covers the five new entries), eslint: PASS/clean.
- [ ] **Step 5:** Commit `feat(web): admin reports summary and audit log`.

### Task M5c.8: Verification

**Files:** fixes in M5c files as the checks require.

- [ ] **Step 1:** Full gates: whole pytest suite, `node --test` (record the gzip size of the five admin page entries), eslint. `rg -n "innerHTML|outerHTML|insertAdjacentHTML|#[0-9a-fA-F]{6}\b|console\." frontend/public/js/pages/admin-*.js frontend/public/js/components/user-actions.js frontend/public/js/lib/admin-flow.js` finds nothing. `rg -n "showModal\(" frontend/public/js` still lists only `lib/ui.js`, `components/crop-dialog.js`, `shell.js`.
- [ ] **Step 2: Controller gate (Devan's OK to start PostgreSQL and uvicorn).** Use seed data from M5b.15 plus `python -m app.cli create-admin` and a second admin made through the UI.
- [ ] **Step 3: Flows.**
  - As a farmer, `/admin/users` shows the 403 page (Review Focus 1); after login with `next=/admin/users` the farmer still gets 403, and an admin gets the page.
  - As an admin: search by username and filter by Mitra Industri; suspend a farmer, then try to log in as them (refused) and restore; restore a suspended unverified mitra (status becomes "Menunggu verifikasi"); make the farmer an admin (their open session ends) and remove the access again; check that no action button is offered on the admin's own row (Review Focus 2).
  - Issue a reset code: the code shows only in the dialog, and after "Selesai" `document.body.textContent` no longer contains it (Review Focus 4). Use it on `/auth/reset-password`.
  - Open the farmer's detail and one field and one analysis link: read-only, with no edit control (R78); the audit log shows one `admin_view` per request (Review Focus 5).
  - Change `max_batch_files` to `60` (blocked in the form) and then to `40` (saved, logged as `setting_change` with from/to); activate `thesis_4` and back, checking the Dasbor legend each time.
  - Reports numbers match the seed.
- [ ] **Step 4: Sizes and a11y.** All five admin pages at 360x800, 768x1024 and 1280x800, and at 360x800 with `text_scale: 150`: `scrollWidth <= innerWidth`; tables become cards below 48rem; breadcrumbs only from 768 px; the `/app` nav shows "Admin" only for admins; there is no mode toggle on `/admin/*`; dialogs trap focus, Esc closes them (not while busy), and focus goes back to the row link after a change; every status is text, not colour. Take screenshots at 360 and 1280 for Devan.
- [ ] **Step 5:** Commit fixes `fix(web): M5c verification pass`. Report to Devan with the screenshots, the page budgets and the spec conflicts below.

---

## Rulings made while writing this plan

- R93: Admin HTML lives in `frontend/app/admin/` (outside the web root) and is served only by `_admin_only` rows at the AFD paths `/admin/...`; the `/app/{path}` file fallback returns 404 for `admin/…` so the files are never reachable through `/app/admin/*.html`. Why: reuses `APP_ROOT`, `parse()` and the existing page checks (`ALL_FILES`, `APP_FILES`) unchanged. Cost: one line in `_app_fallback`.
- R94: Sitemap mapping. `/admin/users` = Pengguna (FLOW-05). `/admin/users/{id}` = Detail pengguna, which is the "content" oversight: that user's fields and analyses, read-only and audited (PRD persona "oversee uploaded field content"). `/admin/roles` redirects to `/admin/users?role=admin`, where role grants live in the same list (one role tier, R96). `/admin/content` = Konten & Pengaturan (class schemes and system settings). `/admin/reports` = aggregate counts. `/admin/audit-log` = the log. `/admin` redirects to `/admin/users`. Why: five spec paths with four real pages; no global feed of every farmer's uploads, which would be a bulk read of farmers' data. Cost: there is no cross-user content list; admins reach content per user.
- R95: New backend routes are additive and read-only except the audit rows they write: the `role` list filter, `GET /users/{id}`, `GET /users/{id}/analyses` (audited per page), `GET /health-class-schemes`, `GET /reports/summary`, and `actor_username` on audit rows. Why: the screens cannot be built from the M2 routes alone (no user detail, no per-user analyses, no scheme list, no counts). Cost: five small routes, no migration.
- R96: There is one admin tier (TRD 8, BSD 2.1: `role` is `user | admin`). Any admin may grant or remove admin access for others, never for themselves (backend `self_change`). The PRD/AFD "Super Admin" is not built. See the spec conflicts below. Cost: the AFD rule "Admin: no Admin grants" is not enforced.
- R97: Editable settings are only the keys the backend reads at runtime: `dashboard_alert_rules`, `max_upload_mb`, `max_batch_files`, `default_tile_overlap_px`, `lockout`, `otp`, `trusted_device_days`. `legal_versions` and `map_tile_url` are shown read-only: legal versions are printed in the static legal pages (`test_legal_pages_show_seed_versions`), so changing only the setting would ask users to accept a version whose text does not exist, and tile URLs are a CSP concern for M6. `max_avatar_mb` and `maintenance_message` are not shown at all, because no code reads them yet, so editing them would do nothing. There is no generic JSON editor. Cost: those four keys change only through the database or CLI.
- R98: Laporan shows aggregate counts only (users by status and type, live fields, analyses by status, analyses in the last 7 days, open deletion requests). It writes no audit row because it shows no individual's data. CSV/PDF reports stay on the "Not in v1" list. Cost: none.
- R99: Account deletion requests (TRD "admin-handled in v1") are surfaced (a Laporan count plus an audit-log filter) but not executed. Anonymisation (BSD 6) has no backend yet and stays on the M6 list. Cost: the developer handles deletion by hand during the pilot.
- R100: Admin pages have no Amatir/Profesional toggle and use their own nav list, and the `/app` nav gains "Admin" for admins only after `/api/me` answers. Why: AFD 5 puts the toggle on `/app` screens, and the role is known only after `/api/me`. Cost: the Admin link appears a moment after the page loads.
- R101: Account rows (`GET /api/admin/users`, `GET /api/admin/users/{id}`) are not audited, while farmer data (fields, analyses, images, batches, groups) is. Why: TRD 8 and BSD 2.1 audit "admin viewing another user's data", and the user list is the admin's own work surface (M2.9 decision). Cost: the log does not show which accounts an admin looked at.
- R102: The reset code dialog groups the digits visually and reads them one by one to screen readers. The code never leaves the dialog (Global Constraints). Cost: none.
- No poller on admin pages. Nothing there changes on its own fast enough to need one; Laporan has "Muat ulang". `poller.js` is unchanged.

## Spec conflicts and open questions for Devan

1. **Super Admin.** PRD FR-003, AFD sitemap/FLOW-05/matrix: Admin may only change status and issue resets; only Super Admin may grant Admin or change system settings. TRD 8, BSD 2.1 and the built backend have one `admin` role, which may do all of it. This plan follows TRD/BSD (R96). Should role grants and settings instead be limited, for example hidden in the UI and left to the CLI, until a `super_admin` role exists?
2. **AFD matrix: Admin reads System Settings & Audit Log, Super Admin edits them.** With one tier, M5c lets admins edit the R97 keys. Is that acceptable for the thesis pilot?
3. **Scheme activation scope.** Activating a scheme changes `/api/health-classes` (dashboard legend, insight classes, threshold UI) and real-NDVI analyses, but synthetic analyses keep their model's scheme (`services/analyses.py`). Activating `thesis_4` while Pix2Pix V4 is the default model makes the Dasbor legend (4 classes) disagree with new V4 results (5 classes). Keep the button with the warning copy (as planned), or make schemes read-only in the UI?
4. **Model settings.** The brief mentions model settings, but BSD 5 has no admin model route (default model, selectable flag). Nothing is planned. Should it be added?
5. **Deletion requests** are counted and listed, not executed (R99). Is it OK for anonymisation to wait for M6?
6. **`/admin/content` meaning.** The AFD names it without defining it. This plan uses it for Konten & Pengaturan and puts per-user content oversight on the user detail page (R94). Please confirm.
