"""
app/api/orthomosaic.py: orthomosaic GeoTIFFs (PostgreSQL/PostGIS)

    POST   /api/orthomosaic/upload            store the GeoTIFF unchanged, describe it, write a preview PNG
    POST   /api/orthomosaic/upload-plot       RGB (+ NDVI) mosaic -> new field from its bounds, analysis queued
    GET    /api/orthomosaic/                  own mosaics (+ georeferenced NDVI layers of own analyses)
    GET    /api/orthomosaic/{id}/preview      the preview PNG (owner, or admin with an audit row)
    GET    /api/orthomosaic/{id}/file         the GeoTIFF (owner, or admin with an audit row)
    POST   /api/orthomosaic/{id}/clip/{field_id}  queue an analysis of the mosaic masked to a field -> 202
    DELETE /api/orthomosaic/{id}              soft delete

Upload never computes or queues anything; the worker runs analyses (app.processing).
The same file from the same user (sha256) returns the existing mosaic with 200.
kind in the database: 'rgb' | 'ndvi_real'; in JSON mosaic_type stays 'rgb' | 'ndvi'.
"""

from __future__ import annotations

import json
import logging
import math
import os
import uuid
from pathlib import Path

import numpy as np
import rasterio
from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from PIL import Image as PILImage
from pydantic import BaseModel
from rasterio.warp import Resampling, transform_bounds
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.fields import bounds_to_geom, coords_to_geom, field_to_out, geom_to_bounds, get_owned_field
from app.config import get_settings, upload_dir
from app.db import get_db
from app.errors import ApiError
from app.models import Field, NdviAnalysis, OrthoMosaic, User
from app.processing.area import pixel_area_m2
from app.schemas.field import FieldOut
from app.services import storage
from app.services.analyses import queue_analysis
from app.services.audit import audit
from app.services.ratelimit import limiter, user_key
from app.services.sessions import get_current_user

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/orthomosaic", tags=["Orthomosaic"])
PREVIEW_SIDE = 2048


