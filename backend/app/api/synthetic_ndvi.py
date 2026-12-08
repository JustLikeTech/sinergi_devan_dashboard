"""Legacy Pix2Pix route, drift and snapshot endpoints (they move in M4).

`POST /analyze` is now an alias of POST /api/analyses: it queues an analysis and returns 202
{id, status}. Drift and snapshots read the `.npy` rasters the analyses keep (ndvi_raster_path).
"""

from __future__ import annotations

from typing import Optional

import numpy as np
from fastapi import APIRouter, Depends, Form, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import upload_dir
from app.db import get_db
from app.errors import ApiError
from app.models import Field, Image as ImageRecord, NdviAnalysis, User
from app.schemas.analysis import AnalysisQueued
from app.services.analyses import queue_analysis
from app.services.sessions import get_current_user
from drift_detection import compute_ndvi_drift

router = APIRouter(prefix="/api/synthetic-ndvi", tags=["Synthetic NDVI"])


def queue_alias(db: Session, user: User, ndvi_source: str, image_id: int | None, field_id: int | None) -> dict:
    """Shared body of the two legacy /analyze routes."""
    image = db.get(ImageRecord, image_id) if image_id is not None else None
    if image_id is not None and image is None:
        raise ApiError(404, "Foto tidak ditemukan", "not_found")
    a = queue_analysis(db, user, image=image, ndvi_source=ndvi_source, field_id=field_id)
    db.commit()
    return {"id": a.id, "status": a.status}


@router.post("/analyze", status_code=202, response_model=AnalysisQueued)
def analyze_rgb(
    image_id: Optional[int] = Form(None),
    source_image_id: Optional[int] = Form(None, description="old name of image_id"),
    field_id: Optional[int] = Form(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Alias of POST /api/analyses (synthetic_pix2pix); uploading a file here is no longer supported."""
    return queue_alias(db, current_user, "synthetic_pix2pix",
                       image_id if image_id is not None else source_image_id, field_id)


def _get_field(db: Session, field_id: int, user: User, write: bool = False) -> Field:
    """Admin may read a farmer's field (drift) but never write to it."""
    field = db.get(Field, field_id)
    if field is None or field.deleted_at is not None:
        raise HTTPException(status_code=404, detail=f"Field {field_id} not found.")
    if field.owner_id != user.id and (write or user.role != "admin"):
        raise HTTPException(status_code=403, detail="Access denied for this field.")
    return field


def _rasters(db: Session, field_id: int) -> list[NdviAnalysis]:
    """The field's analyses that kept an NDVI array, oldest first."""
    return list(db.scalars(
        select(NdviAnalysis)
        .where(NdviAnalysis.field_id == field_id, NdviAnalysis.ndvi_raster_path.is_not(None))
        .order_by(NdviAnalysis.created_at, NdviAnalysis.id)
    ))


@router.get("/drift/{field_id}")
def get_drift(field_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Compare the two most recent synthetic NDVI snapshots for a field."""
    _get_field(db, field_id, current_user)
    snapshots = [p for p in (upload_dir() / a.ndvi_raster_path for a in _rasters(db, field_id)) if p.is_file()]
    if len(snapshots) < 2:
        raise HTTPException(status_code=404, detail=(f"Field {field_id} needs at least 2 synthetic NDVI snapshots. "
                                                     f"Found: {len(snapshots)}. Call /analyze with field_id={field_id} first."))
    return {"field_id": field_id, "snapshot_before": snapshots[-2].name, "snapshot_after": snapshots[-1].name,
            **compute_ndvi_drift(np.load(snapshots[-2]), np.load(snapshots[-1]))}


@router.delete("/snapshots/{field_id}")
def clear_snapshots(field_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Delete all synthetic NDVI snapshots for a field (testing utility)."""
    _get_field(db, field_id, current_user, write=True)
    analyses = _rasters(db, field_id)
    for a in analyses:
        (upload_dir() / a.ndvi_raster_path).unlink(missing_ok=True)
        a.ndvi_raster_path = None
    db.commit()
    return {"deleted": len(analyses), "field_id": field_id}
