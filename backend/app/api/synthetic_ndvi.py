"""Synthetic RGB-to-NDVI analysis, GSD calculation, and drift endpoints.

Each run on a stored photo linked to a field is recorded as an ndvi_analyses row (the field's
latest); its NDVI array is kept as ndvi_raster_path (.npy) for drift, replacing ndvi_snapshots/.
"""

from __future__ import annotations

import io
import json
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Optional

import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.services.sessions import get_current_user
from app.api.fields import save_analysis
from app.config import BACKEND_DIR, get_settings, upload_dir
from app.db import get_db
from app.models import Field, Image as ImageRecord, NdviAnalysis, User
from drift_detection import compute_ndvi_drift

if TYPE_CHECKING:
    from ndvi_inference import Pix2PixNDVI

_model: Optional["Pix2PixNDVI"] = None


def _get_model() -> Pix2PixNDVI:
    """Pix2Pix V4 (best_G.pth, InstanceNorm) from PIX2PIX_V4_CHECKPOINT."""
    global _model
    if _model is None:
        checkpoint = BACKEND_DIR / get_settings().pix2pix_v4_checkpoint
        if not checkpoint.exists():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Checkpoint model Pix2Pix V4 tidak ditemukan di '{checkpoint}' (PIX2PIX_V4_CHECKPOINT).",
            )
        from ndvi_inference import Pix2PixNDVI
        _model = Pix2PixNDVI(checkpoint, device="cpu", smooth_sigma=2.0)
    return _model


def _source_path(image: ImageRecord) -> Path:
    return upload_dir() / image.storage_path


def _record_field_analysis(db: Session, *, user_id: int, field_record: Optional[Field],
                           source_image: Optional[ImageRecord], ndvi_source: str, model_name: str,
                           stored_stats: dict, colormap_name: str, area_ha: Optional[float] = None,
                           ndvi: Optional[np.ndarray] = None) -> Optional[dict]:
    """Record the run as the field's latest analysis (the old code wrote the field's NDVI
    columns). An analysis needs a source photo (one_source CHECK), so an ad-hoc rgb_file run
    is not stored. With `ndvi`, keeps the array for drift and returns drift vs the previous one."""
    if not (field_record and source_image) or stored_stats.get("mean") is None:
        return None
    previous = db.scalars(
        select(NdviAnalysis)
        .where(NdviAnalysis.field_id == field_record.id, NdviAnalysis.ndvi_raster_path.is_not(None))
        .order_by(NdviAnalysis.created_at.desc(), NdviAnalysis.id.desc())
        .limit(1)
    ).first()
    raster = None
    if ndvi is not None:
        raster = f"ndvi/{uuid.uuid4().hex}.npy"
        np.save(upload_dir("ndvi") / Path(raster).name, ndvi)
    save_analysis(db, user_id=user_id, field=field_record, ndvi_source=ndvi_source,
                  model_name=model_name, stats=stored_stats, image_id=source_image.id,
                  area_ha=area_ha, area_source="field_polygon" if area_ha else "none",
                  overlay_png_path=colormap_name, ndvi_raster_path=raster)
    field_record.yield_t_per_ha = max(1.0, round(stored_stats["mean"] * 8.5, 1))
    db.commit()
    if raster is None or previous is None:
        return None
    drift = compute_ndvi_drift(np.load(upload_dir() / previous.ndvi_raster_path), ndvi)
    drift["compared_to"] = Path(previous.ndvi_raster_path).name
    return drift


def _get_field(db: Session, field_id: int, user: User, write: bool = False) -> Field:
    """Admin may read a farmer's field (drift) but never write to it."""
    field = db.get(Field, field_id)
    if field is None or field.deleted_at is not None:
        raise HTTPException(status_code=404, detail=f"Field {field_id} not found.")
    if field.owner_id != user.id and (write or user.role != "admin"):
        raise HTTPException(status_code=403, detail="Access denied for this field.")
    return field


