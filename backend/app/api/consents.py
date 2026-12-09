"""app/api/consents.py — Persetujuan cookie (ADR-010).

Cookie sawahku_consent, plus a DB row when there is an account or sawahku_anon.
"""

import json
import uuid
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.errors import ApiError
from app.models import AppSetting, CookieConsent, User
from app.services.audit import client_ip
from app.services.sessions import get_optional_user

router = APIRouter(prefix="/api/consents", tags=["Persetujuan"])

CONSENT_COOKIE = "sawahku_consent"
ANON_COOKIE = "sawahku_anon"
CHOICES = ("accept_all", "reject_non_essential", "custom")
MAX_COOKIE_LEN = 1024
FLAGS = ("functional", "analytics", "marketing")


class CookieConsentIn(BaseModel):
    functional: bool = False
    analytics: bool = False
    marketing: bool = False
    choice: Literal["accept_all", "reject_non_essential", "custom"]


def _cookie_consent(request: Request) -> dict | None:
    """The visitor's cookie, or None when absent, malformed or tampered."""
    raw = request.cookies.get(CONSENT_COOKIE) or ""
    if len(raw) > MAX_COOKIE_LEN:
        return None
    try:
        data = json.loads(raw)
    except (ValueError, RecursionError):  # deep nesting raises RecursionError
        return None
    if (
        not isinstance(data, dict)
        or data.get("choice") not in CHOICES
        or not all(type(data.get(f)) is bool for f in FLAGS)
        or not all(isinstance(data.get(k), str) for k in ("version", "date"))
    ):
        return None
    return {k: data[k] for k in (*FLAGS, "choice", "version", "date")}


def _anon_id(request: Request) -> uuid.UUID | None:
    try:
        return uuid.UUID(request.cookies.get(ANON_COOKIE) or "")
    except ValueError:
        return None


@router.get("/cookies")
def get_cookie_consent(request: Request, user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    if user is None:
        return _cookie_consent(request) or {"choice": None}
    row = db.scalar(
        select(CookieConsent)
        .where(CookieConsent.user_id == user.id)
        .order_by(CookieConsent.created_at.desc(), CookieConsent.id.desc())
    )
    if row is None:
        return {"choice": None}
    return {
        "functional": row.functional,
        "analytics": row.analytics,
        "marketing": row.marketing,
        "choice": row.choice,
        "version": row.policy_version,
        "date": row.created_at.isoformat(),
    }


@router.put("/cookies")
def put_cookie_consent(
    body: CookieConsentIn,
    request: Request,
    response: Response,
    user: User | None = Depends(get_optional_user),
    db: Session = Depends(get_db),
):
    flags = {f: getattr(body, f) if body.choice == "custom" else body.choice == "accept_all" for f in FLAGS}
    versions = db.scalar(select(AppSetting.value).where(AppSetting.key == "legal_versions"))
    version = versions.get("cookie_policy") if isinstance(versions, dict) else None
    if not version:
        raise ApiError(500, "Versi kebijakan cookie belum diatur", "server_error")
    anon_id = None if user else _anon_id(request)
    if user or anon_id:
        db.add(
            CookieConsent(
                user_id=user.id if user else None,
                anon_id=anon_id,
                choice=body.choice,
                policy_version=version,
                ip=client_ip(request),
                user_agent=request.headers.get("user-agent"),
                **flags,
            )
        )
        db.commit()
    result = {**flags, "choice": body.choice, "version": version, "date": datetime.now(UTC).isoformat()}
    response.set_cookie(
        CONSENT_COOKIE,
        json.dumps(result, separators=(",", ":")),
        max_age=365 * 86400,
        samesite="lax",
        path="/",
        secure=get_settings().env == "prod",
    )
    return result
