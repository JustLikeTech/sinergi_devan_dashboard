"""
app/api/auth.py — Endpoint autentikasi

Endpoints:
    POST /api/auth/register  → daftar akun baru
    POST /api/auth/login     → login, dapat JWT token
    GET  /api/auth/me        → data user yang sedang login (butuh token)
"""

from __future__ import annotations

import re
import secrets
from datetime import datetime, timezone

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import ApiError
from app.models import AppSetting, Consent, User
from app.schemas.user import RegisterIn, UserLogin, UserOut, TokenResponse
from app.security import (
    hash_password,
    verify_password,
)
from app.services.audit import audit, client_ip
from app.services.codes import SendError, issue_code, issue_link_token
from app.services.passwords import mask_phone, normalize_phone, password_problems
from app.services.ratelimit import limiter
from app.services.sessions import (
    clear_session_cookie, create_preauth_token, create_session_token, get_current_user,
    set_session_cookie,
)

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
        bad("username", "username_invalid",
            "Nama pengguna 3-20 karakter: huruf kecil, angka, titik, atau garis bawah")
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
    for column, value, code, msg in ((User.username, username, "username_taken", "Nama pengguna sudah dipakai"),
                                     (User.email, email, "email_taken", "Email sudah terdaftar"),
                                     (User.phone, phone, "phone_taken", "Nomor telepon sudah terdaftar")):
        if value and db.scalar(select(User.id).where(column == value)):
            raise ApiError(409, msg, code)

    now = datetime.now(timezone.utc)
    ip = client_ip(request)
    user = User(username=username, email=email, phone=phone, password_hash=hash_password(body.password),
                full_name=body.full_name.strip(), user_type=body.user_type,
                company_name=body.company_name.strip() if mitra else None,
                status="pending" if mitra else "active", age_confirmed_at=now)
    try:
        db.add(user)
        db.flush()
        versions = db.scalar(select(AppSetting.value).where(AppSetting.key == "legal_versions"))
        for kind in ("terms_of_use", "privacy_notice"):
            db.add(Consent(user_id=user.id, kind=kind, document_version=versions[kind], accepted_at=now, ip=ip))
        audit(db, "register", actor_id=user.id, entity="user", entity_id=user.id,
              details={"user_type": user.user_type}, request=request)
        if mitra:
            issue_code(db, user, "verify_phone", "whatsapp", phone, ip=ip)
            issue_link_token(db, user, "verify_email", email, ip=ip)
        db.commit()
    except IntegrityError as e:  # a concurrent register won the unique index after our pre-check
        db.rollback()
        name = getattr(getattr(e.orig, "diag", None), "constraint_name", None) or ""
        for key, code, msg in (("username", "username_taken", "Nama pengguna sudah dipakai"),
                               ("email", "email_taken", "Email sudah terdaftar"),
                               ("phone", "phone_taken", "Nomor telepon sudah terdaftar")):
            if key in name:
                raise ApiError(409, msg, code)
        raise ApiError(409, "Data sudah terdaftar", "conflict")
    except ApiError:
        db.rollback()
        raise
    except SendError as exc:
        db.rollback()
        raise ApiError(503, "Kode belum bisa dikirim. Coba lagi beberapa saat lagi.", "send_failed") from exc
    except Exception:  # anything else is a bug: undo, then let it surface as a logged 500
        db.rollback()
        raise
    if mitra:
        return {"pre_auth_token": create_preauth_token(user, "verify_phone"),
                "masked_phone": mask_phone(phone), "email": email}
    token = create_session_token(user)
    set_session_cookie(response, token)
    return TokenResponse(access_token=token, user=UserOut.model_validate(user))


@router.post("/login", response_model=TokenResponse)
def login(body: UserLogin, response: Response, db: Session = Depends(get_db)):
    """
    Login dengan username (atau email) + password.

    Returns:
        JWT access token (berlaku sesuai JWT_TTL_HOURS) + data user.
    """
    user = db.query(User).filter(
        or_(User.username == body.username.lower(), User.email == body.username)
    ).first()

    if not user or not verify_password(body.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Username atau password salah",
        )

    token = create_session_token(user)
    set_session_cookie(response, token)

    return TokenResponse(
        access_token=token,
        user=UserOut.model_validate(user),
    )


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