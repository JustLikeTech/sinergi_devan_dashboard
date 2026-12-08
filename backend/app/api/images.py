"""
app/api/images.py: upload and manage drone JPEGs (PostgreSQL/PostGIS)

    POST   /api/images/upload        store the original bytes, read metadata, auto-link to a field by GPS
    GET    /api/images               list own images (page, limit, field_id)
    GET    /api/images/{id}          one image
    GET    /api/images/{id}/file     the original JPEG (owner, or admin with an audit row)
    PATCH  /api/images/{id}          link to an own field or unlink
    DELETE /api/images/{id}          soft delete
    GET    /api/images/file/{name}   legacy file serving (until M5)

Upload never runs inference and never creates a field; analyses start only from /api/analyses.
The same file from the same user (sha256) returns the existing image with 200.
"""

from __future__ import annotations

import logging
import os
import re

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from geoalchemy2.shape import from_shape, to_shape
from pydantic import BaseModel
from shapely.geometry import Point
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.fields import _num, get_owned_field
from app.config import get_settings, upload_dir
from app.db import get_db
from app.errors import ApiError
from app.models import Field, Image, UploadBatch, User
from app.processing.metadata import PhotoMeta, _status, camera_profile_for, footprint_polygon, read_photo_meta
from app.schemas.image import ImageOut
from app.services import storage
from app.services.appsettings import get_setting
from app.services.audit import audit
from app.services.ratelimit import limiter, user_key
from app.services.sessions import get_current_user

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/images", tags=["Images"])


def find_matching_field(lat: float, lng: float, db: Session, user_id: int) -> Field | None:
    """The uploader's live field containing the point: Petak before Lahan, then smallest area."""
    point = func.ST_SetSRID(func.ST_MakePoint(lng, lat), 4326)
    return db.scalars(
        select(Field)
        .where(Field.owner_id == user_id, Field.deleted_at.is_(None), func.ST_Contains(Field.boundary, point))
        .order_by(Field.parent_field_id.is_(None), func.ST_Area(Field.boundary), Field.id)
        .limit(1)
    ).first()


def _missing(img: Image) -> list[str]:
    gps = to_shape(img.gps_point) if img.gps_point is not None else None
    return _status(PhotoMeta(
        width_px=img.width_px, height_px=img.height_px, captured_at=img.captured_at, camera_model=img.camera_model,
        lat=gps.y if gps else None, lng=gps.x if gps else None, altitude_abs_m=None,
        altitude_rel_m=_num(img.altitude_rel_m), focal_length_mm=None, gimbal_pitch_deg=_num(img.gimbal_pitch_deg),
        gimbal_yaw_deg=None, gimbal_roll_deg=None))[1]


def image_to_out(img: Image, db: Session) -> ImageOut:
    stored_filename = os.path.basename(img.storage_path)
    field = db.get(Field, img.field_id) if img.field_id else None
    gps = to_shape(img.gps_point) if img.gps_point is not None else None
    # Rows from before M3 are bare filenames served by the legacy route.
    url = f"/api/images/file/{stored_filename}" if "/" not in img.storage_path else f"/api/images/{img.id}/file"
    return ImageOut(
        id=img.id, user_id=img.uploader_id, field_id=img.field_id,
        original_filename=img.original_filename, stored_filename=stored_filename, file_size=img.size_bytes,
        latitude=gps.y if gps else None, longitude=gps.x if gps else None, altitude=_num(img.altitude_abs_m),
        camera_model=img.camera_model,
        capture_date=img.captured_at.isoformat() if img.captured_at else None,
        image_width=img.width_px, image_height=img.height_px,
        gimbal_pitch=_num(img.gimbal_pitch_deg), gimbal_yaw=_num(img.gimbal_yaw_deg),
        flight_altitude=_num(img.altitude_rel_m),
        auto_linked="true" if img.auto_linked else "false",
        metadata_status=img.metadata_status, missing=_missing(img),
        field_name=field.name if field else None, image_url=url, created_at=img.created_at)


