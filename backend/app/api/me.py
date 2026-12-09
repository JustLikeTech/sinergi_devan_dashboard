"""
app/api/me.py — Profil pengguna yang sedang masuk

Endpoints: GET/PATCH /api/me, avatar, kontak, kata sandi, preferensi, ekspor data, permintaan hapus akun.
"""

from __future__ import annotations

import io
import json
import uuid
from datetime import UTC, datetime

from email_validator import EmailNotValidError, validate_email
from fastapi import APIRouter, Depends, File, Request, Response, UploadFile, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse
from PIL import Image as PilImage
from PIL import ImageOps, UnidentifiedImageError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.auth import PASSWORD_MESSAGES, USERNAME_RE
from app.config import upload_dir
from app.db import get_db
from app.errors import ApiError
from app.models import Consent, CookieConsent, Field, Image, NdviAnalysis, User
from app.schemas.me import ContactIn, ContactVerifyIn, PasswordIn, PreferencesIn, ProfileIn
from app.schemas.user import TokenResponse, UserOut
from app.security import hash_password, verify_password
from app.services.audit import audit, client_ip
from app.services.codes import issue_code, verify_code
from app.services.passwords import mask_email, mask_phone, normalize_phone, password_problems
from app.services.ratelimit import limiter
from app.services.sessions import create_session_token, get_current_user, revoke_user_access, set_session_cookie

router = APIRouter(prefix="/api/me", tags=["Profil"])

AVATAR_MAX_BYTES = 2 * 1024 * 1024
AVATAR_SIZES = (400, 96)
AVATAR_MAX_PIXELS = 25_000_000  # above a 24 MP phone photo; checked on the lazy header, before decoding


def _profile(u: User) -> dict:
    return {
        "id": u.id,
        "username": u.username,
        "full_name": u.full_name,
        "nickname": u.nickname,
        "domicile": u.domicile,
        "bio": u.bio,
        "user_type": u.user_type,
        "company_name": u.company_name,
        "role": u.role,
        "status": u.status,
        "ui_mode": u.ui_mode,
        "preferences": u.preferences or {},
        "email": u.email,
        "email_verified": u.email_verified_at is not None,
        "phone_verified": u.phone_verified_at is not None,
        "masked_phone": mask_phone(u.phone) if u.phone else None,
        "avatar_url": f"/api/me/avatar/400?v={u.avatar_path.partition('_')[0]}" if u.avatar_path else None,
        "password_changed_at": u.password_changed_at,
        "created_at": u.created_at,
    }


def _bad(field: str, code: str, detail: str) -> ApiError:
    return ApiError(
        422,
        "Ada kolom yang perlu diperbaiki",
        "validation_error",
        errors=[{"field": field, "detail": detail, "code": code}],
    )


@router.get("")
def get_profile(user: User = Depends(get_current_user)):
    return _profile(user)


