# Sawahku M2: Accounts, Profile, Legal (API) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the account API from TRD 6B and 8: farmer and Mitra Industri registration, one-step and two-step login, codes over a `MessageSender`, trusted devices, lockout, rate limits, password reset (incl. admin-assisted), `/api/me` profile, cookie consent API, admin API and audit log.

**Architecture:** New code lives in `backend/app/` next to what M1 built. Cross-cutting pieces go in `app/errors.py`, `app/middleware.py` and `app/services/` (audit, ratelimit, passwords, codes, messaging, sessions). Routers: `app/api/auth.py` (rewritten), `app/api/me.py`, `app/api/consents.py`, `app/api/admin.py`, `app/api/reference.py`. The old frontend (`frontend/app.js`) sends `Authorization: Bearer`; it must keep working until M5, so the session is read from the cookie first and from the Bearer header second, and login still returns `access_token` in the body.

**Tech Stack:** FastAPI, SQLAlchemy 2.0, PostgreSQL 16, bcrypt, python-jose, slowapi 0.1.10, Pillow 12.2, email-validator, pytest + httpx TestClient. No new dependencies.

**Spec:** `D:\Claude Master\DocPrepWeb\TRD.txt` sections 4, 6B, 8; `BSD.txt` sections 2.1, 5, 6. Master plan: `docs/superpowers/plans/2026-12-08-sawahku-v1-rebuild.md` (its Global Constraints apply to every task here).

## Global Constraints

- Every API error body is `{"detail": "<pesan Indonesia>", "code": "<snake_case code>"}`; validation errors are 422 `{"detail": "Ada kolom yang perlu diperbaiki", "code": "validation_error", "errors": [{"field": "<name>", "detail": "<pesan Indonesia>", "code": "<code>"}]}`.
- Every response carries `X-Request-ID` (echo an incoming value matching `^[A-Za-z0-9-]{1,64}$`, else a new uuid4 hex).
- Register: username `^[a-z0-9._]{3,20}$`; phone normalised to E.164 `^\+62[0-9]{8,13}$` from `08...`, `628...` or `+62...` (spaces and dashes removed); password min 8 chars with upper, lower, digit, symbol, max 72 UTF-8 bytes, not in the common-password list; no confirm field; `age_confirmed` must be `true`; `role` in the request is ignored (always `user`); consent rows `terms_of_use` and `privacy_notice` with the versions from app_settings `legal_versions`, time and IP.
- Farmers (`petani`, `kelompok_tani`) log in with username + password, one step. `mitra_industri`: email + password, then a 6-digit WhatsApp code. Codes: 5 min TTL, 5 tries, resend after 60 s, max 5 sends/hour/user, 20/hour/IP, email fallback. Link tokens (email verify, reset by email): 30 min.
- Codes and link tokens are stored only as HMAC-SHA-256 hex (key `OTP_HMAC_KEY`), compared with `hmac.compare_digest`, single use. Codes, tokens and full phone numbers never appear in logs; the console sender prints the message text only when `ENV=dev`.
- Lockout: 5 login failures in 15 min -> 5 min lock (values from app_settings `lockout`). Login and register: 10/min per IP. Code sends: as above.
- Session: JWT HS256, secret from `.env`, TTL `jwt_ttl_hours` (8), claims `sub` (user id as string), `typ` (`session` | `preauth`), `pca` (password_changed_at as int epoch seconds). Cookie `sawahku_session`: HttpOnly, SameSite=Lax, Path=/, Secure when `ENV=prod`. Pre-auth token: 5 min, `typ=preauth` plus `pur` (`login` | `verify_phone`), accepted only by the verify and resend endpoints. A token whose `pca` is older than the user's password_changed_at is rejected.
- Trusted device cookie `sawahku_device`: `secrets.token_urlsafe(32)`, HttpOnly, SameSite=Lax, Secure in prod, 30 days; only its SHA-256 hex is stored in `trusted_devices`.
- Password change or reset sets password_changed_at = now() and revokes every trusted device of the user.
- `user_type` and `ui_mode` grant no permissions. Admin is read-only on farmers' data; every admin view of another user's data writes `audit_logs` (`admin_view`). `audit_logs` is INSERT-only for the app.
- Avatar: JPG/PNG/WebP by content, max 2 MB, re-encoded to WebP 400x400 and 96x96 with EXIF removed, stored under `upload_dir("avatars")` with random names; this is the only re-encoded image.
- Tests run as role `sawahku_app` (conftest `db`/`client`). Install nothing. Do not start or stop PostgreSQL.

