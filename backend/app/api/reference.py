"""Data rujukan publik: versi dokumen hukum, kelas kesehatan, model, profil kamera."""

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.cli import SETTINGS
from app.db import get_db
from app.models import AppSetting, CameraProfile, HealthClassScheme, ModelVersion, User
from app.services.appsettings import get_setting
from app.services.sessions import get_current_user

router = APIRouter(prefix="/api", tags=["Reference"])


@router.get("/legal/versions")
def legal_versions(db: Session = Depends(get_db)):
    return db.scalar(select(AppSetting.value).where(AppSetting.key == "legal_versions"))


def class_row(c) -> dict:
    return {
        "code": c.code,
        "label_id": c.label_id,
        "ndvi_min": c.ndvi_min,
        "ndvi_max": c.ndvi_max,
        "color_hex": c.color_hex,
        "is_damaged": c.is_damaged,
        "sort_order": c.sort_order,
    }


@router.get("/health-classes")
def health_classes(db: Session = Depends(get_db)):
    scheme = db.scalar(
        select(HealthClassScheme).where(HealthClassScheme.is_active).options(selectinload(HealthClassScheme.classes))
    )
    return {
        "scheme_id": scheme.id,
        "code": scheme.code,
        "name": scheme.name,
        "classes": [class_row(c) for c in scheme.classes],
    }


@router.get("/map-tiles")
def map_tiles(db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return get_setting(db, "map_tile_url", SETTINGS["map_tile_url"])


@router.get("/model-versions")
def model_versions(selectable: bool = False, db: Session = Depends(get_db)):
    q = select(ModelVersion).order_by(ModelVersion.is_default.desc(), ModelVersion.name.desc())
    if selectable:
        q = q.where(ModelVersion.is_selectable)
    return [
        {
            "id": m.id,
            "name": m.name,
            "family": m.family,
            "input_size_px": m.input_size_px,
            "tile_overlap_px": m.tile_overlap_px,
            "ndvi_range": m.ndvi_range,
            "is_default": m.is_default,
            "scheme_id": m.scheme_id,
            "notes": m.notes,
            "supported_tile_sizes": m.supported_tile_sizes,
        }
        for m in db.scalars(q)
    ]


@router.get("/camera-profiles")
def camera_profiles(db: Session = Depends(get_db)):
    return [
        {
            "id": c.id,
            "model": c.model,
            "sensor_width_mm": c.sensor_width_mm,
            "sensor_height_mm": c.sensor_height_mm,
            "focal_length_mm": c.focal_length_mm,
            "image_width_px": c.image_width_px,
            "image_height_px": c.image_height_px,
            "notes": c.notes,
        }
        for c in db.scalars(select(CameraProfile).order_by(CameraProfile.id))
    ]
