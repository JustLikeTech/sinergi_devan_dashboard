"""
app/api/batches.py: upload batches; files are collected first, analyses start only on /start

    POST   /api/batches                        create (counts as one upload for the rate limit)
    PATCH  /api/batches/{id}                   replace the settings (only while `uploading`)
    POST   /api/batches/{id}/files             add one JPEG (only while `uploading`)
    GET    /api/batches/{id}                   batch, per-file rows, stage and summary
    POST   /api/batches/{id}/start             queue one analysis per file -> 202
    DELETE /api/batches/{id}/files/{image_id}  remove a file (only while `uploading`)

The batch `code` is display text built from the user's batch count that WIB day; two simultaneous
creates by the same user may therefore share a code (it is not unique).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, File, Request, Response, UploadFile, status
from geoalchemy2 import Geography
from sqlalchemy import cast, func, select
from sqlalchemy.orm import Session

from app.api.fields import _num, get_owned_field
from app.api.images import _missing, store_jpeg
from app.db import get_db
from app.errors import ApiError
from app.models import CameraProfile, Field, Image, NdviAnalysis, UploadBatch, User
from app.processing.metadata import gsd_from_numbers
from app.schemas.batch import (
    BatchCreate,
    BatchCreated,
    BatchFileOut,
    BatchOut,
    BatchSettingsPatch,
    BatchStarted,
    BatchSummary,
)
from app.services import storage
from app.services.analyses import _model, check_tile_and_thresholds, queue_analysis
from app.services.appsettings import get_setting
from app.services.audit import audit
from app.services.ratelimit import limiter, user_key
from app.services.sessions import get_current_user

router = APIRouter(prefix="/api/batches", tags=["Batches"])

WIB = timezone(timedelta(hours=7))
SECONDS_PER_FILE = 40
DEFAULT_SETTINGS = {
    "model_version_id": None,
    "user_thresholds": None,
    "tile_size_px": 256,
    "skip_without_gps": False,
    "save_geotiff": False,
    "mosaic": False,
}
STARTED = ApiError(409, "Batch sudah dimulai", "batch_started")


def stage_for(batch_status: str, analysis_statuses: list[str]) -> str:
    """Coarse progress label. Only the batch and analysis statuses are stored, so the finer pipeline steps
    (klasifikasi/luas) cannot be told apart while a job runs: `inferensi` covers queued and running work,
    `klasifikasi` is the short gap when every job ended but the batch rollup has not run yet."""
    if batch_status == "uploading":
        return "unggah"
    if batch_status == "validating":
        return "validasi"
    if batch_status in ("completed", "partly_failed", "failed"):
        return "selesai"
    if batch_status == "processing" and not any(s in ("queued", "running") for s in analysis_statuses):
        return "klasifikasi"
    return "inferensi"


def _settings(db: Session, raw: dict | None) -> dict:
    """Validate with the same helpers queue_analysis uses; returns the settings with defaults filled."""
    raw = {} if raw is None else raw
    bad = [k for k in raw if k not in DEFAULT_SETTINGS]
    if bad:
        raise ApiError(422, f"Pengaturan tidak dikenal: {', '.join(sorted(bad))}", "invalid_settings")
    s = {**DEFAULT_SETTINGS, **raw}
    for key in ("skip_without_gps", "save_geotiff", "mosaic"):
        if not isinstance(s[key], bool):
            raise ApiError(422, f"Pengaturan {key} harus berupa true atau false", "invalid_settings")
    for key in ("model_version_id", "tile_size_px"):
        if isinstance(s[key], bool) or not (s[key] is None or isinstance(s[key], int)):
            raise ApiError(422, f"Pengaturan {key} harus berupa bilangan bulat", "invalid_settings")
    if s["mosaic"]:
        raise ApiError(422, "Mosaik belum tersedia", "mosaic_unavailable")
    model = _model(db, "synthetic_pix2pix", s["model_version_id"])
    s["tile_size_px"] = check_tile_and_thresholds(db, model, model.scheme_id, s["tile_size_px"], s["user_thresholds"])
    s["model_version_id"] = model.id
    return s


def _batch_for(
    db: Session, batch_id: int, user: User, request: Request, write: bool = False, lock: bool = False
) -> UploadBatch:
    """Own batch; an admin may read (audited) someone else's, never write."""
    query = select(UploadBatch).where(UploadBatch.id == batch_id)
    if lock:  # populate_existing: the session may hold a stale copy from before the lock was won
        query = query.with_for_update(of=UploadBatch).execution_options(populate_existing=True)
    batch = db.scalars(query).first()
    if batch is None:
        raise ApiError(404, "Batch tidak ditemukan", "not_found")
    if batch.owner_id != user.id:
        if user.role != "admin":  # same answer as a missing row: no existence oracle
            raise ApiError(404, "Batch tidak ditemukan", "not_found")
        if write:
            raise ApiError(403, "Akses ditolak", "forbidden")
        audit(db, "admin_view", actor_id=user.id, entity="upload_batch", entity_id=batch.id, request=request)
        db.commit()
    return batch