## Review Focus

1. A Mitra Industri trusted-device cookie made before a password change must not skip step 2 after it. Test: `test_trusted_device_revoked_after_password_change` (M2.5).
2. A session JWT issued before a password change is rejected after it (cookie and Bearer). Test: `test_old_token_rejected_after_password_change` (M2.2).
3. Forgot-password answers the same body for an unknown identifier and for a known farmer without contact. Test: `test_forgot_password_same_answer_for_unknown_user` (M2.6).
4. A password longer than 72 UTF-8 bytes gives 422 `password_too_long` on register and 401 on login, never a 500. Test: `test_password_over_72_bytes_rejected` (M2.2).
5. A suspended or soft-deleted user's existing token stops working. Test: `test_suspended_user_token_rejected` (M2.2).

---

## Interfaces fixed by this plan

```python
# app/errors.py
class ApiError(HTTPException):
    def __init__(self, status_code: int, detail: str, code: str, headers: dict | None = None): ...
def install_error_handlers(app: FastAPI) -> None
    # HTTPException -> {"detail","code"}; code from ApiError, else status map:
    # 400 bad_request, 401 unauthorized, 403 forbidden, 404 not_found, 409 conflict,
    # 413 too_large, 422 validation_error, 423 account_locked, 429 rate_limited, 500 server_error
    # RequestValidationError -> 422 body above (field = last loc item)

# app/middleware.py
class RequestIdMiddleware  # sets request.state.request_id, adds X-Request-ID response header

# app/services/audit.py
def audit(db: Session, action: str, *, actor_id: int | None = None, entity: str | None = None,
          entity_id: int | None = None, details: dict | None = None, request: Request | None = None) -> None
    # adds AuditLog (ip and request_id from request); caller commits

# app/services/ratelimit.py
limiter: slowapi.Limiter  # key = client IP; on app.state.limiter; 429 body code "rate_limited" + Retry-After

# app/services/passwords.py
def password_problems(pw: str) -> list[str]
    # codes: password_too_short, password_too_long, password_no_upper, password_no_lower,
    #        password_no_digit, password_no_symbol, password_common
def normalize_phone(raw: str) -> str   # E.164 +62..., raises ValueError("phone_invalid")
def mask_phone(e164: str) -> str       # "+6281234567890" -> "0812 •••• 7890"
def mask_email(email: str) -> str      # "budi@contoh.id" -> "b•••@contoh.id"
# data: app/data/common_passwords.txt, one lower-case entry per line, >= 500 entries

# app/services/sessions.py
SESSION_COOKIE = "sawahku_session"; DEVICE_COOKIE = "sawahku_device"
def create_session_token(user: User) -> str
def create_preauth_token(user: User, purpose: Literal["login", "verify_phone"]) -> str
def set_session_cookie(response: Response, token: str) -> None
def clear_session_cookie(response: Response) -> None
def get_current_user(request: Request, db: Session = Depends(get_db)) -> User
    # cookie, then Bearer; typ=session; status active; deleted_at NULL; pca current
    # 401 codes: unauthorized, session_expired, account_suspended
def get_preauth(request: Request, db: Session = Depends(get_db)) -> tuple[User, str]
    # Bearer pre-auth token, typ=preauth; returns (user, purpose)
def require_admin(user: User = Depends(get_current_user)) -> User
def issue_trusted_device(db, user, request, response) -> None
def has_trusted_device(db, user, request) -> bool   # valid, not revoked, not expired; sets last_used_at
def revoke_user_access(db, user) -> None            # password_changed_at = now(); revoke all trusted devices

# app/services/messaging.py
class MessageSender(Protocol):
    def send(self, destination: str, text: str) -> None
class ConsoleSender; class StubSender (keeps `sent: list[tuple[str, str]]` for tests); class SmtpEmailSender
def whatsapp_sender() -> MessageSender   # from settings.whatsapp_provider
def email_sender() -> MessageSender      # SMTP when smtp_host is set, else ConsoleSender

# app/services/codes.py
def issue_code(db, user, purpose, channel: Literal["whatsapp", "email", "admin"], destination: str | None, *,
               ip: str | None, created_by: int | None = None, ttl_seconds: int = 300, bind: str = "") -> str
    # 60 s cooldown (same user+purpose), 5/h/user, 20/h/ip -> ApiError 429 code_cooldown / code_limit
    # (skipped when created_by is set); sends unless channel == "admin"; returns the code
    # hash input f"{purpose}:{user.id}:{bind}:{code}"
def verify_code(db, user, purpose, code: str, *, bind: str = "") -> None
    # latest unconsumed code of that purpose; ApiError 400 code_invalid / code_expired / code_attempts;
    # consumes on success
def issue_link_token(db, user, purpose, destination: str, *, ip) -> str   # channel email_link, 30 min
def consume_link_token(db, token: str, purpose) -> AuthCode               # ApiError 400 link_invalid
```

