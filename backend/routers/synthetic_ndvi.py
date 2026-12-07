"""Synthetic RGB-to-NDVI analysis, GSD calculation, and drift endpoints."""

from __future__ import annotations

import io
import json
import os
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Optional

import numpy as np
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from PIL import Image
from sqlalchemy.orm import Session

from routers.auth import get_current_user
from database import get_db
from drift_detection import compute_ndvi_drift
from models import Field, Image as ImageRecord, User
from routers.fields import calc_area_ha

if TYPE_CHECKING:
    from ndvi_inference import Pix2PixNDVI

# This resolves to the exact backend/uploads directory used by routers/images.py.
BACKEND_DIR = Path(__file__).resolve().parents[1]
UPLOAD_DIR = Path(os.getenv("UPLOAD_DIR", str(BACKEND_DIR / "uploads")))
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
SNAPSHOT_DIR = Path(os.getenv("SNAPSHOT_DIR", str(BACKEND_DIR / "ndvi_snapshots")))
SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
def _default_checkpoint() -> Path:
    """best_G.pth (epoch 40, val_mae 0.123) is a properly converged run.
    best_model.pth turned out to be an epoch-6 checkpoint whose generator
    had collapsed to an almost-constant high output regardless of input
    (verified: solid black/white/red/green/noise images all predicted
    NDVI 0.6-0.95, i.e. always "Sangat Sehat") - kept only as a fallback."""
    checkpoints_dir = BACKEND_DIR / "checkpoints"
    preferred = checkpoints_dir / "best_G.pth"
    return preferred if preferred.exists() else checkpoints_dir / "best_model.pth"


CHECKPOINT_PATH = Path(os.getenv("PIX2PIX_CHECKPOINT", str(_default_checkpoint())))

_model: Optional["Pix2PixNDVI"] = None