@router.patch("")
def update_profile(
    body: ProfileIn, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    data = body.model_dump(exclude_unset=True)
    for key in ("full_name", "username", "user_type", "ui_mode"):
        if key in data and data[key] is None:
            raise _bad(key, "required", "Kolom ini tidak boleh dikosongkan")
    if "username" in data:
        data["username"] = data["username"].lower()
        if not USERNAME_RE.match(data["username"]):
            raise _bad(
                "username",
                "username_invalid",
                "Nama pengguna 3-20 karakter: huruf kecil, angka, titik, atau garis bawah",
            )
        if data["username"] != user.username and db.scalar(select(User.id).where(User.username == data["username"])):
            raise ApiError(409, "Nama pengguna sudah dipakai", "username_taken")
    if "company_name" in data and data["company_name"] is not None:
        data["company_name"] = data["company_name"].strip() or None
    new_type = data.get("user_type", user.user_type)
    if new_type == "mitra_industri" and user.user_type != "mitra_industri":
        if not (data.get("company_name") or user.company_name) or not (
            user.email_verified_at and user.phone_verified_at
        ):
            raise ApiError(
                422,
                "Akun Mitra Industri butuh nama perusahaan serta email dan nomor WhatsApp terverifikasi",
                "mitra_needs_contact",
            )
    if new_type == "mitra_industri" and not (data["company_name"] if "company_name" in data else user.company_name):
        raise _bad("company_name", "company_name_required", "Nama perusahaan wajib diisi")
    old_type = user.user_type
    for key, value in data.items():
        setattr(user, key, value)
    if new_type != old_type:
        audit(
            db,
            "user_type_change",
            actor_id=user.id,
            entity="user",
            entity_id=user.id,
            details={"from": old_type, "to": new_type},
            request=request,
        )
    try:
        db.commit()
    except IntegrityError:  # a concurrent rename won the unique index after our pre-check
        db.rollback()
        raise ApiError(409, "Nama pengguna sudah dipakai", "username_taken") from None
    return _profile(user)


# ---- Avatar ----


def _avatar_file(user: User, size: int) -> Path | None:  # noqa: F821
    if not user.avatar_path:
        return None
    name = user.avatar_path if size == 400 else user.avatar_path.replace("_400.", f"_{size}.")
    return upload_dir("avatars") / name


def _delete_avatar_files(user: User) -> None:
    for size in AVATAR_SIZES:
        path = _avatar_file(user, size)
        if path:
            path.unlink(missing_ok=True)


@router.post("/avatar")
def upload_avatar(file: UploadFile = File(...), user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    raw = file.file.read(AVATAR_MAX_BYTES + 1)
    if len(raw) > AVATAR_MAX_BYTES:
        raise ApiError(413, "Ukuran foto maksimal 2 MB", "too_large")
    bad_type = ApiError(422, "Foto harus berformat JPG, PNG, atau WebP", "avatar_type")
    try:
        with PilImage.open(io.BytesIO(raw)) as probe:
            probe.verify()
        im = PilImage.open(io.BytesIO(raw))  # verify() leaves the image unusable: reopen
        if im.format not in ("JPEG", "PNG", "WEBP") or im.width * im.height > AVATAR_MAX_PIXELS:
            raise bad_type
        im = ImageOps.exif_transpose(im).convert("RGBA")
        flat = PilImage.new("RGBA", im.size, "white")  # transparency becomes white, not black
        im = PilImage.alpha_composite(flat, im).convert("RGB")
    except (UnidentifiedImageError, PilImage.DecompressionBombError, OSError, SyntaxError, ValueError) as exc:
        raise bad_type from exc
    stem = uuid.uuid4().hex
    folder = upload_dir("avatars")
    try:
        for size in AVATAR_SIZES:
            # fit() centre-crops to the square; saving without exif= drops all metadata
            ImageOps.fit(im, (size, size), PilImage.Resampling.LANCZOS).save(
                folder / f"{stem}_{size}.webp", "WEBP", quality=85
            )
    except Exception:
        for size in AVATAR_SIZES:
            (folder / f"{stem}_{size}.webp").unlink(missing_ok=True)
        raise
    _delete_avatar_files(user)
    user.avatar_path = f"{stem}_400.webp"
    db.commit()
    return _profile(user)


@router.delete("/avatar", status_code=status.HTTP_204_NO_CONTENT)
def delete_avatar(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _delete_avatar_files(user)
    user.avatar_path = None
    db.commit()


@router.get("/avatar/{size}")
def get_avatar(size: int, user: User = Depends(get_current_user)):
    path = _avatar_file(user, size) if size in AVATAR_SIZES else None
    if path is None or not path.is_file():
        raise ApiError(404, "Foto profil tidak ada", "not_found")
    return FileResponse(path, media_type="image/webp", headers={"Cache-Control": "private, max-age=300"})


# ---- Contact ----


def _contact_value(body: ContactIn) -> tuple[str, str]:
    """Returns ("phone" | "email", normalised value)."""
    if bool(body.phone) == bool(body.email):
        raise _bad("phone", "contact_required", "Isi salah satu: nomor WhatsApp atau email")
    if body.phone:
        try:
            return "phone", normalize_phone(body.phone)
        except ValueError:
            raise _bad("phone", "phone_invalid", "Nomor telepon tidak valid") from None
    try:
        return "email", validate_email(body.email, check_deliverability=False).normalized.lower()
    except EmailNotValidError:
        raise _bad("email", "email_invalid", "Alamat email tidak valid") from None


@router.post("/contact")
@limiter.limit("10/minute")
def change_contact(
    request: Request, body: ContactIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    kind, value = _contact_value(body)
    column = User.phone if kind == "phone" else User.email
    taken = db.scalar(select(User.id).where(column == value, User.id != user.id))
    if taken:
        raise ApiError(
            409, "Nomor telepon sudah terdaftar" if kind == "phone" else "Email sudah terdaftar", f"{kind}_taken"
        )
    issue_code(
        db, user, "change_contact", "whatsapp" if kind == "phone" else "email", value, ip=client_ip(request), bind=value
    )
    db.commit()
    return {
        "sent": "whatsapp" if kind == "phone" else "email",
        "masked": mask_phone(value) if kind == "phone" else mask_email(value),
    }


@router.post("/contact/verify")
@limiter.limit("10/minute")
def verify_contact(
    request: Request, body: ContactVerifyIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    kind, value = _contact_value(body)
    verify_code(db, user, "change_contact", body.code, bind=value)  # first: a wrong code commits
    column = User.phone if kind == "phone" else User.email
    if db.scalar(select(User.id).where(column == value, User.id != user.id)):
        raise ApiError(409, "Kontak sudah dipakai akun lain", f"{kind}_taken")
    now = datetime.now(UTC)
    setattr(user, kind, value)
    setattr(user, f"{kind}_verified_at", now)
    audit(
        db,
        "contact_change",
        actor_id=user.id,
        entity="user",
        entity_id=user.id,
        details={"kind": kind},
        request=request,
    )
    try:
        db.commit()
    except IntegrityError:  # another account took the value after our pre-check
        db.rollback()
        raise ApiError(409, "Kontak sudah dipakai akun lain", f"{kind}_taken") from None
    return _profile(user)


# ---- Password and preferences ----


@router.post("/password")
@limiter.limit("10/minute")
def change_password(
    body: PasswordIn,
    request: Request,
    response: Response,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not verify_password(body.current_password, user.password_hash):
        raise ApiError(400, "Kata sandi saat ini salah", "wrong_password")
    problems = password_problems(body.new_password)
    if problems:
        raise ApiError(
            422,
            "Ada kolom yang perlu diperbaiki",
            "validation_error",
            errors=[{"field": "new_password", "detail": PASSWORD_MESSAGES[c], "code": c} for c in problems],
        )
    user.password_hash = hash_password(body.new_password)
    revoke_user_access(db, user)
    audit(db, "password_change", actor_id=user.id, entity="user", entity_id=user.id, request=request)
    db.commit()
    token = create_session_token(user)
    set_session_cookie(response, token)
    return TokenResponse(access_token=token, user=UserOut.model_validate(user))


@router.put("/preferences")
def set_preferences(body: PreferencesIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    user.preferences = body.model_dump()
    db.commit()
    return _profile(user)


# ---- Export and delete request ----


def _row(obj, *columns: str) -> dict:
    return {c: getattr(obj, c) for c in columns}


@router.get("/export")
def export_data(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    def rows(model, *where):
        return db.scalars(select(model).where(*where).order_by(model.id)).all()

    data = {
        "exported_at": datetime.now(UTC),
        "profile": _profile(user),
        "consents": [
            _row(c, "kind", "document_version", "accepted_at") for c in rows(Consent, Consent.user_id == user.id)
        ],
        "cookie_consents": [
            _row(c, "functional", "analytics", "marketing", "choice", "policy_version", "created_at")
            for c in rows(CookieConsent, CookieConsent.user_id == user.id)
        ],
        "fields": [
            _row(
                f,
                "id",
                "name",
                "crop_type",
                "variety",
                "growth_phase",
                "status",
                "province",
                "regency",
                "district",
                "village",
                "manual_area_ha",
                "area_ha_polygon",
                "planting_date",
                "expected_harvest_date",
                "created_at",
            )
            for f in rows(Field, Field.owner_id == user.id, Field.deleted_at.is_(None))
        ],
        "images": [
            _row(
                i,
                "id",
                "field_id",
                "original_filename",
                "mime_type",
                "size_bytes",
                "width_px",
                "height_px",
                "captured_at",
                "camera_model",
                "created_at",
            )
            for i in rows(Image, Image.uploader_id == user.id, Image.deleted_at.is_(None))
        ],
        "analyses": [
            _row(
                a,
                "id",
                "field_id",
                "image_id",
                "status",
                "ndvi_mean",
                "damaged_pct",
                "damaged_ha",
                "total_area_ha",
                "queued_at",
                "finished_at",
            )
            for a in rows(NdviAnalysis, NdviAnalysis.requested_by == user.id)
        ],
    }
    return Response(
        json.dumps(jsonable_encoder(data), ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="sawahku-data-saya.json"'},
    )


@router.post("/delete-request", status_code=status.HTTP_202_ACCEPTED)
def delete_request(request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    audit(db, "delete_request", actor_id=user.id, entity="user", entity_id=user.id, request=request)
    db.commit()
    return {"detail": "Permintaan hapus akun dicatat. Admin akan menindaklanjutinya."}