Route paths are BSD 5 verbatim (`/api/auth/...`, `/api/me...`, `/api/consents/cookies`, `/api/admin/...`, `/api/health-classes`, `/api/model-versions`, `/api/camera-profiles`, `/api/legal/versions`).

---

### Task M2.1: Error format, request id, audit, rate limit, password helpers

**Files:** Create `app/errors.py`, `app/middleware.py`, `app/services/__init__.py`, `app/services/audit.py`, `app/services/ratelimit.py`, `app/services/passwords.py`, `app/data/common_passwords.txt`; modify `app/main.py`; tests `tests/test_errors.py`, `tests/test_passwords.py`.

- [ ] Tests first:
  - `test_404_body_has_code`: GET `/api/fields/999999` as a user -> 404, body keys `detail` and `code`, `code == "not_found"`.
  - `test_validation_error_shape`: POST `/api/auth/login` with `{}` -> 422, `code == "validation_error"`, `errors[0]` has `field`.
  - `test_request_id_header`: any response has `X-Request-ID`; `abc-123` is echoed; `a b` is replaced.
  - `test_audit_writes_row`: `audit(db, "test_action", actor_id=user.id, details={"a": 1})`, flush -> one row.
  - `test_password_problems`: `"Abcdef1!"` -> `[]`; `"Ab1!"` has `password_too_short`; `"abcdefg1!"` has `password_no_upper`; `"Password1!"` has `password_common` when `"password1!"` is in the list (put it in); `"Aa1!" + "é" * 40` has `password_too_long`.
  - `test_normalize_phone`: `"0812-3456-7890"`, `"6281234567890"`, `"+62 812 3456 7890"` -> `"+6281234567890"`; `"12345"` raises ValueError.
  - `test_mask_phone`, `test_mask_email` with the values above.
- [ ] Implement; install handlers and middleware in `app/main.py`; attach `limiter` to `app.state` and register the 429 handler. The limiter is disabled when `ENV=test` unless a test enables it (`limiter.enabled = True` in a fixture that resets it).
- [ ] Old routers that raise plain `HTTPException` keep working (status map gives the code).
- [ ] Full suite green; commit `feat(api): error format, request id, audit and password helpers`.

### Task M2.2: Sessions (cookie + Bearer), logout, 72-byte guard

