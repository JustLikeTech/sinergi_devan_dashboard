"""Legacy CycleGAN route: alias of POST /api/analyses with ndvi_source synthetic_cyclegan."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Form
from sqlalchemy.orm import Session

from app.api.synthetic_ndvi import queue_alias
from app.db import get_db
from app.models import User
from app.schemas.analysis import AnalysisQueued
from app.services.sessions import get_current_user

router = APIRouter(prefix="/api/cyclegan-ndvi", tags=["CycleGAN NDVI"])


@router.post("/analyze", status_code=202, response_model=AnalysisQueued)
def analyze_rgb(
    image_id: Optional[int] = Form(None),
    source_image_id: Optional[int] = Form(None, description="old name of image_id"),
    field_id: Optional[int] = Form(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Alias of POST /api/analyses (synthetic_cyclegan)."""
    return queue_alias(db, current_user, "synthetic_cyclegan",
                       image_id if image_id is not None else source_image_id, field_id)
