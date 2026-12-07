"""CycleGAN RGB-to-NDVI analysis endpoint (G_A: ResNet-9 generator)."""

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
from sqlalchemy.orm import Session

from app.services.sessions import get_current_user
from app.api.synthetic_ndvi import _area_ha, _get_field, _record_field_analysis, _source_path
from app.config import BACKEND_DIR, get_settings, upload_dir
from app.db import get_db
from app.models import Field, Image as ImageRecord, User

if TYPE_CHECKING:
    from cyclegan_inference import CycleGANNDVI

_model: Optional["CycleGANNDVI"] = None


def _get_model() -> "CycleGANNDVI":
    global _model
    if _model is None:
        checkpoint = BACKEND_DIR / get_settings().cyclegan_checkpoint
        if not checkpoint.exists():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=f"Checkpoint CycleGAN tidak ditemukan di '{checkpoint}' (CYCLEGAN_CHECKPOINT).",
            )
        from cyclegan_inference import CycleGANNDVI
        _model = CycleGANNDVI(checkpoint, device="cpu", smooth_sigma=1.5)
    return _model


# Reuse colormap from synthetic_ndvi (same visual convention)
_COLORMAP_STOPS = [
    (-1.00, (165, 0,  38)), (-0.10, (215, 48, 39)), (0.00, (244, 109, 67)),
    (0.15, (253, 174, 97)), (0.30, (255, 255, 191)), (0.45, (166, 217, 106)),
    (0.60, (102, 189, 99)), (0.75, (26,  152, 80)),  (1.00, (0,  104, 55)),
]


def _ndvi_to_rgba(ndvi: np.ndarray) -> np.ndarray:
    h, w = ndvi.shape
    rgba = np.zeros((h, w, 4), dtype=np.uint8)
    for i in range(len(_COLORMAP_STOPS) - 1):
        v0, c0 = _COLORMAP_STOPS[i]
        v1, c1 = _COLORMAP_STOPS[i + 1]
        mask = (ndvi >= v0) & (ndvi < v1)
        if not mask.any():
            continue
        t = ((ndvi[mask] - v0) / (v1 - v0)).reshape(-1, 1)
        rgba[mask, :3] = np.clip(
            np.array(c0, dtype=np.float32) + t * (np.array(c1, dtype=np.float32) - np.array(c0, dtype=np.float32)),
            0, 255
        ).astype(np.uint8)
        rgba[mask, 3] = 200
    rgba[ndvi >= 1.0, :3] = _COLORMAP_STOPS[-1][1]
    rgba[ndvi >= 1.0, 3] = 200
    return rgba


def _classify_ndvi(ndvi: np.ndarray) -> dict:
    valid = ndvi[~np.isnan(ndvi)]
    total = len(valid)
    if total == 0:
        return {}
    return {
        "classes": {
            "Rusak":        float(np.sum(valid <= 0.00)                          / total * 100),
            "Kurang Sehat": float(np.sum((valid > 0.00) & (valid <= 0.33))       / total * 100),
            "Sehat":        float(np.sum((valid > 0.33) & (valid <= 0.66))       / total * 100),
            "Sangat Sehat": float(np.sum(valid > 0.66)                           / total * 100),
        },
        "mean": round(float(np.mean(valid)), 4),
        "min":  round(float(np.min(valid)),  4),
        "max":  round(float(np.max(valid)),  4),
        "std":  round(float(np.std(valid)),  4),
    }


def _stored_classification(stats: dict, area_ha: Optional[float] = None) -> dict:
    classes = stats.get("classes", {})
    stored = {
        "non_veg":  float(classes.get("Rusak",        0.0)),
        "sparse":   float(classes.get("Kurang Sehat", 0.0)),
        "moderate": float(classes.get("Sehat",        0.0)),
        "dense":    float(classes.get("Sangat Sehat", 0.0)),
        "mean": stats.get("mean"),
        "min":  stats.get("min"),
        "max":  stats.get("max"),
        "std":  stats.get("std"),
        "synthetic": True,
        "model": "CycleGAN",
    }
    if area_ha is not None:
        for key in ("non_veg", "sparse", "moderate", "dense"):
            stored[f"{key}_ha"] = round(stored[key] / 100 * area_ha, 6)
    return stored


def _preview_source_image(image: Image.Image, max_dim: int = 384) -> Image.Image:
    """Resize for fast inference while keeping the full frame."""
    width, height = image.size
    scale = min(1.0, max_dim / max(width, height))
    input_size = 256
    if min(width, height) * scale < input_size:
        scale = input_size / min(width, height)
    target = (max(1, round(width * scale)), max(1, round(height * scale)))
    return image if target == image.size else image.resize(target, Image.Resampling.LANCZOS)


