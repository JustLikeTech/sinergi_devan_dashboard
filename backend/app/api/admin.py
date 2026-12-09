"""app/api/admin.py — Endpoint admin: pengguna, lahan (baca saja), audit, pengaturan, skema kelas."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel
from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session, selectinload

from app.api.analyses import _list_item
from app.api.reference import class_row
from app.db import get_db
from app.errors import ApiError
from app.models import AppSetting, AuditLog, Field, HealthClassScheme, NdviAnalysis, User
from app.services.audit import audit, client_ip
from app.services.codes import issue_code_row
from app.services.sessions import require_admin, revoke_user_access

router = APIRouter(prefix="/api/admin", tags=["Admin"])
ADMIN_CODE_TTL = timedelta(hours=24)


@router.post("/users/{user_id}/password-reset")
def admin_password_reset(
    user_id: int, request: Request, db: Session = Depends(get_db), admin: User = Depends(require_admin)
):
    """Kode atur ulang 6 digit berlaku 24 jam; ditampilkan sekali di sini, admin menyampaikannya sendiri."""
    target = db.get(User, user_id)
    if target is None or target.deleted_at is not None:
        raise ApiError(404, "Pengguna tidak ditemukan", "not_found")
    if target.role == "admin":
        raise ApiError(403, "Kata sandi admin tidak dapat diatur ulang lewat sini", "forbidden")
    code, row = issue_code_row(
        db,
        target,
        "password_reset",
        "admin",
        None,
        ip=client_ip(request),
        created_by=admin.id,
        ttl_seconds=int(ADMIN_CODE_TTL.total_seconds()),
    )
    audit(db, "admin_password_reset", actor_id=admin.id, entity="user", entity_id=target.id, request=request)
    db.commit()
    return {"code": code, "expires_at": row.expires_at}


def _page(db: Session, stmt, page: int, limit: int, row) -> dict:
    total = db.scalar(select(func.count()).select_from(stmt.order_by(None).subquery()))
    rows = db.scalars(stmt.limit(limit).offset((page - 1) * limit)).all()
    return {"items": [row(r) for r in rows], "total": total, "page": page, "limit": limit}


def _user_row(u: User) -> dict:
    return {
        "id": u.id,
        "username": u.username,
        "full_name": u.full_name,
        "email": u.email,
        "phone": u.phone,
        "user_type": u.user_type,
        "role": u.role,
        "status": u.status,
        "created_at": u.created_at,
        "last_login_at": u.last_login_at,
    }


@router.get("/users")
def list_users(
    status: str | None = None,
    user_type: str | None = None,
    q: str | None = None,
    role: Literal["user", "admin"] | None = None,
    page: int = Query(1, ge=1, le=10000),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    stmt = select(User).where(User.deleted_at.is_(None)).order_by(User.id)
    if status:
        stmt = stmt.where(User.status == status)
    if user_type:
        stmt = stmt.where(User.user_type == user_type)
    if role:
        stmt = stmt.where(User.role == role)
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(or_(*(c.ilike(like, escape="\\") for c in (User.username, User.full_name, User.email))))
    return _page(db, stmt, page, limit, _user_row)


class UserPatch(BaseModel):
    status: Literal["active", "suspended"] | None = None
    role: Literal["user", "admin"] | None = None


def _target(db: Session, user_id: int) -> User:
    target = db.get(User, user_id)
    if target is None or target.deleted_at is not None:
        raise ApiError(404, "Pengguna tidak ditemukan", "not_found")
    return target


@router.patch("/users/{user_id}")
def update_user(
    user_id: int, body: UserPatch, request: Request, db: Session = Depends(get_db), admin: User = Depends(require_admin)
):
    if user_id == admin.id:
        raise ApiError(400, "Anda tidak dapat mengubah akun sendiri", "self_change")
    target = _target(db, user_id)
    for field, action in (("status", "status_change"), ("role", "role_change")):
        new = getattr(body, field)
        old = getattr(target, field)
        if new is None or new == old:
            continue
        if field == "status" and not (new == "suspended" or old == "suspended"):
            raise ApiError(400, "Status pengguna ini tidak dapat diubah ke aktif", "status_invalid")
        if (
            field == "status"
            and new == "active"
            and target.user_type == "mitra_industri"
            and target.phone_verified_at is None
        ):
            new = "pending"  # never verified the phone: back to the verification step, not active
        setattr(target, field, new)
        audit(
            db,
            action,
            actor_id=admin.id,
            entity="user",
            entity_id=target.id,
            details={"from": old, "to": new},
            request=request,
        )
        if field == "role":
            revoke_user_access(db, target)  # a demoted admin must lose admin powers at once
    db.commit()
    return _user_row(target)


@router.get("/users/{user_id}")
def get_user(user_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    return _user_row(_target(db, user_id))  # account row only, like the list: not audited


@router.get("/users/{user_id}/analyses")
def user_analyses(
    user_id: int,
    request: Request,
    page: int = Query(1, ge=1, le=10000),
    limit: int = Query(10, ge=1, le=100),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    """Baca saja; setiap halaman dicatat sebagai admin_view."""
    target = _target(db, user_id)
    stmt = (
        select(NdviAnalysis)
        .where(NdviAnalysis.requested_by == target.id)
        .order_by(NdviAnalysis.queued_at.desc(), NdviAnalysis.id.desc())
    )
    out = _page(db, stmt, page, limit, _list_item)
    audit(
        db,
        "admin_view",
        actor_id=admin.id,
        entity="user",
        entity_id=target.id,
        details={"view": "analyses", "page": page},
        request=request,
    )
    db.commit()
    return out


@router.get("/health-class-schemes")
def list_schemes(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    rows = db.scalars(
        select(HealthClassScheme).options(selectinload(HealthClassScheme.classes)).order_by(HealthClassScheme.id)
    ).all()
    return [
        {
            "id": s.id,
            "code": s.code,
            "name": s.name,
            "is_active": s.is_active,
            "classes": [class_row(c) for c in sorted(s.classes, key=lambda c: c.sort_order)],
        }
        for s in rows
    ]


def _counts(db: Session, col, keys, *where) -> dict:
    out = dict.fromkeys(keys, 0)
    out.update(dict(db.execute(select(col, func.count()).where(*where).group_by(col)).all()))
    return out


@router.get("/reports/summary")
def reports_summary(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    """Hanya hitungan agregat; tidak ada data individu, jadi tidak dicatat."""
    live = User.deleted_at.is_(None)
    week = datetime.now(UTC) - timedelta(days=7)
    return {
        "users": {
            "total": db.scalar(select(func.count()).select_from(User).where(live)),
            "admins": db.scalar(select(func.count()).select_from(User).where(live, User.role == "admin")),
            "by_status": _counts(db, User.status, ("pending", "active", "suspended"), live),
            "by_type": _counts(db, User.user_type, ("petani", "kelompok_tani", "mitra_industri"), live),
        },
        "fields": db.scalar(select(func.count()).select_from(Field).where(Field.deleted_at.is_(None))),
        "analyses": {
            "by_status": _counts(
                db, NdviAnalysis.status, ("queued", "running", "completed", "completed_pct_only", "failed")
            ),
            "last_7_days": db.scalar(
                select(func.count()).select_from(NdviAnalysis).where(NdviAnalysis.queued_at >= week)
            ),
        },
        "delete_requests": db.scalar(
            select(func.count(func.distinct(AuditLog.entity_id)))
            .join(User, User.id == AuditLog.entity_id)
            .where(AuditLog.action == "delete_request", live)
        ),
    }


@router.get("/users/{user_id}/fields")
def user_fields(user_id: int, request: Request, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    """Baca saja, tanpa geometri; setiap tampilan dicatat."""
    target = _target(db, user_id)
    rows = db.scalars(
        select(Field).where(Field.owner_id == target.id, Field.deleted_at.is_(None)).order_by(Field.id)
    ).all()
    audit(db, "admin_view", actor_id=admin.id, entity="user", entity_id=target.id, request=request)
    db.commit()
    return {
        "items": [
            {
                "id": f.id,
                "name": f.name,
                "crop_type": f.crop_type,
                "growth_phase": f.growth_phase,
                "village": f.village,
                "district": f.district,
                "regency": f.regency,
                "province": f.province,
                "area_ha": f.area_ha_polygon or f.manual_area_ha,
                "created_at": f.created_at,
            }
            for f in rows
        ]
    }


@router.get("/audit-logs")
def audit_logs(
    action: str | None = None,
    actor_id: int | None = None,
    page: int = Query(1, ge=1, le=10000),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin),
):
    stmt = select(AuditLog).order_by(AuditLog.id.desc())
    if action:
        stmt = stmt.where(AuditLog.action == action)
    if actor_id is not None:
        stmt = stmt.where(AuditLog.actor_id == actor_id)
    out = _page(
        db,
        stmt,
        page,
        limit,
        lambda a: {
            "id": a.id,
            "actor_id": a.actor_id,
            "actor_username": None,
            "action": a.action,
            "entity": a.entity,
            "entity_id": a.entity_id,
            "details": a.details,
            "ip": a.ip,
            "request_id": a.request_id,
            "created_at": a.created_at,
        },
    )
    ids = {i["actor_id"] for i in out["items"] if i["actor_id"] is not None}
    names = dict(db.execute(select(User.id, User.username).where(User.id.in_(ids))).all()) if ids else {}
    for i in out["items"]:
        i["actor_username"] = names.get(i["actor_id"])
    return out


def _is_int(v: Any, lo: int = 1, hi: int | None = None) -> bool:
    return type(v) is int and v >= lo and (hi is None or v <= hi)


def _tile_layers_ok(v: Any) -> bool:
    # a single layer {"url": ...} or named layers {"osm": {"url": ...}} as seeded
    layers = [v] if isinstance(v, dict) and "url" in v else (list(v.values()) if isinstance(v, dict) else [])
    return bool(layers) and all(
        isinstance(x, dict) and isinstance(x.get("url"), str) and x["url"].startswith("https://") for x in layers
    )


def _bounded(spec: dict[str, tuple[int, int]]):
    """Exactly these keys, each an int within its (lo, hi)."""
    return lambda v: (
        isinstance(v, dict) and set(v) == set(spec) and all(_is_int(v[k], lo, hi) for k, (lo, hi) in spec.items())
    )


LEGAL_KEYS = {"privacy_notice", "terms_of_use", "cookie_policy"}


SETTING_RULES = {
    "dashboard_alert_rules": lambda v: (
        isinstance(v, dict)
        and set(v) == {"damaged_pct_above", "damaged_pct_increase"}
        and all(type(x) in (int, float) and 0 <= x <= 100 for x in v.values())
    ),  # NaN/inf fail the range test
    "lockout": _bounded({"max_failures": (1, 20), "window_minutes": (1, 1440), "lock_minutes": (1, 1440)}),
    "otp": _bounded({"ttl_seconds": (60, 900), "resend_seconds": (30, 600), "max_sends_per_hour": (1, 20)}),
    "trusted_device_days": lambda v: _is_int(v, 1, 90),
    "max_upload_mb": lambda v: _is_int(v, 1, 30),
    "max_batch_files": lambda v: _is_int(v, 1, 50),
    "max_avatar_mb": lambda v: _is_int(v, 1, 2),
    "default_tile_overlap_px": lambda v: _is_int(v, 0, 128),
    "maintenance_message": lambda v: v is None or isinstance(v, str),
    "map_tile_url": _tile_layers_ok,
    "legal_versions": lambda v: (
        isinstance(v, dict)
        and set(v) == LEGAL_KEYS
        and all(isinstance(x, str) and 0 < len(x) <= 32 for x in v.values())
    ),
}


def _setting(db: Session, key: str) -> AppSetting:
    row = db.get(AppSetting, key)
    if row is None:
        raise ApiError(404, "Pengaturan tidak ditemukan", "not_found")
    return row


@router.get("/settings/{key}")
def get_setting(key: str, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    row = _setting(db, key)
    return {"key": row.key, "value": row.value, "updated_at": row.updated_at}


class SettingIn(BaseModel):
    value: Any = None


@router.put("/settings/{key}")
def put_setting(
    key: str, body: SettingIn, request: Request, db: Session = Depends(get_db), admin: User = Depends(require_admin)
):
    row = _setting(db, key)
    rule = SETTING_RULES.get(key)
    if rule is None or not rule(body.value):
        raise ApiError(422, "Nilai pengaturan tidak valid", "setting_invalid")
    audit(
        db,
        "setting_change",
        actor_id=admin.id,
        entity="app_setting",
        details={"key": key, "from": row.value, "to": body.value},
        request=request,
    )
    row.value = body.value
    row.updated_by = admin.id
    db.commit()
    return {"key": row.key, "value": row.value, "updated_at": row.updated_at}


@router.put("/health-class-schemes/{scheme_id}/activate")
def activate_scheme(
    scheme_id: int, request: Request, db: Session = Depends(get_db), admin: User = Depends(require_admin)
):
    scheme = db.get(HealthClassScheme, scheme_id)
    if scheme is None:
        raise ApiError(404, "Skema tidak ditemukan", "not_found")
    # partial unique index allows one active row: deactivate first, then activate
    db.execute(update(HealthClassScheme).where(HealthClassScheme.is_active).values(is_active=False))
    scheme.is_active = True
    audit(db, "scheme_change", actor_id=admin.id, entity="health_class_scheme", entity_id=scheme.id, request=request)
    db.commit()
    return {"id": scheme.id, "code": scheme.code, "is_active": True}