def _live_images(batch_id: int):
    return select(Image).where(Image.batch_id == batch_id, Image.deleted_at.is_(None))


def _recount(db: Session, batch: UploadBatch) -> None:
    db.flush()  # SessionLocal has autoflush off: pending batch_id changes must reach the count query
    batch.file_count, batch.total_bytes = db.execute(
        select(func.count(), func.coalesce(func.sum(Image.size_bytes), 0)).where(
            Image.batch_id == batch.id, Image.deleted_at.is_(None)
        )
    ).one()


def _file_row(db: Session, img: Image, analysis: NdviAnalysis | None) -> BatchFileOut:
    from geoalchemy2.shape import to_shape

    gps = to_shape(img.gps_point) if img.gps_point is not None else None
    profile = db.get(CameraProfile, img.camera_profile_id) if img.camera_profile_id else None
    gsd = gsd_from_numbers(
        profile, img.width_px, _num(img.altitude_rel_m), _num(img.gimbal_pitch_deg), _num(img.focal_length_mm)
    )
    pitch = _num(img.gimbal_pitch_deg)
    flags = (["no_gps"] if gps is None else []) + (["not_nadir"] if pitch is not None and pitch > -85 else [])
    return BatchFileOut(
        id=img.id,
        file=img.original_filename,
        size=img.size_bytes,
        camera=img.camera_model,
        captured_at=img.captured_at,
        lat=gps.y if gps else None,
        lng=gps.x if gps else None,
        altitude_rel_m=_num(img.altitude_rel_m),
        gimbal_pitch_deg=pitch,
        gsd_cm=round(gsd * 100, 2) if gsd else None,
        metadata_status=img.metadata_status,
        missing=_missing(img),
        flags=flags,
        analysis_id=analysis.id if analysis else None,
        analysis_status=analysis.status if analysis else None,
    )


def _live_field(db: Session, field_id: int | None, user: User) -> int | None:
    f = db.get(Field, field_id) if field_id else None
    return f.id if f is not None and f.deleted_at is None and f.owner_id == user.id else None


def _analyses_by_image(db: Session, batch_id: int) -> dict[int, NdviAnalysis]:
    rows = db.scalars(select(NdviAnalysis).where(NdviAnalysis.batch_id == batch_id).order_by(NdviAnalysis.id))
    return {a.image_id: a for a in rows}  # later (retried) analyses win