_COLORMAP_STOPS = [
    (-1.00, (165, 0, 38)), (-0.10, (215, 48, 39)), (0.00, (244, 109, 67)),
    (0.15, (253, 174, 97)), (0.30, (255, 255, 191)), (0.45, (166, 217, 106)),
    (0.60, (102, 189, 99)), (0.75, (26, 152, 80)), (1.00, (0, 104, 55)),
]


def _ndvi_to_rgba(ndvi: np.ndarray) -> np.ndarray:
    h, w = ndvi.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    for index in range(len(_COLORMAP_STOPS) - 1):
        v0, c0 = _COLORMAP_STOPS[index]
        v1, c1 = _COLORMAP_STOPS[index + 1]
        mask = (ndvi >= v0) & (ndvi < v1)
        if not mask.any():
            continue
        t = ((ndvi[mask] - v0) / (v1 - v0)).reshape(-1, 1)
        rgba[mask, :3] = np.clip(np.array(c0, dtype=np.float32) + t * (np.array(c1, dtype=np.float32) - np.array(c0, dtype=np.float32)), 0, 255).astype(np.uint8)
        rgba[mask, 3] = 200
    rgba[ndvi >= 1.0, :3] = _COLORMAP_STOPS[-1][1]
    rgba[ndvi >= 1.0, 3] = 200
    return rgba


def _classify_ndvi(ndvi: np.ndarray) -> dict:
    valid = ndvi[~np.isnan(ndvi)]
    total = len(valid)
    if total == 0:
        return {}
    return {"classes": {
        "Rusak": float(np.sum(valid <= 0.00) / total * 100),
        "Kurang Sehat": float(np.sum((valid > 0.00) & (valid <= 0.33)) / total * 100),
        "Sehat": float(np.sum((valid > 0.33) & (valid <= 0.66)) / total * 100),
        "Sangat Sehat": float(np.sum(valid > 0.66) / total * 100),
    }, "mean": round(float(np.mean(valid)), 4), "min": round(float(np.min(valid)), 4),
        "max": round(float(np.max(valid)), 4), "std": round(float(np.std(valid)), 4)}


def _stored_classification(stats: dict, area_ha: Optional[float] = None) -> dict:
    """Translate synthetic classes to the format consumed by /api/images and the UI."""
    classes = stats.get("classes", {})
    stored = {
        "non_veg": float(classes.get("Rusak", 0.0)),
        "sparse": float(classes.get("Kurang Sehat", 0.0)),
        "moderate": float(classes.get("Sehat", 0.0)),
        "dense": float(classes.get("Sangat Sehat", 0.0)),
        "mean": stats.get("mean"),
        "min": stats.get("min"),
        "max": stats.get("max"),
        "std": stats.get("std"),
        "synthetic": True,
    }
    if area_ha is not None:
        for key in ("non_veg", "sparse", "moderate", "dense"):
            stored[f"{key}_ha"] = round(stored[key] / 100 * area_ha, 6)
    return stored


def _area_ha(field: Optional[Field]) -> Optional[float]:
    if field is None:
        return None
    area = field.manual_area_ha or field.area_ha_polygon
    return float(area) if area else None


def _compute_gsd(altitude_m: float, sensor_width_mm: float = 6.17,
                 focal_length_mm: float = 4.74, image_width_px: int = 4056) -> float:
    """Ground Sample Distance in cm/pixel using DJI Mavic 2 Pro defaults."""
    return round((altitude_m * sensor_width_mm * 100) / (focal_length_mm * image_width_px), 4)


def _preview_source_image(image: Image.Image, max_dim: int = 384) -> Image.Image:
    """Resize a stored capture for fast tiled inference while preserving its full frame/aspect."""
    width, height = image.size
    scale = min(1.0, max_dim / max(width, height))
    input_size = 256
    if min(width, height) * scale < input_size:
        scale = input_size / min(width, height)
    target = (max(1, round(width * scale)), max(1, round(height * scale)))
    return image if target == image.size else image.resize(target, Image.Resampling.LANCZOS)


router = APIRouter(prefix="/api/synthetic-ndvi", tags=["Synthetic NDVI"])