def _image_for(db: Session, image_id: int, user: User, request: Request, write: bool = False) -> Image:
    """Live image the user may see; an admin reading someone else's image leaves an audit row, never writes."""
    img = db.get(Image, image_id)
    if not img or img.deleted_at is not None:
        raise ApiError(404, "Foto tidak ditemukan", "not_found")
    if img.uploader_id != user.id:
        if write or user.role != "admin":
            raise ApiError(403, "Akses ditolak", "forbidden")
        audit(db, "admin_view", actor_id=user.id, entity="image", entity_id=img.id, request=request)
        db.commit()
    return img


def _existing(db: Session, user_id: int, sha256: str) -> Image | None:
    return db.scalars(select(Image).where(Image.uploader_id == user_id, Image.sha256 == sha256)).first()


async def store_jpeg(db: Session, user: User, file: UploadFile, field_id: int | None = None) -> tuple[Image, bool]:
    """Store one JPEG for `user`; returns (image, created). A duplicate (same sha256) returns the existing
    image, restored if it was soft-deleted, with created=False. The caller validated `field_id` ownership."""
    max_mb = get_setting(db, "max_upload_mb", get_settings().max_upload_mb)
    stored = await storage.save_upload(file, "images", ".jpg", int(max_mb) * 1024 * 1024, {"jpeg"})

    def reuse(existing: Image) -> tuple[Image, bool]:
        if existing.deleted_at is not None:  # re-uploading a deleted photo restores it, outside any old batch
            existing.deleted_at, existing.batch_id = None, None
        db.commit()
        return existing, False

    if existing := _existing(db, user.id, stored.sha256):
        storage.remove_quietly(stored.rel_path)
        return reuse(existing)

    try:
        meta = read_photo_meta(storage.resolve(stored.rel_path))
        profile = camera_profile_for(db, meta.camera_model)
        poly = footprint_polygon(meta, profile)
        has_gps = meta.lat is not None and meta.lng is not None
        field = None if field_id is not None else (find_matching_field(meta.lat, meta.lng, db, user.id)
                                                   if has_gps else None)
        img = Image(
            uploader_id=user.id, field_id=field_id or (field.id if field else None),
            auto_linked=field is not None, storage_path=stored.rel_path,
            original_filename=os.path.basename((file.filename or "unknown").replace("\\", "/")),
            mime_type="image/jpeg", size_bytes=stored.size_bytes, sha256=stored.sha256,
            width_px=meta.width_px, height_px=meta.height_px, captured_at=meta.captured_at,
            camera_profile_id=profile.id if profile else None, camera_model=meta.camera_model,
            gps_point=from_shape(Point(meta.lng, meta.lat), srid=4326) if has_gps else None,
            altitude_abs_m=meta.altitude_abs_m, altitude_rel_m=meta.altitude_rel_m,
            focal_length_mm=meta.focal_length_mm, gimbal_pitch_deg=meta.gimbal_pitch_deg,
            gimbal_yaw_deg=meta.gimbal_yaw_deg, gimbal_roll_deg=meta.gimbal_roll_deg,
            footprint=from_shape(poly, srid=4326) if poly else None,
            exif=meta.exif, xmp=meta.xmp, metadata_status=meta.metadata_status)
        db.add(img)
        db.commit()
    except IntegrityError:  # a parallel upload of the same file won the (uploader_id, sha256) race
        db.rollback()
        storage.remove_quietly(stored.rel_path)
        if existing := _existing(db, user.id, stored.sha256):
            return reuse(existing)
        raise
    except BaseException:
        db.rollback()
        storage.remove_quietly(stored.rel_path)
        raise
    log.info("Foto diunggah id=%s status=%s auto_linked=%s", img.id, img.metadata_status, img.auto_linked)
    db.refresh(img)
    return img, True