def _get_model() -> Pix2PixNDVI:
    global _model
    if _model is None:
        if not CHECKPOINT_PATH.exists():
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(f"Model checkpoint not found at '{CHECKPOINT_PATH}'. Download best_model.pth "
                        "from Kaggle training output and place it at backend/checkpoints/best_model.pth"),
            )
        from ndvi_inference import Pix2PixNDVI
        _model = Pix2PixNDVI(CHECKPOINT_PATH, device="cpu", smooth_sigma=2.0)
    return _model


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
        source_image = db.query(ImageRecord).filter(ImageRecord.id == source_image_id).first()
        if source_image is None:
            raise HTTPException(status_code=404, detail="RGB source image not found.")
        if current_user.role != "admin" and source_image.user_id != current_user.id:
            raise HTTPException(status_code=403, detail="Access denied for this RGB image.")
        if field_id is not None and source_image.field_id not in (None, field_id):
            raise HTTPException(status_code=400, detail="field_id does not match the RGB source image.")
        if field_id is None:
            field_id = source_image.field_id
    elif rgb_file is None:
        raise HTTPException(status_code=422, detail="Provide rgb_file or source_image_id.")

    field_record: Optional[Field] = None
    if field_id is not None:
        field_record = db.query(Field).filter(Field.id == field_id).first()
        if field_record is None:
            raise HTTPException(status_code=404, detail=f"Field {field_id} not found.")
        if current_user.role != "admin" and field_record.user_id != current_user.id:
            raise HTTPException(status_code=403, detail="Access denied for this field.")

    allowed = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
    input_name = source_image.original_filename if source_image else (rgb_file.filename or "")
    suffix = Path(input_name).suffix.lower()
    if suffix not in allowed:
        raise HTTPException(status_code=400, detail=f"Unsupported file type '{suffix}'. Allowed: {allowed}")
    if source_image:
        source_path = Path(source_image.file_path)
        if not source_path.is_file():
            raise HTTPException(status_code=404, detail="RGB source file is missing from storage.")
        if source_path.stat().st_size > 200 * 1024 * 1024:
            raise HTTPException(status_code=413, detail="File exceeds 200 MB limit.")

        # This machine's CPU-only inference takes 20-90s per image (2 logical
        # cores). If this exact image was already run through this model
        # before, its colormap + stats are still sitting on disk from that
        # run — reuse them instead of paying for another forward pass.
        if not full_res:
            stem = Path(source_image.stored_filename).stem
            cached_colormap = UPLOAD_DIR / f"{stem}_ndvi.png"
            cached_stats = UPLOAD_DIR / f"{stem}_ndvi_stats.json"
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
                if field_record and stats["mean"] is not None:
                    field_record.avg_ndvi = stats["mean"]
                    field_record.damage_percent = stored_stats.get("non_veg")
                    field_record.yield_per_ha = max(1.0, round(stats["mean"] * 8.5, 1))
                    field_record.ndvi_class_json = json.dumps({
                        key: {"pct": stored_stats.get(key), "ha": stored_stats.get(f"{key}_ha")}
                        for key in ("non_veg", "sparse", "moderate", "dense")
                    })
                    db.commit()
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
    colormap_name = (f"{Path(source_image.stored_filename).stem}_ndvi.png"
                     if source_image else f"{uid}_synthetic_ndvi.png")
    Image.fromarray(_ndvi_to_rgba(ndvi), "RGBA").save(UPLOAD_DIR / colormap_name)
    stats = _classify_ndvi(ndvi)
    area_ha = None
    if field_record and field_record.coords_json:
        try:
            area_ha = calc_area_ha(json.loads(field_record.coords_json))
        except (TypeError, ValueError, json.JSONDecodeError):
            area_ha = None
    stored_stats = _stored_classification(stats, area_ha)

    if source_image:
        stats_name = f"{Path(source_image.stored_filename).stem}_ndvi_stats.json"
        with (UPLOAD_DIR / stats_name).open("w", encoding="utf-8") as stats_file:
            json.dump(stored_stats, stats_file)

    if field_record:
        field_record.avg_ndvi = stats["mean"]
        field_record.damage_percent = stored_stats["non_veg"]
        field_record.yield_per_ha = max(1.0, round(stats["mean"] * 8.5, 1))
        field_record.ndvi_class_json = json.dumps({
            key: {"pct": stored_stats[key], "ha": stored_stats.get(f"{key}_ha")}
            for key in ("non_veg", "sparse", "moderate", "dense")
        })
        db.commit()
    gsd_info: dict = {}
    if altitude_m is not None and altitude_m > 0:
        gsd_cm = _compute_gsd(altitude_m, image_width_px=orig_w)
        h, w = ndvi.shape
        gsd_info = {"gsd_cm_per_px": gsd_cm, "coverage_width_m": round(gsd_cm * orig_w / 100, 2),
                    "coverage_height_m": round(gsd_cm * orig_h / 100, 2), "ndvi_resolution": f"{w}x{h} px",
                    "note": ("Full-resolution inference." if full_res else
                             "Full-frame synthetic NDVI preview." if source_image else
                             "Standard 256x256 centre-crop inference.")}
    drift_result: dict = {}
    if field_id is not None:
        snapshot_name = f"field{field_id}_{int(time.time())}_{uid}.npy"
        np.save(SNAPSHOT_DIR / snapshot_name, ndvi)
        previous = sorted(SNAPSHOT_DIR.glob(f"field{field_id}_*.npy"), key=lambda path: path.stat().st_mtime)
        if len(previous) >= 2:
            drift_result = compute_ndvi_drift(np.load(previous[-2]), ndvi)
            drift_result["compared_to"] = previous[-2].name
    return {"status": "success", "model": "Pix2Pix RGB->NDVI (synthetic)", "inference_ms": inference_ms,
            "original_size": f"{orig_w}x{orig_h}", "ndvi_size": f"{ndvi.shape[1]}x{ndvi.shape[0]}",
            "colormap_url": f"/api/images/file/{colormap_name}", "ndvi_stats": stats,
            "ndvi_classes": stored_stats, "source_image_id": source_image_id,
            "gsd": gsd_info or None,
            "location": {"latitude": latitude, "longitude": longitude, "altitude_m": altitude_m, "gimbal_yaw": gimbal_yaw} if latitude is not None else None,
            "drift": drift_result or None, "field_id": field_id}


@router.get("/drift/{field_id}")
def get_drift(field_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Compare the two most recent synthetic NDVI snapshots for a field."""
    field = db.query(Field).filter(Field.id == field_id).first()
    if field is None:
        raise HTTPException(status_code=404, detail=f"Field {field_id} not found.")
    if current_user.role != "admin" and field.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied for this field.")
    snapshots = sorted(SNAPSHOT_DIR.glob(f"field{field_id}_*.npy"), key=lambda path: path.stat().st_mtime)
    if len(snapshots) < 2:
        raise HTTPException(status_code=404, detail=(f"Field {field_id} needs at least 2 synthetic NDVI snapshots. "
                                                     f"Found: {len(snapshots)}. Call /analyze with field_id={field_id} first."))
    return {"field_id": field_id, "snapshot_before": snapshots[-2].name, "snapshot_after": snapshots[-1].name,
            **compute_ndvi_drift(np.load(snapshots[-2]), np.load(snapshots[-1]))}


@router.delete("/snapshots/{field_id}")
def clear_snapshots(field_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """Delete all synthetic NDVI snapshots for a field (testing utility)."""
    field = db.query(Field).filter(Field.id == field_id).first()
    if field is None:
        raise HTTPException(status_code=404, detail=f"Field {field_id} not found.")
    if current_user.role != "admin" and field.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Access denied for this field.")
    files = list(SNAPSHOT_DIR.glob(f"field{field_id}_*.npy"))
    for file_path in files:
        file_path.unlink()
    return {"deleted": len(files), "field_id": field_id}
