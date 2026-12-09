"""Kode 6 digit dan token tautan: disimpan hanya sebagai HMAC-SHA-256, sekali pakai."""

import hashlib
import hmac
import logging
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.errors import ApiError, SendError
from app.models import AuthCode, User
from app.services.appsettings import get_setting
from app.services.messaging import email_sender, whatsapp_sender
from app.services.passwords import mask_email, mask_phone

logger = logging.getLogger(__name__)
MAX_SENDS_PER_HOUR = 5
MAX_SENDS_PER_IP_HOUR = 20
LINK_TTL_SECONDS = 30 * 60
LINK_PATH = {"verify_email": "/api/auth/verify-email", "password_reset": "/auth/reset-password"}


def _send(sender, destination: str, text: str) -> None:
    try:
        sender.send(destination, text)
    except Exception as exc:
        # type only: the message (e.g. an SMTP reply) can hold the recipient, and the text holds the code
        logger.error("pengiriman pesan gagal: %s", type(exc).__name__)
        raise SendError from exc


def _now() -> datetime:
    return datetime.now(UTC)


def _hmac(value: str) -> str:
    return hmac.new(get_settings().otp_hmac_key.encode(), value.encode(), hashlib.sha256).hexdigest()


def _check_limits(db: Session, user: User, purpose: str, ip: str | None) -> None:
    now = _now()
    s = get_settings()
    otp = get_setting(db, "otp", {})
    last = db.scalar(
        select(func.max(AuthCode.created_at)).where(
            AuthCode.user_id == user.id, AuthCode.purpose == purpose, AuthCode.created_by.is_(None)
        )
    )
    if last and now - last < timedelta(seconds=otp.get("resend_seconds", s.otp_resend_seconds)):
        raise ApiError(429, "Tunggu sebentar sebelum meminta kode lagi", "code_cooldown")
    hour = AuthCode.created_at > now - timedelta(hours=1)
    per_user = db.scalar(
        select(func.count()).where(AuthCode.user_id == user.id, AuthCode.created_by.is_(None), hour)
    )  # admin-issued do not count
    per_ip = ip and db.scalar(select(func.count()).where(AuthCode.ip == ip, hour))
    if per_user >= otp.get("max_sends_per_hour", MAX_SENDS_PER_HOUR) or (per_ip or 0) >= MAX_SENDS_PER_IP_HOUR:
        raise ApiError(429, "Terlalu banyak permintaan kode, coba lagi nanti", "code_limit")


def issue_code(*args, **kwargs) -> str:
    return issue_code_row(*args, **kwargs)[0]


def issue_code_row(
    db: Session,
    user: User,
    purpose: str,
    channel: Literal["whatsapp", "email", "admin"],
    destination: str | None,
    *,
    ip: str | None,
    created_by: int | None = None,
    ttl_seconds: int | None = None,
    bind: str = "",
) -> tuple[str, AuthCode]:
    if ttl_seconds is None:
        ttl_seconds = get_setting(db, "otp", {}).get("ttl_seconds", get_settings().otp_ttl_seconds)
    if created_by is None:
        _check_limits(db, user, purpose, ip)
    code = f"{secrets.randbelow(10**6):06d}"
    masked = (
        "-" if channel == "admin" else (mask_phone(destination) if channel == "whatsapp" else mask_email(destination))
    )
    now = _now()
    row = AuthCode(
        user_id=user.id,
        purpose=purpose,
        channel=channel,
        destination_masked=masked,
        code_hash=_hmac(f"{purpose}:{user.id}:{bind}:{code}"),
        created_by=created_by,
        expires_at=now + timedelta(seconds=ttl_seconds),
        created_at=now,
        ip=ip,
    )
    db.add(row)
    db.flush()
    minutes = max(ttl_seconds // 60, 1)
    text = f"Kode Sawahku Anda: {code}. Berlaku {minutes} menit. Jangan berikan kode ini kepada siapa pun."
    if channel == "whatsapp":
        _send(whatsapp_sender(), destination, text)
    elif channel == "email":
        _send(email_sender(), destination, text)
    return code, row


def verify_code(db: Session, user: User, purpose: str, code: str, *, bind: str = "") -> AuthCode:
    """Call before any other write in the request: a wrong code commits the session (attempts must
    survive the failing request; get_db does not commit). The row is locked, so concurrent guesses
    and double use are serialised."""
    row = db.scalar(
        select(AuthCode)
        .where(
            AuthCode.user_id == user.id,
            AuthCode.purpose == purpose,
            AuthCode.channel != "email_link",
            AuthCode.consumed_at.is_(None),
        )
        .order_by(AuthCode.created_at.desc(), AuthCode.id.desc())
        .limit(1)
        .with_for_update()
    )
    if row is None:
        raise ApiError(400, "Kode tidak valid", "code_invalid")
    if row.expires_at <= _now():
        raise ApiError(400, "Kode sudah kedaluwarsa", "code_expired")
    if row.attempts >= row.max_attempts:
        raise ApiError(400, "Terlalu banyak percobaan, minta kode baru", "code_attempts")
    if not hmac.compare_digest(row.code_hash, _hmac(f"{purpose}:{user.id}:{bind}:{code}")):
        row.attempts += 1
        db.commit()  # keep the count although the caller's request fails
        raise ApiError(400, "Kode tidak valid", "code_invalid")
    row.consumed_at = _now()
    db.flush()
    return row


def issue_link_token(db: Session, user: User, purpose: str, destination: str, *, ip: str | None) -> str:
    _check_limits(db, user, purpose, ip)
    token = secrets.token_urlsafe(32)
    now = _now()
    db.add(
        AuthCode(
            user_id=user.id,
            purpose=purpose,
            channel="email_link",
            destination_masked=mask_email(destination),
            code_hash=_hmac(f"{purpose}:{token}"),
            expires_at=now + timedelta(seconds=LINK_TTL_SECONDS),
            created_at=now,
            ip=ip,
        )
    )
    db.flush()
    url = f"{get_settings().public_base_url}{LINK_PATH.get(purpose, '/')}?token={token}"
    _send(email_sender(), destination, f"Buka tautan ini dalam 30 menit: {url}")
    return token


def consume_link_token(db: Session, token: str, purpose: str) -> AuthCode:
    """Locks the row, so a token is single use even under concurrent requests. Unlike verify_code
    it never commits; call it before other writes anyway, to keep both callers alike."""
    row = db.scalar(
        select(AuthCode)
        .where(
            AuthCode.channel == "email_link",
            AuthCode.purpose == purpose,
            AuthCode.code_hash == _hmac(f"{purpose}:{token}"),
            AuthCode.consumed_at.is_(None),
            AuthCode.expires_at > _now(),
        )
        .with_for_update()
    )
    if row is None:
        raise ApiError(400, "Tautan tidak valid atau sudah kedaluwarsa", "link_invalid")
    row.consumed_at = _now()
    db.flush()
    return row
