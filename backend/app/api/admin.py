"""app/api/admin.py — Endpoint admin (M2.9 menambah sisanya)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import ApiError
from app.models import User
from app.services.audit import audit, client_ip
from app.services.codes import issue_code
from app.services.sessions import require_admin

router = APIRouter(prefix="/api/admin", tags=["Admin"])
ADMIN_CODE_TTL = timedelta(hours=24)


@router.post("/users/{user_id}/password-reset")
def admin_password_reset(user_id: int, request: Request, db: Session = Depends(get_db),
                         admin: User = Depends(require_admin)):
    """Kode atur ulang 6 digit berlaku 24 jam; ditampilkan sekali di sini, admin menyampaikannya sendiri."""
    target = db.get(User, user_id)
    if target is None or target.deleted_at is not None:
        raise ApiError(404, "Pengguna tidak ditemukan", "not_found")
    if target.role == "admin":
        raise ApiError(403, "Kata sandi admin tidak dapat diatur ulang lewat sini", "forbidden")
    code = issue_code(db, target, "password_reset", "admin", None, ip=client_ip(request),
                      created_by=admin.id, ttl_seconds=int(ADMIN_CODE_TTL.total_seconds()))
    audit(db, "admin_password_reset", actor_id=admin.id, entity="user", entity_id=target.id, request=request)
    db.commit()
    return {"code": code, "expires_at": datetime.now(timezone.utc) + ADMIN_CODE_TTL}