@router.post("/upload", response_model=ImageOut, status_code=status.HTTP_201_CREATED)
@limiter.shared_limit("30/hour", scope="uploads", key_func=user_key)
async def upload_image(
    request: Request,
    response: Response,
    file: UploadFile = File(...),
    field_id: int | None = Form(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Simpan foto drone JPEG apa adanya, baca metadata, tautkan ke petak (field_id atau GPS)."""
    if field_id is not None:
        get_owned_field(db, field_id, current_user, write=True)
    img, created = await store_jpeg(db, current_user, file, field_id)
    if not created:
        response.status_code = status.HTTP_200_OK
    return image_to_out(img, db)


@router.get("", response_model=list[ImageOut])
def list_images(
    page: int = Query(1, ge=1, le=100000),
    limit: int = Query(20, ge=1, le=100),
    field_id: int | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Foto milik sendiri, terbaru dulu."""
    q = (select(Image).where(Image.uploader_id == current_user.id, Image.deleted_at.is_(None))
         .order_by(Image.created_at.desc(), Image.id.desc()).offset((page - 1) * limit).limit(limit))
    if field_id is not None:
        q = q.where(Image.field_id == field_id)
    return [image_to_out(img, db) for img in db.scalars(q)]


# Names this code writes into upload_dir(): <uuid>.jpg, <uuid>_ndvi.png, <uuid>_ndvi_stats.json,
# <uuid>_cyclegan_ndvi(.png|_stats.json), <uuid>_synthetic_ndvi.png.
IMAGE_FILE_RE = re.compile(r"[0-9a-f]{32}(\.jpe?g|(_synthetic|_cyclegan)?_ndvi(\.png|_stats\.json))")


def stored_file(base, filename: str, pattern: re.Pattern) -> str:
    """Path of a file this app generated directly inside `base`, else 404.
    Allow-list plus resolve(): blocks '..', separators and Windows drive-relative names (D:foo)."""
    base = base.resolve()
    path = (base / filename).resolve()
    if not pattern.fullmatch(filename) or path.parent != base or not path.is_file():
        raise ApiError(404, "File tidak ditemukan", "not_found")
    return str(path)


@router.get("/file/{filename}")
def serve_image(filename: str):
    """
    Serve image file langsung dari folder upload.
    Header CORS eksplisit diperlukan agar canvas.toDataURL() tidak diblokir
    (canvas menjadi 'tainted' jika gambar dimuat cross-origin tanpa CORS).
    """
    file_path = stored_file(upload_dir(), filename, IMAGE_FILE_RE)
    return FileResponse(file_path, headers={
        "Access-Control-Allow-Origin": "*",
        "Cross-Origin-Resource-Policy": "cross-origin",
    })


@router.get("/{image_id}", response_model=ImageOut)
def get_image(image_id: int, request: Request, current_user: User = Depends(get_current_user),
              db: Session = Depends(get_db)):
    return image_to_out(_image_for(db, image_id, current_user, request), db)


@router.get("/{image_id}/file")
def get_image_file(image_id: int, request: Request, current_user: User = Depends(get_current_user),
                   db: Session = Depends(get_db)):
    """Berkas JPEG asli."""
    img = _image_for(db, image_id, current_user, request)
    return FileResponse(storage.resolve(img.storage_path), media_type="image/jpeg", filename=img.original_filename)


class ImagePatch(BaseModel):
    field_id: int | None


@router.patch("/{image_id}", response_model=ImageOut)
def patch_image(image_id: int, body: ImagePatch, request: Request, current_user: User = Depends(get_current_user),
                db: Session = Depends(get_db)):
    """Tautkan foto ke petak milik sendiri, atau lepas tautan (null)."""
    img = _image_for(db, image_id, current_user, request, write=True)
    if body.field_id is not None:
        get_owned_field(db, body.field_id, current_user, write=True)
    img.field_id, img.auto_linked = body.field_id, False
    db.commit()
    return image_to_out(img, db)


@router.delete("/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_image(image_id: int, request: Request, current_user: User = Depends(get_current_user),
                 db: Session = Depends(get_db)):
    """Hapus foto (soft delete); berkas tetap ada karena analisis merujuknya."""
    img = _image_for(db, image_id, current_user, request, write=True)
    img.deleted_at = func.now()
    batch = db.get(UploadBatch, img.batch_id) if img.batch_id else None
    if batch is not None and batch.status == "uploading":  # a started batch keeps its record of the file
        from app.api.batches import _recount  # local import: batches imports this module

        img.batch_id = None
        db.flush()
        _recount(db, batch)
    db.commit()