**Files:** Create `app/services/sessions.py`; modify `app/security.py` (`verify_password` returns False instead of raising for > 72 bytes), `app/api/auth.py` and every router that imports `get_current_user` / `require_admin` (import from `app.services.sessions`); tests `tests/test_sessions.py`.

- [ ] Tests: `test_cookie_session_works` (GET `/api/auth/me` with only the cookie -> 200); `test_bearer_still_works`; `test_preauth_token_rejected_as_session`; `test_old_token_rejected_after_password_change` (token, then `revoke_user_access` with password_changed_at moved 2 s later -> cookie and Bearer both 401 `session_expired`); `test_suspended_user_token_rejected` (status suspended -> 401 `account_suspended`; deleted_at set -> 401 `unauthorized`); `test_logout_clears_cookie` (POST `/api/auth/logout` -> 204, `Set-Cookie` expires `sawahku_session`); `test_password_over_72_bytes_rejected` (old register path or `password_problems` gives `password_too_long`; login with a 73-byte password -> 401, not 500).
- [ ] Login keeps its current body and also sets the cookie (full login rewrite is M2.5).
- [ ] Commit `feat(auth): cookie sessions with password-change stamp`.

### Task M2.3: Message senders and code service

**Files:** Create `app/services/messaging.py`, `app/services/codes.py`; migration `app/migrations/versions/0002_auth_code_admin_channel.py` (extend the `auth_codes.channel` CHECK with `admin`, for admin-issued reset codes) and the matching model `enum_check`; `app/config.py` `smtp_port: int | None`; tests `tests/test_codes.py`.

- [ ] Tests (monkeypatch `whatsapp_sender` / `email_sender` to a `StubSender`): `test_issue_and_verify_code`; `test_code_hash_only_stored` (code_hash != code, length 64); `test_wrong_code_counts_attempts` (5 wrong, then the right code -> `code_attempts`); `test_expired_code` -> `code_expired`; `test_resend_cooldown` -> 429 `code_cooldown`; `test_hourly_limit_per_user` (5 rows with created_at 2-50 min ago, 6th -> 429 `code_limit`); `test_bind_value_must_match` (code issued with bind `+628...1` fails with bind `+628...2`); `test_link_token_single_use`; `test_console_sender_hides_text_outside_dev` (ENV=test, caplog has no code); `test_models_match_migration` stays green.
- [ ] `ConsoleSender` logs `"[whatsapp] ke 0812 •••• 7890: <text>"` only when ENV=dev; otherwise only the masked destination. `SmtpEmailSender` uses `smtplib.SMTP(host, port)` with STARTTLS on 587 and login when user is set.
- [ ] Code = `f"{secrets.randbelow(10**6):06d}"`; hash = HMAC-SHA-256 hex; link token = `secrets.token_urlsafe(32)`, hash = HMAC of `f"{purpose}:{token}"`, looked up by hash.
- [ ] Messages (Indonesian): `"Kode Sawahku Anda: 123456. Berlaku 5 menit. Jangan berikan kode ini kepada siapa pun."`
- [ ] Commit `feat(auth): code service and message senders`.

### Task M2.4: Register (farmer / Mitra Industri) and reference data

**Files:** `app/api/auth.py` (register); `app/schemas/user.py` (`RegisterIn`: `user_type`, `password`, `full_name`, `age_confirmed`, `username?`, `email?`, `phone?`, `company_name?`; no `role` field — extra keys ignored); create `app/api/reference.py`; tests `tests/test_register.py`, `tests/test_reference.py`; replace `tests/test_register_role.py`.

