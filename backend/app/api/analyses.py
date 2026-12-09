"""
app/api/analyses.py: NDVI analyses (queued, computed by app/worker.py)

    POST   /api/analyses                  queue one analysis -> 202 {id, status}
    GET    /api/analyses                  own analyses (page, limit, field_id, image_id, status)
    GET    /api/analyses/{id}             full result (owner, or admin with an audit row)
    GET    /api/analyses/{id}/overlay     overlay PNG (owner, or admin with an audit row)
    PATCH  /api/analyses/{id}/thresholds  re-class from the stored NDVI raster, no inference
    POST   /api/analyses/{id}/retry       queue a failed analysis again -> 202
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from geoalchemy2.shape import to_shape
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import ApiError
from app.models import HealthClassScheme, Image, ModelVersion, NdviAnalysis, OrthoMosaic, UploadBatch, User
from app.processing.classify import scheme_classes, validate_lower_bounds
from app.processing.pipeline import recompute
from app.schemas.analysis import AnalysisCreate, AnalysisQueued, ThresholdsPatch
from app.services import storage
from app.services.analyses import queue_analysis
from app.services.audit import audit
from app.services.sessions import get_current_user

router = APIRouter(prefix="/api/analyses", tags=["Analyses"])

DONE = ("completed", "completed_pct_only")
DISCLAIMER = "NDVI sintetis hasil model, bukan pengukuran sensor multispektral."
PCT_ONLY = "Luas tidak dapat dihitung: metadata foto tidak lengkap. Ditampilkan persentase saja."
NOT_READY = ApiError(409, "Analisis belum selesai", "not_ready")


def _f(v) -> float | None:
    return None if v is None else float(v)


def _analysis_for(db: Session, analysis_id: int, user: User, request: Request, write: bool = False) -> NdviAnalysis:
    """Analysis the user may see; an admin reading someone else's leaves an audit row, never writes."""
    a = db.get(NdviAnalysis, analysis_id)
    if a is None:
        raise ApiError(404, "Analisis tidak ditemukan", "not_found")
    if a.requested_by != user.id:
        if user.role != "admin":  # same answer as a missing row: no existence oracle
            raise ApiError(404, "Analisis tidak ditemukan", "not_found")
        if write:
            raise ApiError(403, "Akses ditolak", "forbidden")
        audit(db, "admin_view", actor_id=user.id, entity="ndvi_analysis", entity_id=a.id, request=request)
        db.commit()
    return a


def analysis_out(db: Session, a: NdviAnalysis, user: User) -> dict:
    """The one body shape of GET, PATCH thresholds and retry."""
    model = db.get(ModelVersion, a.model_version_id) if a.model_version_id else None
    scheme = db.get(HealthClassScheme, a.scheme_id)
    synthetic = a.ndvi_source != "real_multispectral"
    bounds = None
    if a.overlay_bounds is not None:
        west, south, east, north = to_shape(a.overlay_bounds).bounds
        bounds = [[south, west], [north, east]]
    return {
        "id": a.id,
        "status": a.status,
        "ndvi_source": a.ndvi_source,
        "image_id": a.image_id,
        "orthomosaic_id": a.orthomosaic_id,
        "field_id": a.field_id,
        "batch_id": a.batch_id,
        "tile_size_px": a.tile_size_px,
        "queued_at": a.queued_at,
        "started_at": a.started_at,
        "finished_at": a.finished_at,
        "duration_ms": a.duration_ms,
        "stats": {
            "mean": _f(a.ndvi_mean),
            "min": _f(a.ndvi_min),
            "max": _f(a.ndvi_max),
            "std": _f(a.ndvi_std),
            "valid_pixels": a.valid_pixels,
            "nodata_pixels": a.nodata_pixels,
        },
        "class_breakdown": a.class_breakdown,
        "damaged_pct": _f(a.damaged_pct),
        "damaged_ha": _f(a.damaged_ha),
        "total_area_ha": _f(a.total_area_ha),
        "area_source": a.area_source,
        "warning": PCT_ONLY if a.status == "completed_pct_only" else None,
        "synthetic": synthetic,
        "disclaimer": DISCLAIMER if synthetic else None,
        "model": {"name": model.name, "notes": model.notes} if model else None,
        "scheme": {
            "code": scheme.code,
            "name": scheme.name,
            "source_citation": scheme.source_citation,
            "differs_from_active": not scheme.is_active,
        },
        "thresholds": {c.code: c.lo for c in scheme_classes(db, a.scheme_id, a.user_thresholds)},
        "overlay": (
            {
                "url": f"/api/analyses/{a.id}/overlay?v="
                + a.overlay_png_path.rpartition("/")[2].rpartition(".")[0].rpartition("-")[2],
                "bounds": bounds,
            }
            if a.overlay_png_path
            else None
        ),
        "hotspots": a.hotspots,
        "error_message": a.error_message,
        "can_retry": a.status == "failed" and a.requested_by == user.id,
        "requested_by": a.requested_by,
    }


