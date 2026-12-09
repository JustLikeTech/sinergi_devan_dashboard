"""Retention purges and account anonymisation (BSD 6). Needs the owner role: audit_logs is INSERT-only for the app."""

import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.api.me import AVATAR_SIZES
from app.models import AuditLog, AuthCode, CookieConsent, Field, Image, NdviAnalysis, OrthoMosaic, TrustedDevice, User
from app.security import hash_password
from app.services.audit import audit
from app.services.storage import remove_quietly

ANALYSIS_FILES = ("ndvi_raster_path", "overlay_png_path", "ndvi_geotiff_path")


def _purge(db: Session, model, when, cutoff: datetime) -> int:
    return db.execute(delete(model).where(when < cutoff)).rowcount


def _anonymise(db: Session, user: User, now: datetime) -> list[str]:
    """Replace the profile, soft-delete the photos; returns the storage paths to remove once the change is committed."""
    files = []
    if user.avatar_path:
        files += [f"avatars/{user.avatar_path.replace('_400.', f'_{s}.')}" for s in AVATAR_SIZES]
    images = db.scalars(select(Image).where(Image.uploader_id == user.id, Image.deleted_at.is_(None))).all()
    for img in images:
        files.append(img.storage_path)
        img.deleted_at = now
        img.gps_point = img.footprint = img.location_label = None  # a soft-deleted row must not keep personal data
        img.exif, img.xmp, img.original_filename = {}, {}, "dihapus"
    orthos = db.scalars(select(OrthoMosaic).where(OrthoMosaic.owner_id == user.id, OrthoMosaic.deleted_at.is_(None)))
    for o in orthos:
        files += [p for p in (o.storage_path, o.preview_path) if p]
        o.deleted_at, o.original_filename = now, "dihapus"
    for f in db.scalars(select(Field).where(Field.owner_id == user.id, Field.farmer_name.is_not(None))):
        f.farmer_name = None
    for a in db.scalars(select(NdviAnalysis).where(NdviAnalysis.requested_by == user.id)):
        for col in ANALYSIS_FILES:
            if path := getattr(a, col):
                files.append(path)
                setattr(a, col, None)
    db.execute(delete(TrustedDevice).where(TrustedDevice.user_id == user.id))
    user.username, user.full_name = f"dihapus.{user.id}", "Pengguna dihapus"
    user.nickname = user.domicile = user.bio = user.avatar_path = None
    # placeholders, not NULL: the Mitra contact CHECK needs email, phone and company_name
    if user.email:
        user.email = f"dihapus.{user.id}@sawahku.invalid"
    if user.phone:
        user.phone = f"+620{user.id:011d}"
    if user.company_name:
        user.company_name = "Dihapus"
    user.password_hash = hash_password(secrets.token_urlsafe(32))
    user.status, user.deleted_at = "suspended", now
    return files


def run_housekeeping(db: Session, now: datetime, dry_run: bool = False) -> dict[str, int]:
    txn = db.begin_nested()  # a dry run rolls back only its own work
    due = db.scalars(
        select(User)
        .where(
            User.deleted_at.is_(None),
            User.id.in_(
                select(AuditLog.entity_id)
                .where(AuditLog.action == "delete_request", AuditLog.entity == "user")
                .group_by(AuditLog.entity_id)
                .having(func.max(AuditLog.created_at) < now - timedelta(days=30))
            ),
        )
        .with_for_update()
    ).all()
    files = []
    for user in due:  # before the audit purge: an old delete_request must not vanish before it is acted on
        files += _anonymise(db, user, now)
        audit(db, "account_anonymised", entity="user", entity_id=user.id)
    counts = {
        "auth_codes": _purge(db, AuthCode, AuthCode.created_at, now - timedelta(days=7)),
        "trusted_devices": _purge(
            db,
            TrustedDevice,
            func.coalesce(TrustedDevice.revoked_at, TrustedDevice.expires_at),
            now - timedelta(days=30),
        ),
        "cookie_consents": _purge(db, CookieConsent, CookieConsent.created_at, now - timedelta(days=730)),
        "audit_logs": _purge(db, AuditLog, AuditLog.created_at, now - timedelta(days=365)),
        "accounts_anonymised": len(due),
    }
    if dry_run:
        txn.rollback()
        return counts
    txn.commit()
    db.commit()
    for rel in files:  # after the commit, so a failed run never leaves rows pointing at deleted files
        remove_quietly(rel)
    return counts