# Moved from app.api.images (M3.5); upload-plot is its only caller.
def reverse_geocode(lat: float, lng: float) -> dict:
    """
    Reverse geocode GPS → Provinsi, Kabupaten, Kecamatan, location name.
    Uses OpenStreetMap Nominatim (free, no API key).
    Returns: {location, provinsi, kabupaten, kecamatan}
    """
    result = {
        "location": None,
        "provinsi": None,
        "kabupaten": None,
        "kecamatan": None,
    }
    try:
        import urllib.request

        url = f"https://nominatim.openstreetmap.org/reverse?lat={lat}&lon={lng}&format=json&zoom=16&addressdetails=1"
        req = urllib.request.Request(url, headers={"User-Agent": "SawahMonitoring/1.0 (development)"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        addr = data.get("address", {})

        # Provinsi
        result["provinsi"] = addr.get("state") or addr.get("region")

        # Kabupaten / Kota
        result["kabupaten"] = (
            addr.get("county") or addr.get("city") or addr.get("city_district") or addr.get("municipality")
        )

        # Kecamatan
        result["kecamatan"] = addr.get("suburb") or addr.get("village") or addr.get("town") or addr.get("neighbourhood")

        # Location name (most specific available)
        result["location"] = (
            addr.get("village")
            or addr.get("suburb")
            or addr.get("neighbourhood")
            or addr.get("hamlet")
            or data.get("display_name", "")[:100]
        )

        log.info("Geocode berhasil")

    except Exception as e:
        log.warning("Geocode gagal: %s", type(e).__name__)

    return result


KIND = {"rgb": "rgb", "ndvi": "ndvi_real"}  # old mosaic_type -> orthomosaics.kind
MOSAIC_TYPE = {v: k for k, v in KIND.items()}
KIND_FORM = {"rgb": "rgb", "ndvi_real": "ndvi_real", "ndvi": "ndvi_real"}  # accepted `kind` values


# ── Schemas ───────────────────────────────────────────────────────────────────


class OrthoMosaicOut(BaseModel):
    id: int
    field_id: int | None
    name: str
    mosaic_type: str
    kind: str | None = None
    preview_url: str | None
    bounds: dict | None
    width: int | None
    height: int | None
    crs_epsg: int | None = None
    pixel_size_m: float | None = None
    nodata_value: float | None = None
    created_at: str


class PlotOut(FieldOut):
    analysis_id: int | None


# ── Helpers ───────────────────────────────────────────────────────────────────


def _preview_url(m: OrthoMosaic) -> str | None:
    return f"/api/orthomosaic/{m.id}/preview" if m.preview_path else None


def _to_out(m: OrthoMosaic) -> OrthoMosaicOut:
    nodata = None if m.nodata_value is None or math.isnan(m.nodata_value) else m.nodata_value
    return OrthoMosaicOut(
        id=m.id,
        field_id=m.field_id,
        name=m.original_filename,
        mosaic_type=MOSAIC_TYPE[m.kind],
        kind=m.kind,
        preview_url=_preview_url(m),
        bounds=geom_to_bounds(m.bounds),
        width=m.width_px,
        height=m.height_px,
        crs_epsg=m.crs_epsg,
        pixel_size_m=None if m.pixel_size_m is None else float(m.pixel_size_m),
        nodata_value=nodata,
        created_at=m.created_at.isoformat(),
    )


def _analysis_to_out(a: NdviAnalysis) -> OrthoMosaicOut:
    """A georeferenced NDVI analysis (single photo or Pen Tool crop) shown as an NDVI layer.
    Its id is the analysis id (the old frontend only keys layers by field_id + type)."""
    return OrthoMosaicOut(
        id=a.id,
        field_id=a.field_id,
        name=f"Analisis NDVI #{a.id}",
        mosaic_type="ndvi",
        preview_url=f"/api/analyses/{a.id}/overlay",
        bounds=geom_to_bounds(a.overlay_bounds),
        width=None,
        height=None,
        created_at=a.created_at.isoformat(),
    )


def _ndvi_colormap(ndvi: np.ndarray, valid: np.ndarray) -> PILImage.Image:
    """Apply RdYlGn colormap to float32 NDVI array → RGBA PIL image."""
    stops = np.array(
        [
            [215, 25, 28],
            [253, 174, 97],
            [255, 255, 191],
            [166, 217, 106],
            [26, 150, 65],
        ],
        dtype=np.float32,
    )
    t = np.clip((ndvi + 1.0) / 2.0, 0, 1)
    t4 = t * 4
    idx = np.clip(np.floor(t4).astype(int), 0, 3)
    frac = (t4 - idx)[..., np.newaxis]
    rgb = (stops[idx] + frac * (stops[np.minimum(idx + 1, 4)] - stops[idx])).astype(np.uint8)
    alpha = np.where(valid, 210, 0).astype(np.uint8)
    rgba = np.concatenate([rgb, alpha[..., np.newaxis]], axis=2)
    return PILImage.fromarray(rgba, "RGBA")


def _norm_band(band: np.ndarray) -> np.ndarray:
    """Stretch band to 0-255 using 2nd/98th percentile, ignoring zeros."""
    valid = band[band > 0]
    if valid.size == 0:
        return np.zeros_like(band, dtype=np.uint8)
    lo, hi = np.percentile(valid, (2, 98))
    return np.clip((band - lo) / max(hi - lo, 1e-6) * 255, 0, 255).astype(np.uint8)


def _write_preview(ds: rasterio.DatasetReader, kind: str, out: Path) -> None:
    """Preview PNG, long side <= PREVIEW_SIDE, read decimated (never the full raster); nodata transparent."""
    scale = min(1.0, PREVIEW_SIDE / max(ds.height, ds.width))
    h, w = max(1, round(ds.height * scale)), max(1, round(ds.width * scale))
    valid = ds.dataset_mask(out_shape=(h, w), resampling=Resampling.nearest) > 0
    if kind == "rgb":
        bands = ds.read([1, 2, 3], out_shape=(3, h, w), resampling=Resampling.nearest).astype(np.float32)
        rgba = np.dstack([_norm_band(b) for b in bands] + [valid.astype(np.uint8) * 255])
        img = PILImage.fromarray(rgba, "RGBA")
    else:
        ndvi = ds.read(1, out_shape=(h, w), resampling=Resampling.nearest).astype(np.float32)
        img = _ndvi_colormap(ndvi, valid & np.isfinite(ndvi))
    img.save(out, "PNG")


def _describe(path: Path, kind: str, preview: Path) -> dict:
    """Read CRS, size, bounds and nodata of a stored GeoTIFF and write its preview. ApiError 422 when unusable."""
    try:
        with rasterio.open(path) as ds:
            if ds.crs is None:
                raise ApiError(
                    422,
                    "File GeoTIFF tidak punya georeferensi (CRS kosong), kemungkinan ini hasil capture "
                    "mentah, bukan orthomosaik yang sudah di-stitch. Lokasinya di peta tidak bisa "
                    "ditentukan.",
                    "no_crs",
                )
            if ds.count < (3 if kind == "rgb" else 1):
                raise ApiError(422, "Jumlah band GeoTIFF tidak sesuai jenis ortomosaik", "invalid_bands")
            west, south, east, north = transform_bounds(ds.crs, "EPSG:4326", *ds.bounds)
            info = {
                "crs_epsg": ds.crs.to_epsg(),
                "width_px": ds.width,
                "height_px": ds.height,
                "pixel_size_m": round(math.sqrt(pixel_area_m2(ds.transform, ds.crs, ds.width, ds.height)), 4),
                "bounds": bounds_to_geom({"west": west, "south": south, "east": east, "north": north}),
                "nodata_value": ds.nodata,
            }
            _write_preview(ds, kind, preview)
            return info
    except ApiError:
        raise
    except Exception:  # rasterio, pyproj or PIL on a corrupt or odd file: the file is the problem, not the server
        log.warning("GeoTIFF tidak dapat dibaca", exc_info=True)
        raise ApiError(422, "File GeoTIFF rusak atau tidak dapat dibaca", "invalid_geotiff") from None


def _existing(db: Session, user_id: int, sha256: str) -> OrthoMosaic | None:
    return db.scalars(select(OrthoMosaic).where(OrthoMosaic.owner_id == user_id, OrthoMosaic.sha256 == sha256)).first()


async def store_ortho(
    db: Session, user: User, file: UploadFile, kind: str, field_id: int | None = None
) -> tuple[OrthoMosaic, bool]:
    """Store one GeoTIFF for `user` (flushed, the caller commits); returns (mosaic, created). A duplicate (same
    sha256) returns the existing row, restored if it was soft-deleted, with created=False.
    No unique index on (owner_id, sha256) exists, so there is no race to catch: a plain lookup decides."""
    stored = await storage.save_upload(file, "ortho", ".tif", get_settings().max_geotiff_mb * 1024 * 1024, {"tiff"})
    if existing := _existing(db, user.id, stored.sha256):
        storage.remove_quietly(stored.rel_path)
        if existing.kind != kind:
            raise ApiError(409, "File ini sudah diunggah sebagai jenis lain.", "kind_mismatch")
        existing.deleted_at = None
        db.flush()
        return existing, False
    preview_rel = f"ortho/ortho_{uuid.uuid4().hex}_preview.png"
    try:
        info = await run_in_threadpool(
            _describe, storage.resolve(stored.rel_path), kind, upload_dir("ortho") / os.path.basename(preview_rel)
        )
        row = OrthoMosaic(
            owner_id=user.id,
            field_id=field_id,
            kind=kind,
            storage_path=stored.rel_path,
            preview_path=preview_rel,
            original_filename=os.path.basename((file.filename or "mosaic.tif").replace("\\", "/")),
            size_bytes=stored.size_bytes,
            sha256=stored.sha256,
            **info,
        )
        db.add(row)
        db.flush()
    except BaseException:
        storage.remove_quietly(stored.rel_path)
        (upload_dir("ortho") / os.path.basename(preview_rel)).unlink(missing_ok=True)
        raise
    log.info("Ortomosaik diunggah id=%s kind=%s epsg=%s", row.id, kind, row.crs_epsg)
    return row, True


def _mosaic_for(db: Session, mosaic_id: int, user: User, request: Request, write: bool = False) -> OrthoMosaic:
    """Live mosaic the user may see; an admin reading someone else's leaves an audit row, never writes."""
    m = db.get(OrthoMosaic, mosaic_id)
    if not m or m.deleted_at is not None:
        raise ApiError(404, "Ortomosaik tidak ditemukan", "not_found")
    if m.owner_id != user.id:
        if user.role != "admin":  # same answer as a missing row: no existence oracle
            raise ApiError(404, "Ortomosaik tidak ditemukan", "not_found")
        if write:
            raise ApiError(403, "Akses ditolak", "forbidden")
        audit(db, "admin_view", actor_id=user.id, entity="orthomosaic", entity_id=m.id, request=request)
        db.commit()
    return m


def _drop(row: OrthoMosaic) -> None:
    storage.remove_quietly(row.storage_path)
    storage.remove_quietly(row.preview_path)


# ── Endpoints ─────────────────────────────────────────────────────────────────


@router.get("/", response_model=list[OrthoMosaicOut])
def list_mosaics(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    rows = db.scalars(
        select(OrthoMosaic)
        .where(OrthoMosaic.owner_id == current_user.id, OrthoMosaic.deleted_at.is_(None))
        .order_by(OrthoMosaic.created_at.desc())
    )
    layers = db.scalars(
        select(NdviAnalysis)
        .join(Field, Field.id == NdviAnalysis.field_id)
        .where(
            NdviAnalysis.requested_by == current_user.id,
            Field.deleted_at.is_(None),
            NdviAnalysis.overlay_png_path.is_not(None),
            NdviAnalysis.overlay_bounds.is_not(None),
        )
        .order_by(NdviAnalysis.created_at.desc())
    )
    return [_to_out(r) for r in rows] + [_analysis_to_out(a) for a in layers]


def _kind(value: str) -> str:
    if value not in KIND_FORM:
        raise ApiError(422, "Jenis ortomosaik harus rgb atau ndvi_real", "invalid_kind")
    return KIND_FORM[value]


@router.post("/upload", response_model=OrthoMosaicOut, status_code=status.HTTP_201_CREATED)
@limiter.shared_limit("30/hour", scope="uploads", key_func=user_key)
async def upload_mosaic(
    request: Request,
    response: Response,
    file: UploadFile = File(...),
    kind: str = Form(...),  # 'rgb' | 'ndvi_real'
    field_id: int | None = Form(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Simpan GeoTIFF apa adanya dan baca isinya; analisis tidak diantrekan."""
    kind = _kind(kind)
    if field_id is not None:
        get_owned_field(db, field_id, current_user, write=True)
    created = False
    try:
        row, created = await store_ortho(db, current_user, file, kind, field_id)
        db.commit()
    except BaseException:
        db.rollback()
        if created:
            _drop(row)
        raise
    if not created:
        response.status_code = status.HTTP_200_OK
    return _to_out(row)


@router.post("/upload-plot", response_model=PlotOut, status_code=status.HTTP_201_CREATED)
@limiter.shared_limit("30/hour", scope="uploads", key_func=user_key)
async def upload_plot(
    request: Request,
    response: Response,
    name: str = Form(...),
    farmer: str | None = Form(None),
    rgb_file: UploadFile = File(...),
    ndvi_file: UploadFile | None = File(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """One call: store the RGB (+ optional NDVI) mosaic, create the field from the RGB bounds and queue the
    NDVI analysis of that field (analysis_id; null without an NDVI file). Nothing is computed here.
    On any failure the files stored by this call are removed and the transaction is rolled back."""
    created: list[OrthoMosaic] = []
    try:
        rgb, new = await store_ortho(db, current_user, rgb_file, "rgb")
        created += [rgb] if new else []
        b = geom_to_bounds(rgb.bounds)
        coords = [[b["north"], b["west"]], [b["north"], b["east"]], [b["south"], b["east"]], [b["south"], b["west"]]]
        geo = await run_in_threadpool(reverse_geocode, (b["north"] + b["south"]) / 2, (b["east"] + b["west"]) / 2)
        field = Field(
            owner_id=current_user.id,
            name=name,
            color="#888888",
            farmer_name=farmer or None,
            location_label=geo.get("location"),
            province=geo.get("provinsi"),
            regency=geo.get("kabupaten"),
            district=geo.get("kecamatan"),
            boundary=coords_to_geom(coords),
            import_source="manual",
        )
        db.add(field)
        db.flush()
        if new:
            rgb.field_id = field.id
        analysis = None
        if ndvi_file is not None:
            ndvi, new = await store_ortho(db, current_user, ndvi_file, "ndvi_real", field.id)
            created += [ndvi] if new else []
            analysis = queue_analysis(db, current_user, ortho=ndvi, ndvi_source="real_multispectral", field_id=field.id)
        db.commit()
        db.refresh(field)
        return PlotOut(**field_to_out(field, db).model_dump(), analysis_id=analysis.id if analysis else None)
    except BaseException:
        db.rollback()
        for row in created:
            _drop(row)
        raise


@router.get("/{mosaic_id}/file")
def get_mosaic_file(
    mosaic_id: int, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Berkas GeoTIFF asli."""
    m = _mosaic_for(db, mosaic_id, current_user, request)
    return FileResponse(storage.resolve(m.storage_path), media_type="image/tiff", filename=m.original_filename)


@router.get("/{mosaic_id}/preview")
def get_mosaic_preview(
    mosaic_id: int, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Pratinjau PNG ortomosaik."""
    m = _mosaic_for(db, mosaic_id, current_user, request)
    if not m.preview_path:
        raise ApiError(404, "Pratinjau tidak ditemukan", "not_found")
    return FileResponse(storage.resolve(m.preview_path), media_type="image/png")


@router.post("/{mosaic_id}/clip/{field_id}", status_code=status.HTTP_202_ACCEPTED)
def clip_to_field(
    mosaic_id: int,
    field_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Antrekan analisis ortomosaik yang dipotong ke batas petak (piksel di luar petak tidak dihitung)."""
    mosaic = _mosaic_for(db, mosaic_id, current_user, request, write=True)
    source = "real_multispectral" if mosaic.kind == "ndvi_real" else "synthetic_pix2pix"
    a = queue_analysis(db, current_user, ortho=mosaic, ndvi_source=source, field_id=field_id)
    db.commit()
    return {"id": a.id, "status": a.status}


@router.delete("/{mosaic_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_mosaic(
    mosaic_id: int,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Soft delete: analyses may still reference the mosaic, so its files stay on disk."""
    _mosaic_for(db, mosaic_id, current_user, request, write=True).deleted_at = func.now()
    db.commit()