def _list_item(a: NdviAnalysis) -> dict:
    """Lighter list row: status, source and headline numbers (use GET /{id} for the rest)."""
    return {
        "id": a.id,
        "status": a.status,
        "ndvi_source": a.ndvi_source,
        "image_id": a.image_id,
        "orthomosaic_id": a.orthomosaic_id,
        "field_id": a.field_id,
        "queued_at": a.queued_at,
        "finished_at": a.finished_at,
        "damaged_pct": _f(a.damaged_pct),
        "damaged_ha": _f(a.damaged_ha),
        "total_area_ha": _f(a.total_area_ha),
        "area_source": a.area_source,
        "synthetic": a.ndvi_source != "real_multispectral",
        "error_message": a.error_message,
    }


@router.post("", status_code=202, response_model=AnalysisQueued)
def create_analysis(
    body: AnalysisCreate, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Antrekan satu analisis NDVI; aturan sumber, model, skema dan luas ada di queue_analysis."""
    image = db.get(Image, body.image_id) if body.image_id is not None else None
    ortho = db.get(OrthoMosaic, body.orthomosaic_id) if body.orthomosaic_id is not None else None
    if (body.image_id is not None) != (body.orthomosaic_id is not None) and image is None and ortho is None:
        raise ApiError(
            404, "Foto tidak ditemukan" if body.image_id is not None else "Ortomosaik tidak ditemukan", "not_found"
        )
    a = queue_analysis(
        db,
        current_user,
        image=image,
        ortho=ortho,
        ndvi_source=body.ndvi_source,
        model_version_id=body.model_version_id,
        field_id=body.field_id,
        manual_area_ha=body.manual_area_ha,
        tile_size_px=body.tile_size_px,
        user_thresholds=body.user_thresholds,
    )
    db.commit()
    return {"id": a.id, "status": a.status}


@router.get("")
def list_analyses(
    page: int = Query(1, ge=1, le=100000),
    limit: int = Query(20, ge=1, le=100),
    field_id: int | None = None,
    image_id: int | None = None,
    status: Literal["queued", "running", "completed", "completed_pct_only", "failed"] | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Analisis milik sendiri, terbaru dulu."""
    q = select(NdviAnalysis).where(NdviAnalysis.requested_by == current_user.id)
    for col, value in (
        (NdviAnalysis.field_id, field_id),
        (NdviAnalysis.image_id, image_id),
        (NdviAnalysis.status, status),
    ):
        if value is not None:
            q = q.where(col == value)
    q = q.order_by(NdviAnalysis.id.desc()).offset((page - 1) * limit).limit(limit)
    return [_list_item(a) for a in db.scalars(q)]


@router.get("/{analysis_id}")
def get_analysis(
    analysis_id: int, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    return analysis_out(db, _analysis_for(db, analysis_id, current_user, request), current_user)


@router.get("/{analysis_id}/overlay")
def get_overlay(
    analysis_id: int, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """PNG RGBA hasil klasifikasi."""
    a = _analysis_for(db, analysis_id, current_user, request)
    if a.status not in DONE:
        raise NOT_READY
    if not a.overlay_png_path:
        raise ApiError(404, "Overlay tidak ditemukan", "not_found")
    return FileResponse(
        storage.resolve(a.overlay_png_path), media_type="image/png", headers={"Cache-Control": "private, max-age=60"}
    )


@router.patch("/{analysis_id}/thresholds")
def patch_thresholds(
    analysis_id: int,
    body: ThresholdsPatch,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Hitung ulang kelas dari raster NDVI tersimpan (tanpa inferensi); null mengembalikan batas bawaan skema."""
    a = _analysis_for(db, analysis_id, current_user, request, write=True)
    a = db.execute(
        select(NdviAnalysis).where(NdviAnalysis.id == a.id).with_for_update().execution_options(populate_existing=True)
    ).scalar_one()  # serialise concurrent PATCHes
    if a.status not in DONE:
        raise NOT_READY
    if not a.ndvi_raster_path:  # snapshots cleared: same code as recompute
        raise ApiError(
            409, "Data NDVI untuk analisis ini tidak tersedia lagi. Jalankan analisis ulang.", "raster_missing"
        )
    if body.lower_bounds is not None:
        validate_lower_bounds(scheme_classes(db, a.scheme_id), body.lower_bounds)
    old = a.overlay_png_path
    try:
        recompute(db, a, body.lower_bounds)
        new = a.overlay_png_path
        db.commit()
    except Exception:
        db.rollback()
        if "new" in locals():
            storage.remove_quietly(new)
        raise
    if old and old.startswith(f"analyses/{a.id}/") and old != new:  # legacy bare names are never deleted
        storage.remove_quietly(old)
    return analysis_out(db, a, current_user)


@router.post("/{analysis_id}/retry", status_code=202, response_model=AnalysisQueued)
def retry_analysis(
    analysis_id: int, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    a = _analysis_for(db, analysis_id, current_user, request, write=True)
    if a.status != "failed":
        raise ApiError(409, "Hanya analisis yang gagal yang dapat diulang", "not_failed")
    a.status, a.error_message, a.worker_id = "queued", None, None
    a.started_at = a.finished_at = a.duration_ms = None
    a.queued_at = datetime.now(UTC)
    if a.batch_id is not None:  # finish_batch_if_done closes it again when the rerun ends
        batch = db.get(UploadBatch, a.batch_id)
        batch.status, batch.finished_at = "processing", None
    db.commit()
    return {"id": a.id, "status": a.status}
