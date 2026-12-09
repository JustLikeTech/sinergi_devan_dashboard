"""Sesi: JWT di cookie (utama) atau header Bearer, dengan cap waktu ganti kata sandi."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import Depends, Request, Response
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import ApiError
from app.models import TrustedDevice, User
from app.security import create_access_token, decode_access_token
from app.services.appsettings import get_setting
from app.services.audit import client_ip

SESSION_COOKIE = "sawahku_session"
DEVICE_COOKIE = "sawahku_device"


def _pca(user: User) -> int:
    return int(user.password_changed_at.timestamp())


def create_session_token(user: User) -> str:
    return create_access_token({"sub": str(user.id), "typ": "session", "pca": _pca(user)})


def create_preauth_token(user: User, purpose: Literal["login", "verify_phone"]) -> str:
    return create_access_token(
        {"sub": str(user.id), "typ": "preauth", "pur": purpose, "pca": _pca(user)},
        expires_delta=timedelta(minutes=5),
    )


def _cookie_args() -> dict:
    return {"httponly": True, "samesite": "lax", "path": "/", "secure": get_settings().env == "prod"}


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(SESSION_COOKIE, token, max_age=get_settings().jwt_ttl_hours * 3600, **_cookie_args())


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, **_cookie_args())


def _unauthorized(code: str = "unauthorized", detail: str = "Silakan masuk terlebih dahulu") -> ApiError:
    return ApiError(401, detail, code, headers={"WWW-Authenticate": "Bearer"})


def _bearer(request: Request) -> str | None:
    scheme, _, token = request.headers.get("Authorization", "").partition(" ")
    return token.strip() if scheme.lower() == "bearer" and token.strip() else None


def _user_from_token(db: Session, token: str | None, typ: str) -> tuple[User, dict]:
    payload = decode_access_token(token) if token else None
    if not payload or payload.get("typ") != typ:
        raise _unauthorized()
    try:
        user = db.get(User, int(payload["sub"]))
    except (KeyError, ValueError, TypeError):
        user = None
    if user is None or user.deleted_at is not None:
        raise _unauthorized()
    if user.status == "suspended":
        raise _unauthorized("account_suspended", "Akun Anda ditangguhkan")
    if payload.get("pca", 0) < _pca(user):
        raise _unauthorized("session_expired", "Sesi berakhir, silakan masuk kembali")
    return user, payload


def get_current_user(request: Request, db: Session = Depends(get_db)) -> User:
    user, _ = _user_from_token(db, request.cookies.get(SESSION_COOKIE) or _bearer(request), "session")
    if user.status != "active":
        raise _unauthorized()
    request.state.user_id = user.id  # read by ratelimit.user_key
    return user


def get_optional_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    try:
        return get_current_user(request, db)
    except ApiError:
        return None


def get_preauth(request: Request, db: Session = Depends(get_db)) -> tuple[User, str]:
    user, payload = _user_from_token(db, _bearer(request), "preauth")
    return user, payload.get("pur", "")


def require_admin(user: User = Depends(get_current_user)) -> User:
    if user.role != "admin":
        raise ApiError(403, "Akses ditolak: hanya admin yang diizinkan", "forbidden")
    return user


def _device_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def issue_trusted_device(db: Session, user: User, request: Request, response: Response) -> None:
    token = secrets.token_urlsafe(32)
    days = get_setting(db, "trusted_device_days", get_settings().trusted_device_days)
    db.add(
        TrustedDevice(
            user_id=user.id,
            token_hash=_device_hash(token),
            user_agent=request.headers.get("user-agent"),
            ip=client_ip(request),
            expires_at=datetime.now(UTC) + timedelta(days=days),
        )
    )
    response.set_cookie(DEVICE_COOKIE, token, max_age=days * 86400, **_cookie_args())


def has_trusted_device(db: Session, user: User, request: Request) -> bool:
    token = request.cookies.get(DEVICE_COOKIE)
    if not token:
        return False
    now = datetime.now(UTC)
    device = db.query(TrustedDevice).filter_by(user_id=user.id, token_hash=_device_hash(token)).first()
    if device is None or device.revoked_at is not None or device.expires_at <= now:
        return False
    device.last_used_at = now
    return True


def revoke_user_access(db: Session, user: User) -> None:
    now = datetime.now(UTC)
    # tokens carry whole seconds: a second change in the same second must still move pca forward
    floor = user.password_changed_at.replace(microsecond=0) + timedelta(seconds=1)
    user.password_changed_at = max(now, floor)
    db.query(TrustedDevice).filter_by(user_id=user.id, revoked_at=None).update({"revoked_at": now})
    db.flush()