- [ ] Register rules per Global Constraints. Farmers: username required; email/phone not accepted at register. Mitra Industri: email, phone, company_name required; username generated from the email local part (lower-case, characters outside `[a-z0-9._]` removed, cut to 16, padded to 3 with digits, suffixed with 2-4 random digits when taken).
- [ ] Farmer -> 201 `{access_token, token_type, user}` + session cookie, status active. Mitra -> 201 `{pre_auth_token, masked_phone, email}`, status pending; `verify_phone` code by WhatsApp and `verify_email` link by email (link URL `/api/auth/verify-email?token=...`).
- [ ] Taken username/email/phone -> 409 `username_taken` / `email_taken` / `phone_taken` (checked on submit only; no separate availability endpoint).
- [ ] Reference (public): `GET /api/legal/versions` (app_settings `legal_versions`); `GET /api/health-classes` (active scheme with classes ordered by sort order); `GET /api/model-versions?selectable=true` (pix2pix_v4 first, then pix2pix_v3; no checkpoint paths in the body); `GET /api/camera-profiles`.
- [ ] Tests: `test_register_farmer_active_with_session` (two consent rows with versions, audit `register`); `test_register_requires_age_confirmed` (422 `age_not_confirmed`); `test_register_role_ignored`; `test_register_mitra_pending_sends_code`; `test_register_mitra_requires_company_email_phone`; `test_register_duplicate_username_409` (+ email, phone); `test_register_weak_password` (422, `errors` carry `password_*` codes); `test_register_rate_limited` (11th in a minute -> 429); `test_model_versions_selectable`; `test_legal_versions`; `test_health_classes_active_scheme` (5 classes, colours from Global Constraints of the master plan).
- [ ] Remove the M1.5 `age_confirmed_at=now` shortcut.
- [ ] Commit `feat(auth): register farmers and Mitra Industri with consent`.

### Task M2.5: Login, lockout, verify, resend, trusted devices

**Files:** `app/api/auth.py`; tests `tests/test_login.py`.

- [ ] `POST /api/auth/login {identifier, password, remember?}`. Identifier matches `username` (lower-cased) or `email` (case-insensitive). Farmers and admins: `{access_token, token_type: "bearer", user}` + cookie, `last_login_at`. Mitra Industri with a valid trusted device: same as farmers. Mitra Industri otherwise: `{pre_auth_token, masked_phone, full_name, email}` and a `login` code by WhatsApp. Pending Mitra (right password) -> 403 `account_pending` with a pre-auth token (purpose verify_phone) in the body. Suspended (right password) -> 403 `account_suspended`.
- [ ] Wrong identifier or password -> 401 `invalid_credentials`, same body; unknown identifier still runs bcrypt against a fixed dummy hash.
- [ ] Lockout: each failure for a known user writes audit `login_failed` (entity `user`, entity_id user id). When the failures in the window reach `max_failures`, write `account_locked`; while locked (last `account_locked` younger than `lock_minutes`) answer 423 `account_locked` with `Retry-After`, even with the right password.
- [ ] `POST /api/auth/login/verify {code, trust_device}` (pre-auth `login`) -> session cookie + `{access_token, token_type, user}`; `trust_device` sets the device cookie. `POST /api/auth/code/resend {channel: whatsapp|email}` (pre-auth `login` or `verify_phone`); email channel needs a verified email for `login`, any email for `verify_phone`. `POST /api/auth/verify-phone {code}` (pre-auth `verify_phone`) -> phone_verified_at, status active, session. `GET /api/auth/verify-email?token=` -> email_verified_at, 303 to `/?email_verified=1` (bad token: 303 to `/?email_verified=0`).
- [ ] Tests: `test_farmer_login_one_step`; `test_mitra_login_two_step`; `test_mitra_wrong_code`; `test_preauth_cannot_call_me`; `test_trusted_device_skips_step2`; `test_trusted_device_revoked_after_password_change`; `test_lockout_after_5_failures`; `test_resend_email_channel`; `test_verify_phone_activates_mitra`; `test_verify_email_link`; `test_pending_mitra_gets_verify_phone_token`; `test_login_rate_limited`.
- [ ] Commit `feat(auth): one- and two-step login, lockout, trusted devices`.

### Task M2.6: Password forgot / reset and admin-assisted reset

