"""
app/api/auth.py — Endpoint autentikasi

Endpoints:
    POST /api/auth/register      → daftar akun baru
    POST /api/auth/login         → login (petani satu langkah, Mitra Industri dua langkah)
    POST /api/auth/login/verify  → langkah 2 Mitra Industri (kode WhatsApp)
    POST /api/auth/code/resend   → kirim ulang kode (WhatsApp atau email)
    POST /api/auth/verify-phone  → verifikasi nomor WhatsApp, akun jadi aktif
    GET  /api/auth/verify-email  → tautan verifikasi email
    GET  /api/auth/me            → data user yang sedang login (butuh token)
"""

from __future__ import annotations

import logging
import math
import re
import secrets
from datetime import UTC, datetime, timedelta

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, Request, Response, status
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import ApiError, SendError
from app.models import AppSetting, AuditLog, AuthCode, Consent, User
from app.schemas.user import (
    CodeIn,
    ForgotIn,
    LoginVerifyIn,
    RegisterIn,
    ResendIn,
    ResetIn,
    TokenResponse,
    UserLogin,
    UserOut,
)
from app.security import (
    hash_password,
    verify_password,
)
from app.services.audit import audit, client_ip
from app.services.codes import consume_link_token, issue_code, issue_link_token, verify_code
from app.services.passwords import mask_email, mask_phone, normalize_phone, password_problems
from app.services.ratelimit import limiter
from app.services.sessions import (
    clear_session_cookie,
    create_preauth_token,
    create_session_token,
    get_current_user,
    get_preauth,
    has_trusted_device,
    issue_trusted_device,
    revoke_user_access,
    set_session_cookie,
)

log = logging.getLogger("sawahku.auth")
router = APIRouter(prefix="/api/auth", tags=["Auth"])

# ---- Endpoints ----

PASSWORD_MESSAGES = {
    "password_too_short": "Kata sandi minimal 8 karakter",
    "password_too_long": "Kata sandi maksimal 72 byte",
    "password_no_upper": "Kata sandi harus memuat huruf besar",
    "password_no_lower": "Kata sandi harus memuat huruf kecil",
    "password_no_digit": "Kata sandi harus memuat angka",
    "password_no_symbol": "Kata sandi harus memuat simbol",
    "password_common": "Kata sandi terlalu umum, pilih yang lain",
}
USERNAME_RE = re.compile(r"^[a-z0-9._]{3,20}$")
DUMMY_HASH = hash_password("sawahku-dummy-password")  # unknown identifiers still pay for one bcrypt check


def _generate_username(db: Session, email: str) -> str:
    base = re.sub(r"[^a-z0-9._]", "", email.partition("@")[0].lower())[:16]
    base += "".join(secrets.choice("0123456789") for _ in range(max(3 - len(base), 0)))
    name = base
    while db.scalar(select(User.id).where(User.username == name)):
        name = base + "".join(secrets.choice("0123456789") for _ in range(secrets.choice((2, 3, 4))))
    return name


def _register_errors(body: RegisterIn) -> tuple[list[dict], str | None, str | None]:
    """Returns (errors, normalised phone, validated email); farmers' email/phone are ignored."""
    errs: list[dict] = []

    def bad(field: str, code: str, detail: str) -> None:
        errs.append({"field": field, "detail": detail, "code": code})

    if body.age_confirmed is not True:
        bad("age_confirmed", "age_not_confirmed", "Anda harus menyatakan berusia 21 tahun atau lebih")
    for code in password_problems(body.password):
        bad("password", code, PASSWORD_MESSAGES[code])
    phone = email = None
    if body.user_type == "mitra_industri":
        try:
            email = validate_email(body.email or "", check_deliverability=False).normalized
        except EmailNotValidError:
            bad("email", "email_invalid", "Alamat email tidak valid")
        try:
            phone = normalize_phone(body.phone or "")
        except ValueError:
            bad("phone", "phone_invalid", "Nomor telepon tidak valid")
        if not (body.company_name or "").strip():
            bad("company_name", "company_name_required", "Nama perusahaan wajib diisi")
    elif not USERNAME_RE.match((body.username or "").lower()):
        bad("username", "username_invalid", "Nama pengguna 3-20 karakter: huruf kecil, angka, titik, atau garis bawah")
    return errs, phone, email