@router.post("/analyze")
async def analyze_rgb(
    rgb_file: Optional[UploadFile] = File(None, description="RGB drone image (JPG/PNG/TIFF)"),
    source_image_id: Optional[int] = Form(None, description="Existing RGB image to analyze without re-uploading"),
    field_id: Optional[int] = Form(None, description="Link result to an existing field"),
    latitude: Optional[float] = Form(None, description="Image centre latitude"),
    longitude: Optional[float] = Form(None, description="Image centre longitude"),
    altitude_m: Optional[float] = Form(None, description="Flight altitude in metres (for GSD)"),
    gimbal_yaw: Optional[float] = Form(None, description="Gimbal yaw angle (degrees)"),
    full_res: bool = Form(False, description="Tiled full-resolution inference"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Upload RGB data and return generated NDVI, GSD, statistics, and drift."""
    source_image: Optional[ImageRecord] = None
    if source_image_id is not None:
        source_image = db.get(ImageRecord, source_image_id)
        if source_image is None or source_image.deleted_at is not None:
            raise HTTPException(status_code=404, detail="RGB source image not found.")
        if source_image.uploader_id != current_user.id:  # analyze writes: owner only
            raise HTTPException(status_code=403, detail="Access denied for this RGB image.")
        if field_id is not None and source_image.field_id not in (None, field_id):
            raise HTTPException(status_code=400, detail="field_id does not match the RGB source image.")
        if field_id is None:
            field_id = source_image.field_id
    elif rgb_file is None:
        raise HTTPException(status_code=422, detail="Provide rgb_file or source_image_id.")

    field_record: Optional[Field] = _get_field(db, field_id, current_user, write=True) if field_id is not None else None

    allowed = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
    input_name = source_image.original_filename if source_image else (rgb_file.filename or "")
    suffix = Path(input_name).suffix.lower()
    if suffix not in allowed:
        raise HTTPException(status_code=400, detail=f"Unsupported file type '{suffix}'. Allowed: {allowed}")
    if source_image:
        source_path = _source_path(source_image)
        if not source_path.is_file():
            raise HTTPException(status_code=404, detail="RGB source file is missing from storage.")
        if source_path.stat().st_size > 200 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="File exceeds 200 MB limit.")

        # This machine's CPU-only inference takes 20-90s per image (2 logical
        # cores). If this exact image was already run through this model
        # before, its colormap + stats are still sitting on disk from that
        # run — reuse them instead of paying for another forward pass.
        if not full_res:
            stem = Path(source_image.storage_path).stem
            cached_colormap = upload_dir() / f"{stem}_ndvi.png"
            cached_stats = upload_dir() / f"{stem}_ndvi_stats.json"
            if cached_colormap.is_file() and cached_stats.is_file():
                with cached_stats.open("r", encoding="utf-8") as stats_file:
                    stored_stats = json.load(stats_file)
                stats = {
                    "classes": {
                        "Rusak": stored_stats.get("non_veg", 0.0),
                        "Kurang Sehat": stored_stats.get("sparse", 0.0),
                        "Sehat": stored_stats.get("moderate", 0.0),
                        "Sangat Sehat": stored_stats.get("dense", 0.0),
                    },
                    "mean": stored_stats.get("mean"), "min": stored_stats.get("min"),
                    "max": stored_stats.get("max"), "std": stored_stats.get("std"),
                }
                orig_w, orig_h = Image.open(source_path).size
                ndvi_w, ndvi_h = Image.open(cached_colormap).size
                _record_field_analysis(
                    db, user_id=current_user.id, field_record=field_record,
                    source_image=source_image, ndvi_source="synthetic_pix2pix",
                    model_name="pix2pix_v4", stored_stats=stored_stats,
                    colormap_name=cached_colormap.name)
                gsd_info: dict = {}
                if altitude_m is not None and altitude_m > 0:
                    gsd_cm = _compute_gsd(altitude_m, image_width_px=orig_w)
                    gsd_info = {"gsd_cm_per_px": gsd_cm, "coverage_width_m": round(gsd_cm * orig_w / 100, 2),
                                "coverage_height_m": round(gsd_cm * orig_h / 100, 2),
                                "ndvi_resolution": f"{ndvi_w}x{ndvi_h}",
                                "note": "Cached synthetic NDVI (previously generated for this image)."}
                return {"status": "success", "model": "Pix2Pix RGB->NDVI (synthetic, cached)", "inference_ms": 0,
                        "original_size": f"{orig_w}x{orig_h}", "ndvi_size": f"{ndvi_w}x{ndvi_h}",
                        "colormap_url": f"/api/images/file/{cached_colormap.name}", "ndvi_stats": stats,
                        "ndvi_classes": stored_stats, "source_image_id": source_image_id,
                        "gsd": gsd_info or None,
                        "location": {"latitude": latitude, "longitude": longitude, "altitude_m": altitude_m,
                                     "gimbal_yaw": gimbal_yaw} if latitude is not None else None,
                        "drift": None, "field_id": field_id}

        try:
            pil_img = Image.open(source_path).convert("RGB")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Cannot open image: {exc}") from exc
    else:
        contents = await rgb_file.read()
        if len(contents) > 200 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="File exceeds 200 MB limit.")
        try:
            pil_img = Image.open(io.BytesIO(contents)).convert("RGB")
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"Cannot open image: {exc}") from exc
    orig_w, orig_h = pil_img.size
    model = _get_model()
    t0 = time.time()
    if full_res:
        ndvi = model.predict_full_res(pil_img)
    elif source_image:
        # The map overlay must represent the entire RGB footprint, not only
        # the model's training-time centre crop. A bounded preview keeps the
        # click responsive while tiled inference preserves the full frame.
        ndvi = model.predict_full_res(_preview_source_image(pil_img))
    else:
        ndvi = model.predict(pil_img)
    inference_ms = round((time.time() - t0) * 1000)
    uid = uuid.uuid4().hex
    colormap_name = (f"{Path(source_image.storage_path).stem}_ndvi.png"
                     if source_image else f"{uid}_synthetic_ndvi.png")
    Image.fromarray(_ndvi_to_rgba(ndvi), "RGBA").save(upload_dir() / colormap_name)
    stats = _classify_ndvi(ndvi)
    area_ha = _area_ha(field_record)
    stored_stats = _stored_classification(stats, area_ha)

    if source_image:
        stats_name = f"{Path(source_image.storage_path).stem}_ndvi_stats.json"
        with (upload_dir() / stats_name).open("w", encoding="utf-8") as stats_file:
            json.dump(stored_stats, stats_file)

    drift_result = _record_field_analysis(
        db, user_id=current_user.id, field_record=field_record, source_image=source_image,
        ndvi_source="synthetic_pix2pix", model_name="pix2pix_v4", stored_stats=stored_stats,
        colormap_name=colormap_name, area_ha=area_ha, ndvi=ndvi)
    gsd_info: dict = {}
    if altitude_m is not None and altitude_m > 0:
        gsd_cm = _compute_gsd(altitude_m, image_width_px=orig_w)
        h, w = ndvi.shape
        gsd_info = {"gsd_cm_per_px": gsd_cm, "coverage_width_m": round(gsd_cm * orig_w / 100, 2),
                    "coverage_height_m": round(gsd_cm * orig_h / 100, 2), "ndvi_resolution": f"{w}x{h} px",
                    "note": ("Full-resolution inference." if full_res else
                             "Full-frame synthetic NDVI preview." if source_image else
                             "Standard 256x256 centre-crop inference.")}
    return {"status": "success", "model": "Pix2Pix RGB->NDVI (synthetic)", "inference_ms": inference_ms,
            "original_size": f"{orig_w}x{orig_h}", "ndvi_size": f"{ndvi.shape[1]}x{ndvi.shape[0]}",
            "colormap_url": f"/api/images/file/{colormap_name}", "ndvi_stats": stats,
            "ndvi_classes": stored_stats, "source_image_id": source_image_id,
            "gsd": gsd_info or None,
            "location": {"latitude": latitude, "longitude": longitude, "altitude_m": altitude_m, "gimbal_yaw": gimbal_yaw} if latitude is not None else None,
            "drift": drift_result or None, "field_id": field_id}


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
    snapshots = [upload_dir() / a.ndvi_raster_path for a in _rasters(db, field_id)]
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