**Files:** `app/api/auth.py`; create `app/api/admin.py` with only `POST /api/admin/users/{id}/password-reset`; tests `tests/test_password_reset.py`.

- [ ] `POST /api/auth/password/forgot {identifier, channel?}`: verified phone (and channel not `email`) -> WhatsApp code, purpose password_reset, body `{sent: "whatsapp", masked: "0812 •••• 7890"}`; verified email -> link by email, `{sent: "email", masked: "b•••@contoh.id"}`; otherwise (unknown, or no verified contact) 200 `{sent: null, detail: "Hubungi admin atau ketua kelompok tani untuk mengatur ulang kata sandi."}`. Rate limited 10/min per IP.
- [ ] `POST /api/auth/password/reset {identifier, code? | token?, new_password}`: verify code (purpose password_reset, any channel incl. `admin`) or link; password rules; `revoke_user_access`; audit `password_reset`; 200 without a session.
- [ ] Admin: 6-digit code, channel `admin`, destination NULL-safe (`"-"`), `created_by` = admin id, TTL 24 h, body `{code, expires_at}`, audit `admin_password_reset`. Target admin -> 403 `forbidden`.
- [ ] Tests: `test_forgot_password_same_answer_for_unknown_user`; `test_reset_by_whatsapp_code`; `test_reset_by_email_link`; `test_admin_reset_code_for_farmer`; `test_reset_revokes_old_sessions_and_devices`; `test_reset_weak_password_rejected`; `test_admin_cannot_reset_admin`.
- [ ] Commit `feat(auth): password reset by code, link and admin`.

### Task M2.7: Profile `/api/me`

**Files:** Create `app/api/me.py`, `app/schemas/me.py`; tests `tests/test_me.py`. Keep `GET /api/auth/me` as is (old frontend).

- [ ] `GET /api/me`: profile with `email_verified`, `phone_verified`, `masked_phone`, `avatar_url` (`/api/me/avatar/400` or null), preferences, ui_mode, password_changed_at. No hashes.
- [ ] `PATCH /api/me` (full_name, username, nickname, domicile, bio <= 160, user_type, company_name, ui_mode). Switching to mitra_industri needs company_name plus verified email and phone, else 422 `mitra_needs_contact`. Audit `user_type_change` when it changes.
- [ ] `POST /api/me/avatar` (multipart `file`), `DELETE /api/me/avatar`, `GET /api/me/avatar/{size}` (`400` | `96`, owner only). Pillow open + verify; format JPEG/PNG/WEBP else 422 `avatar_type`; > 2 MB -> 413 `too_large`; `ImageOps.exif_transpose`, centre-crop square, WebP without EXIF; previous files deleted.
- [ ] `POST /api/me/contact {phone | email}`: phone -> WhatsApp code purpose change_contact with `bind=<new E.164>`; email -> 6-digit code by email with `bind=<new email>`. Taken -> 409. `POST /api/me/contact/verify {phone | email, code}` -> `verify_code(..., bind=value)`, then set the value and its verified_at; audit `contact_change`. The old value stays until verified.
- [ ] `POST /api/me/password {current_password, new_password}`: wrong current -> 400 `wrong_password`; rules; `revoke_user_access`; new session cookie for this device; audit `password_change`.
- [ ] `PUT /api/me/preferences {text_scale: 100|112|125|150, high_contrast: bool, cursor: normal|large|xlarge, reduce_motion: bool}`.
- [ ] `GET /api/me/export`: JSON attachment (`Content-Disposition: attachment; filename="sawahku-data-saya.json"`) with profile, consents, cookie consents, fields, images metadata and analyses summary; no hashes or file paths. `POST /api/me/delete-request` -> 202, audit `delete_request`.
- [ ] Tests: `test_get_me`; `test_patch_me_username_taken`; `test_patch_bio_too_long`; `test_switch_to_mitra_needs_contact`; `test_avatar_upload_reencoded_no_exif` (JPEG with EXIF -> WebP 400x400 without EXIF); `test_avatar_rejects_gif_and_big`; `test_change_contact_phone_flow`; `test_change_password_revokes_devices`; `test_preferences_validation`; `test_export_has_no_hashes`.
- [ ] Commit `feat(api): profile, avatar, contact, password and preferences`.