router = APIRouter(prefix="/api/cyclegan-ndvi", tags=["CycleGAN NDVI"])


@router.post("/analyze")
async def analyze_rgb(
    rgb_file: Optional[UploadFile] = File(None, description="RGB drone image (JPG/PNG/TIFF)"),
    source_image_id: Optional[int] = Form(None, description="Existing RGB image ID to analyze"),
    field_id: Optional[int] = Form(None, description="Link result to an existing field"),
    latitude:   Optional[float] = Form(None),
    longitude:  Optional[float] = Form(None),
    altitude_m: Optional[float] = Form(None),
    gimbal_yaw: Optional[float] = Form(None),
    full_res: bool = Form(False, description="Full-resolution tiled inference"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """CycleGAN RGB-to-NDVI: same interface as /api/synthetic-ndvi/analyze."""
    source_image: Optional[ImageRecord] = None
    if source_image_id is not None:
        source_image = db.get(ImageRecord, source_image_id)
        if source_image is None or source_image.deleted_at is not None:
            raise HTTPException(status_code=404, detail="RGB source image not found.")
        if source_image.uploader_id != current_user.id:  # analyze writes: owner only
            raise HTTPException(status_code=403, detail="Access denied for this RGB image.")
        if field_id is not None and source_image.field_id not in (None, field_id):
            raise HTTPException(status_code=400, detail="field_id does not match the source image.")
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

        # CPU-only inference on this machine (2 logical cores) takes many
        # seconds to tens of seconds per image. Reuse a previous run's
        # colormap + stats for this exact image instead of recomputing.
        if not full_res:
            stem = Path(source_image.storage_path).stem
            cached_colormap = upload_dir() / f"{stem}_cyclegan_ndvi.png"
            cached_stats = upload_dir() / f"{stem}_cyclegan_ndvi_stats.json"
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
                    source_image=source_image, ndvi_source="synthetic_cyclegan",
                    model_name="cyclegan_v2_2", stored_stats=stored_stats,
                    colormap_name=cached_colormap.name)
                return {
                    "status": "success", "model": "CycleGAN RGB->NDVI (ResNet-9, unpaired, cached)",
                    "inference_ms": 0, "original_size": f"{orig_w}x{orig_h}", "ndvi_size": f"{ndvi_w}x{ndvi_h}",
                    "colormap_url": f"/api/images/file/{cached_colormap.name}", "ndvi_stats": stats,
                    "ndvi_classes": stored_stats, "source_image_id": source_image_id,
                    "location": {"latitude": latitude, "longitude": longitude, "altitude_m": altitude_m,
                                 "gimbal_yaw": gimbal_yaw} if latitude is not None else None,
                    "field_id": field_id,
                }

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
        ndvi = model.predict_full_res(_preview_source_image(pil_img))
    else:
        ndvi = model.predict(pil_img)
    inference_ms = round((time.time() - t0) * 1000)

    uid = uuid.uuid4().hex
    # Use a distinct _cyclegan_ndvi suffix to avoid clobbering Pix2Pix outputs
    colormap_name = (
        f"{Path(source_image.storage_path).stem}_cyclegan_ndvi.png"
        if source_image else f"{uid}_cyclegan_ndvi.png"
    )
    Image.fromarray(_ndvi_to_rgba(ndvi), "RGBA").save(upload_dir() / colormap_name)

    stats = _classify_ndvi(ndvi)
    area_ha = _area_ha(field_record)
    stored_stats = _stored_classification(stats, area_ha)

    if source_image:
        stats_name = f"{Path(source_image.storage_path).stem}_cyclegan_ndvi_stats.json"
        with (upload_dir() / stats_name).open("w", encoding="utf-8") as sf:
            json.dump(stored_stats, sf)

    # No ndvi array: the old CycleGAN route never kept drift snapshots.
    _record_field_analysis(
        db, user_id=current_user.id, field_record=field_record, source_image=source_image,
        ndvi_source="synthetic_cyclegan", model_name="cyclegan_v2_2", stored_stats=stored_stats,
        colormap_name=colormap_name, area_ha=area_ha)

    return {
        "status": "success",
        "model": "CycleGAN RGB->NDVI (ResNet-9, unpaired)",
        "inference_ms": inference_ms,
        "original_size": f"{orig_w}x{orig_h}",
        "ndvi_size": f"{ndvi.shape[1]}x{ndvi.shape[0]}",
        "colormap_url": f"/api/images/file/{colormap_name}",
        "ndvi_stats": stats,
        "ndvi_classes": stored_stats,
        "source_image_id": source_image_id,
        "location": {
            "latitude": latitude, "longitude": longitude,
            "altitude_m": altitude_m, "gimbal_yaw": gimbal_yaw,
        } if latitude is not None else None,
        "field_id": field_id,
    }