@router.post("/register", status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
def register(request: Request, body: RegisterIn, response: Response, db: Session = Depends(get_db)):
    """Daftar petani (aktif, langsung masuk) atau Mitra Industri (menunggu verifikasi WhatsApp)."""
    errs, phone, email = _register_errors(body)
    if errs:
        raise ApiError(422, "Ada kolom yang perlu diperbaiki", "validation_error", errors=errs)
    mitra = body.user_type == "mitra_industri"
    username = _generate_username(db, email) if mitra else body.username.lower()
    for column, value, code, msg in (
        (User.username, username, "username_taken", "Nama pengguna sudah dipakai"),
        (User.email, email, "email_taken", "Email sudah terdaftar"),
        (User.phone, phone, "phone_taken", "Nomor telepon sudah terdaftar"),
    ):
        if value and db.scalar(select(User.id).where(column == value)):
            raise ApiError(409, msg, code)

    now = datetime.now(UTC)
    ip = client_ip(request)
    user = User(
        username=username,
        email=email,
        phone=phone,
        password_hash=hash_password(body.password),
        full_name=body.full_name.strip(),
        user_type=body.user_type,
        company_name=body.company_name.strip() if mitra else None,
        status="pending" if mitra else "active",
        age_confirmed_at=now,
    )
    try:
        db.add(user)
        db.flush()
        versions = db.scalar(select(AppSetting.value).where(AppSetting.key == "legal_versions"))
        for kind in ("terms_of_use", "privacy_notice"):
            db.add(Consent(user_id=user.id, kind=kind, document_version=versions[kind], accepted_at=now, ip=ip))
        audit(
            db,
            "register",
            actor_id=user.id,
            entity="user",
            entity_id=user.id,
            details={"user_type": user.user_type},
            request=request,
        )
        if mitra:
            issue_code(db, user, "verify_phone", "whatsapp", phone, ip=ip)
            issue_link_token(db, user, "verify_email", email, ip=ip)
        db.commit()
    except IntegrityError as e:  # a concurrent register won the unique index after our pre-check
        db.rollback()
        name = getattr(getattr(e.orig, "diag", None), "constraint_name", None) or ""
        for key, code, msg in (
            ("username", "username_taken", "Nama pengguna sudah dipakai"),
            ("email", "email_taken", "Email sudah terdaftar"),
            ("phone", "phone_taken", "Nomor telepon sudah terdaftar"),
        ):
            if key in name:
                raise ApiError(409, msg, code) from None
        raise ApiError(409, "Data sudah terdaftar", "conflict") from None
    except Exception:  # ApiError, SendError (503 by the global handler) or a bug: undo, then re-raise
        db.rollback()
        raise
    if mitra:
        return {
            "pre_auth_token": create_preauth_token(user, "verify_phone"),
            "masked_phone": mask_phone(phone),
            "email": email,
        }
    token = create_session_token(user)
    set_session_cookie(response, token)
    return TokenResponse(access_token=token, user=UserOut.model_validate(user))


def _now() -> datetime:
    return datetime.now(UTC)


def _lock_seconds_left(db: Session, user: User, cfg: dict) -> int:
    last = db.scalar(
        select(func.max(AuditLog.created_at)).where(
            AuditLog.action == "account_locked", AuditLog.entity == "user", AuditLog.entity_id == user.id
        )
    )
    if last is None:
        return 0
    return max(math.ceil((last + timedelta(minutes=cfg["lock_minutes"]) - _now()).total_seconds()), 0)


def _record_failure(db: Session, user: User, cfg: dict, request: Request) -> None:
    """Audit the failure and lock the account once the window holds max_failures; commits."""
    audit(db, "login_failed", entity="user", entity_id=user.id, request=request)
    db.flush()
    mine = (AuditLog.entity == "user", AuditLog.entity_id == user.id)
    # failures from before the last lock do not count again once it has passed
    last_lock = db.scalar(select(func.max(AuditLog.id)).where(AuditLog.action == "account_locked", *mine))
    since = _now() - timedelta(minutes=cfg["window_minutes"])
    if user.last_login_at and user.last_login_at > since:  # a successful login clears earlier failures
        since = user.last_login_at
    failures = db.scalar(
        select(func.count()).where(
            AuditLog.action == "login_failed", *mine, AuditLog.id > (last_lock or 0), AuditLog.created_at > since
        )
    )
    if failures >= cfg["max_failures"]:
        audit(db, "account_locked", entity="user", entity_id=user.id, details={"failures": failures}, request=request)
    db.commit()


def _start_session(db: Session, user: User, response: Response) -> TokenResponse:
    user.last_login_at = _now()
    db.commit()
    token = create_session_token(user)
    set_session_cookie(response, token)
    return TokenResponse(access_token=token, user=UserOut.model_validate(user))


def _send_login_code(db: Session, user: User, purpose: str, request: Request) -> None:
    """Send a WhatsApp code and commit. Within the 60 s cooldown nothing is sent, and the code
    already sent stays valid; the hourly cap (code_limit) still answers 429."""
    try:
        issue_code(db, user, purpose, "whatsapp", user.phone, ip=client_ip(request))
    except ApiError as e:
        if e.code != "code_cooldown":
            raise
    db.commit()


def _preauth_user(preauth: tuple[User, str], *purposes: str) -> User:
    user, pur = preauth
    if pur not in purposes:
        raise ApiError(401, "Silakan masuk terlebih dahulu", "unauthorized", headers={"WWW-Authenticate": "Bearer"})
    return user


def _find_user(db: Session, identifier: str) -> User | None:
    ident = identifier.strip()
    return db.scalar(
        select(User).where(or_(User.username == ident.lower(), User.email == ident), User.deleted_at.is_(None))
    )


@router.post("/login")
@limiter.limit("10/minute")
def login(request: Request, body: UserLogin, response: Response, db: Session = Depends(get_db)):
    """Petani dan admin: langsung dapat sesi. Mitra Industri: token pra-masuk + kode WhatsApp,
    kecuali dari perangkat tepercaya."""
    user = _find_user(db, body.identifier)
    cfg = db.scalar(select(AppSetting.value).where(AppSetting.key == "lockout"))
    if user is not None and (left := _lock_seconds_left(db, user, cfg)):
        raise ApiError(
            423,
            "Akun dikunci sementara karena terlalu banyak percobaan gagal. Coba lagi nanti.",
            "account_locked",
            headers={"Retry-After": str(left)},
        )
    if not verify_password(body.password, user.password_hash if user else DUMMY_HASH) or user is None:
        if user is not None:
            _record_failure(db, user, cfg, request)
        raise ApiError(401, "Nama pengguna/email atau kata sandi salah", "invalid_credentials")
    if user.status == "suspended":
        raise ApiError(403, "Akun Anda ditangguhkan", "account_suspended")
    if user.status != "active":
        body_ = {
            "detail": "Nomor WhatsApp belum diverifikasi",
            "code": "account_pending",
            "pre_auth_token": create_preauth_token(user, "verify_phone"),
        }
        if user.phone:
            _send_login_code(db, user, "verify_phone", request)
            body_["masked_phone"] = mask_phone(user.phone)
        return JSONResponse(body_, status_code=403)
    if user.role != "admin" and user.user_type == "mitra_industri" and not has_trusted_device(db, user, request):
        _send_login_code(db, user, "login", request)
        return {
            "pre_auth_token": create_preauth_token(user, "login"),
            "masked_phone": mask_phone(user.phone),
            "full_name": user.full_name,
            "email": user.email,
        }
    return _start_session(db, user, response)


@router.post("/login/verify", response_model=TokenResponse)
@limiter.limit("10/minute")
def login_verify(
    request: Request,
    body: LoginVerifyIn,
    response: Response,
    db: Session = Depends(get_db),
    preauth: tuple[User, str] = Depends(get_preauth),
):
    """Langkah 2 Mitra Industri: kode WhatsApp/email, opsional percayai perangkat ini 30 hari."""
    user = _preauth_user(preauth, "login")
    verify_code(db, user, "login", body.code)
    if body.trust_device:
        issue_trusted_device(db, user, request, response)
    return _start_session(db, user, response)


@router.post("/code/resend")
@limiter.limit("10/minute")
def resend_code(
    request: Request, body: ResendIn, db: Session = Depends(get_db), preauth: tuple[User, str] = Depends(get_preauth)
):
    user, purpose = _preauth_user(preauth, "login", "verify_phone"), preauth[1]
    if body.channel == "email":
        # login codes only go to a verified email; while verifying the phone any email on file is fine
        if not user.email or (purpose == "login" and user.email_verified_at is None):
            raise ApiError(400, "Email belum terverifikasi, gunakan WhatsApp", "email_unverified")
        destination, masked = user.email, mask_email(user.email)
    else:
        if not user.phone:
            raise ApiError(400, "Nomor WhatsApp belum terdaftar", "phone_missing")
        destination, masked = user.phone, mask_phone(user.phone)
    issue_code(db, user, purpose, body.channel, destination, ip=client_ip(request))
    db.commit()
    return {"channel": body.channel, "destination": masked}


@router.post("/verify-phone", response_model=TokenResponse)
@limiter.limit("10/minute")
def verify_phone(
    request: Request,
    body: CodeIn,
    response: Response,
    db: Session = Depends(get_db),
    preauth: tuple[User, str] = Depends(get_preauth),
):
    """Kode verify_phone benar: nomor terverifikasi, akun Mitra Industri aktif, langsung masuk."""
    user = _preauth_user(preauth, "verify_phone")
    row = verify_code(db, user, "verify_phone", body.code)
    # a code that arrived by email proves the email, not the phone
    setattr(user, "phone_verified_at" if row.channel == "whatsapp" else "email_verified_at", _now())
    user.status = "active"
    return _start_session(db, user, response)


@router.get("/verify-email")
def verify_email(token: str = "", db: Session = Depends(get_db)):
    try:
        row = consume_link_token(db, token, "verify_email")
    except ApiError:
        return RedirectResponse("/?email_verified=0", status_code=303)
    db.get(User, row.user_id).email_verified_at = _now()
    db.commit()
    return RedirectResponse("/?email_verified=1", status_code=303)


FORGOT_DETAIL = (
    "Bila akun ditemukan dan memiliki WhatsApp atau email yang sudah diverifikasi, kode atau tautan atur ulang sudah "
    "dikirim. Akun tanpa WhatsApp atau email: hubungi admin atau ketua kelompok tani."
)


@router.post("/password/forgot")
@limiter.limit("10/minute")
def forgot_password(request: Request, body: ForgotIn, db: Session = Depends(get_db)):
    """Kode WhatsApp atau tautan email; jawabannya sama untuk setiap akun (tanpa celah enumerasi)."""
    user = _find_user(db, body.identifier)
    ip = client_ip(request)
    send = None
    if user and user.phone and user.phone_verified_at and body.channel != "email":
        send = lambda: issue_code(db, user, "password_reset", "whatsapp", user.phone, ip=ip)  # noqa: E731
    elif user and user.email and user.email_verified_at:
        send = lambda: issue_link_token(db, user, "password_reset", user.email, ip=ip)  # noqa: E731
    if send:
        # shortcut: send runs inline (timing differs); move to a background task when a real WhatsApp provider is set
        try:
            send()
        except ApiError as e:  # cooldown or send caps: an error here would reveal that the account exists
            if e.code not in ("code_cooldown", "code_limit"):
                raise
        except SendError as e:
            db.rollback()  # drop the unsent code
            log.warning("pengiriman kode atur ulang gagal (%s)", type(e.__cause__).__name__)
    db.commit()
    return {"sent": "maybe", "detail": FORGOT_DETAIL}


@router.post("/password/reset")
@limiter.limit("10/minute")
def reset_password(request: Request, body: ResetIn, db: Session = Depends(get_db)):
    """Kata sandi baru dengan kode (WhatsApp atau admin) atau tautan email; tidak membuka sesi."""
    problems = password_problems(body.new_password)
    if problems:
        raise ApiError(
            422,
            "Ada kolom yang perlu diperbaiki",
            "validation_error",
            errors=[{"field": "new_password", "detail": PASSWORD_MESSAGES[c], "code": c} for c in problems],
        )
    user = _find_user(db, body.identifier)
    if body.token:
        row = consume_link_token(db, body.token, "password_reset")
        if user is None or row.user_id != user.id:
            raise ApiError(400, "Tautan tidak valid atau sudah kedaluwarsa", "link_invalid")
    elif user is None or not body.code:
        raise ApiError(400, "Kode tidak valid", "code_invalid")
    else:
        verify_code(db, user, "password_reset", body.code)
    user.password_hash = hash_password(body.new_password)
    revoke_user_access(db, user)
    # no other open reset code or link (e.g. a 24 h admin code) may outlive this reset
    db.execute(
        update(AuthCode)
        .where(AuthCode.user_id == user.id, AuthCode.purpose == "password_reset", AuthCode.consumed_at.is_(None))
        .values(consumed_at=_now())
    )
    audit(db, "password_reset", actor_id=user.id, entity="user", entity_id=user.id, request=request)
    db.commit()
    return {"detail": "Kata sandi berhasil diubah. Silakan masuk."}


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout():
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_session_cookie(response)
    return response


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    """
    Ambil data user yang sedang login.

    Butuh header: Authorization: Bearer <token>
    """
    return current_user