@router.post("", response_model=BatchCreated, status_code=status.HTTP_201_CREATED)
@limiter.shared_limit("30/hour", scope="uploads", key_func=user_key)
def create_batch(
    request: Request,
    response: Response,
    body: BatchCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Buat batch unggah; analisis baru dimulai lewat /start."""
    if body.field_id is not None:
        get_owned_field(db, body.field_id, current_user, write=True)
    settings = _settings(db, body.settings)
    midnight = datetime.now(WIB).replace(hour=0, minute=0, second=0, microsecond=0)
    today = db.scalar(
        select(func.count())
        .select_from(UploadBatch)
        .where(
            UploadBatch.owner_id == current_user.id,
            UploadBatch.created_at >= midnight,
            UploadBatch.created_at < midnight + timedelta(days=1),
        )
    )
    batch = UploadBatch(
        owner_id=current_user.id,
        field_id=body.field_id,
        settings=settings,
        code=f"Batch #{midnight:%Y-%m-%d}-{today + 1:02d}",
        status="uploading",
    )
    db.add(batch)
    db.commit()
    return batch


@router.patch("/{batch_id}", response_model=BatchCreated)
def patch_batch(
    batch_id: int,
    body: BatchSettingsPatch,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Ganti pengaturan batch selagi masih mengunggah; kunci yang tak dikirim kembali ke bawaan."""
    batch = _batch_for(db, batch_id, current_user, request, write=True, lock=True)
    if batch.status != "uploading":
        raise STARTED
    batch.settings = _settings(db, body.settings)
    db.commit()
    return batch


@router.post("/{batch_id}/files", response_model=BatchFileOut, status_code=status.HTTP_201_CREATED)
async def add_file(
    batch_id: int,
    request: Request,
    response: Response,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Tambah satu foto JPEG ke batch (hanya saat status uploading)."""
    batch = _batch_for(db, batch_id, current_user, request, write=True)
    if batch.status != "uploading":
        raise STARTED
    img, created = await store_jpeg(db, current_user, file)
    # Parallel adds all pass the unlocked check above, so status and the cap are decided here under the lock.
    batch = _batch_for(db, batch_id, current_user, request, write=True, lock=True)
    if batch.status != "uploading":
        raise STARTED
    if img.batch_id is not None and img.batch_id != batch.id:  # duplicate that belongs to another live batch
        raise ApiError(409, "Foto ini sudah ada di batch lain.", "file_in_other_batch")
    if img.batch_id is None:
        _recount(db, batch)
        if batch.file_count >= int(get_setting(db, "max_batch_files", 50)):
            if created:  # brand new in this request: nothing else references it, so drop row and file
                db.delete(img)
                storage.remove_quietly(img.storage_path)
            db.commit()
            raise ApiError(422, "Batch sudah penuh", "batch_full")
        img.batch_id = batch.id
        _recount(db, batch)
    db.commit()
    if not created:
        response.status_code = status.HTTP_200_OK
    return _file_row(db, img, None)


@router.get("/{batch_id}", response_model=BatchOut)
def get_batch(
    batch_id: int, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    batch = _batch_for(db, batch_id, current_user, request)
    analyses = _analyses_by_image(db, batch.id)
    images = db.scalars(_live_images(batch.id).order_by(Image.id)).all()
    rows = [_file_row(db, img, analyses.get(img.id)) for img in images]
    coverage = (
        db.scalar(
            select(func.coalesce(func.sum(func.ST_Area(cast(Image.footprint, Geography))), 0)).where(
                Image.batch_id == batch.id, Image.deleted_at.is_(None)
            )
        )
        / 10000
    )
    # Before /start a file still has to be processed; after it only queued/running jobs remain.
    pending = sum(
        1
        for r in rows
        if r.analysis_status in ("queued", "running") or (r.analysis_status is None and batch.status == "uploading")
    )
    return BatchOut(
        id=batch.id,
        code=batch.code,
        status=batch.status,
        settings=batch.settings,
        field_id=batch.field_id,
        file_count=batch.file_count,
        total_bytes=batch.total_bytes,
        created_at=batch.created_at,
        started_at=batch.started_at,
        finished_at=batch.finished_at,
        stage=stage_for(batch.status, [a.status for a in analyses.values()]),
        files=rows,
        summary=BatchSummary(
            files=len(rows),
            total_mb=round(batch.total_bytes / 1048576, 2),
            coverage_ha=round(float(coverage), 4),
            estimated_seconds=pending * SECONDS_PER_FILE,
        ),
    )


@router.post("/{batch_id}/start", response_model=BatchStarted, status_code=status.HTTP_202_ACCEPTED)
def start_batch(
    batch_id: int, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Antrekan satu analisis per foto dengan pengaturan batch."""
    batch = _batch_for(db, batch_id, current_user, request, write=True, lock=True)
    if batch.status != "uploading":
        raise STARTED
    s = batch.settings
    query = _live_images(batch.id).order_by(Image.id)
    if s.get("skip_without_gps"):
        query = query.where(Image.gps_point.is_not(None))
    images = db.scalars(query).all()
    if not images:
        raise ApiError(422, "Batch belum berisi foto yang bisa dianalisis", "batch_empty")
    try:
        for img in images:
            queue_analysis(
                db,
                current_user,
                image=img,
                model_version_id=s["model_version_id"],
                field_id=None
                if _live_field(db, img.field_id, current_user)
                else _live_field(db, batch.field_id, current_user),
                tile_size_px=s["tile_size_px"],
                user_thresholds=s["user_thresholds"],
                batch_id=batch.id,
            )
    except BaseException:
        db.rollback()
        raise
    batch.status = "queued"
    db.commit()
    return BatchStarted(id=batch.id, status=batch.status, queued=len(images))


@router.delete("/{batch_id}/files/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_file(
    batch_id: int,
    image_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Keluarkan foto dari batch dan hapus (soft delete); hanya saat status uploading."""
    batch = _batch_for(db, batch_id, current_user, request, write=True, lock=True)
    if batch.status != "uploading":
        raise STARTED
    img = db.get(Image, image_id)
    if img is None or img.deleted_at is not None or img.batch_id != batch.id:
        raise ApiError(404, "Foto tidak ditemukan di batch ini", "not_found")
    img.batch_id = None
    if img.created_at >= batch.created_at:  # a photo that predates the batch is only detached
        img.deleted_at = func.now()
    _recount(db, batch)
    db.commit()
