"""Legacy Pix2Pix route (drift and snapshots moved to /api/fields/{id}/drift in M4.8).

`POST /analyze` is now an alias of POST /api/analyses: it queues an analysis and returns 202
{id, status}."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Form
from sqlalchemy.orm import Session

from app.db import get_db
from app.errors import ApiError
from app.models import Image as ImageRecord, User
from app.schemas.analysis import AnalysisQueued
from app.services.analyses import queue_analysis
from app.services.sessions import get_current_user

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