### Task M2.8: Cookie consent API

**Files:** Create `app/api/consents.py`; tests `tests/test_consents.py`.

- [ ] `GET /api/consents/cookies`: logged-in -> latest row of the user; visitor -> parsed `sawahku_consent` cookie or `{choice: null}`. Session optional (no 401).
- [ ] `PUT /api/consents/cookies {functional, analytics, marketing, choice}`; `accept_all` forces all true, `reject_non_essential` all false. Sets cookie `sawahku_consent` (JSON `{functional, analytics, marketing, choice, version, date}`, 365 days, SameSite=Lax, readable by JS). Row in `cookie_consents` for logged-in users, and for visitors only when cookie `sawahku_anon` (uuid) is present. Version from app_settings `legal_versions.cookie_policy`.
- [ ] Tests: `test_visitor_consent_cookie_no_row`; `test_visitor_with_anon_id_row`; `test_logged_in_consent_row`; `test_accept_all_forces_true`.
- [ ] Commit `feat(api): cookie consent`.

### Task M2.9: Admin API

**Files:** `app/api/admin.py`; `app/cli.py` (create_admin: catch IntegrityError, print a clean Indonesian message, exit 1); tests `tests/test_admin.py`.

- [ ] `GET /api/admin/users?status=&user_type=&q=&page=&limit=` (limit max 100, default 20; `{items, total, page, limit}`; no hashes); `PATCH /api/admin/users/{id} {status?, role?}` (own account -> 400 `self_change`; audit `status_change` / `role_change`); `GET /api/admin/users/{id}/fields` (read-only, audit `admin_view`); `GET /api/admin/audit-logs?action=&actor_id=&page=&limit=`; `GET` and `PUT /api/admin/settings/{key} {value}` (validation: `dashboard_alert_rules` numbers 0-100; `lockout` and `otp` positive ints; `max_upload_mb` 1-30; `max_batch_files` 1-50; `max_avatar_mb` 1-2; `default_tile_overlap_px` 0-128; `maintenance_message` string or null; `map_tile_url` object with https `url`; `legal_versions` object of strings; unknown key 404; invalid 422 `setting_invalid`; audit `setting_change`); `PUT /api/admin/health-class-schemes/{id}/activate` (exactly one active after, audit `scheme_change`).
- [ ] Every route admin-only. Tests: `test_admin_list_users_no_hashes`; `test_admin_suspend_user_blocks_token`; `test_admin_cannot_change_self`; `test_admin_view_fields_audited`; `test_setting_validation`; `test_activate_scheme_single_active`; `test_non_admin_forbidden` (parametrised over routes); `test_create_admin_duplicate_email_clean_error`.
- [ ] Commit `feat(api): admin users, settings, audit log`.

## Self-review notes

- Spec coverage: TRD 6B register/login/verify/reset/profile/preferences/legal versions/cookie consent -> M2.4-M2.8; TRD 8 roles, admin read-only + audit, age gate, codes, rate limits -> M2.1-M2.9. BSD 6 retention purges and account anonymisation run in the M3 worker's housekeeping or M6; delete-request only records the request here.
- Legal pages are static HTML in M5a; this milestone serves their versions.
- Deferred minors closed here: smtp_port int (M2.3); UserRegister.role (M2.4); create_admin IntegrityError (M2.9); login ignores status/deleted_at (M2.2, M2.5); bcrypt > 72 bytes (M2.2).
- CSRF: SameSite=Lax cookie plus JSON-only bodies on state-changing routes; a CSRF token is not added in v1 (TRD 8 lists the cookie approach as acceptable). Recorded for M6 review.
