"""
app/api/orthomosaic.py: orthomosaic GeoTIFFs (PostgreSQL/PostGIS)

    POST   /api/orthomosaic/upload            store the GeoTIFF unchanged, describe it, write a preview PNG
    POST   /api/orthomosaic/upload-plot       RGB (+ NDVI) mosaic -> new field from its bounds, analysis queued
    GET    /api/orthomosaic/                  own mosaics (+ georeferenced NDVI layers of own analyses)
    GET    /api/orthomosaic/file/{filename}   legacy preview serving (until M5)
    GET    /api/orthomosaic/{id}/file         the GeoTIFF (owner, or admin with an audit row)
    POST   /api/orthomosaic/{id}/clip/{field_id}  queue an analysis of the mosaic masked to a field -> 202
    DELETE /api/orthomosaic/{id}              soft delete

Upload never computes or queues anything; the worker runs analyses (app.processing).
The same file from the same user (sha256) returns the existing mosaic with 200.
kind in the database: 'rgb' | 'ndvi_real'; in JSON mosaic_type stays 'rgb' | 'ndvi'.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import os
import re
import uuid
from pathlib import Path

import numpy as np
import rasterio
from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, Response, UploadFile, status
from fastapi.responses import FileResponse
from starlette.concurrency import run_in_threadpool
from PIL import Image as PILImage
from pydantic import BaseModel
from rasterio.warp import Resampling, transform_bounds
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.fields import (bounds_to_geom, coords_to_geom, field_to_out, geom_to_bounds,
                            get_owned_field)
from app.api.images import stored_file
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
        url = (
            f"https://nominatim.openstreetmap.org/reverse?"
            f"lat={lat}&lon={lng}&format=json&zoom=16&addressdetails=1"
        )
        req = urllib.request.Request(url, headers={
            "User-Agent": "SawahMonitoring/1.0 (development)"
        })
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        addr = data.get("address", {})

        # Provinsi
        result["provinsi"] = addr.get("state") or addr.get("region")

        # Kabupaten / Kota
        result["kabupaten"] = (
            addr.get("county") or addr.get("city") or
            addr.get("city_district") or addr.get("municipality")
        )

        # Kecamatan
        result["kecamatan"] = (
            addr.get("suburb") or addr.get("village") or
            addr.get("town") or addr.get("neighbourhood")
        )

        # Location name (most specific available)
        result["location"] = (
            addr.get("village") or addr.get("suburb") or
            addr.get("neighbourhood") or addr.get("hamlet") or
            data.get("display_name", "")[:100]
        )

        log.info("Geocode berhasil")

    except Exception as e:
        log.warning("Geocode gagal: %s", type(e).__name__)

    return result


KIND = {"rgb": "rgb", "ndvi": "ndvi_real"}           # old mosaic_type -> orthomosaics.kind
MOSAIC_TYPE = {v: k for k, v in KIND.items()}
KIND_FORM = {"rgb": "rgb", "ndvi_real": "ndvi_real", "ndvi": "ndvi_real"}  # accepted `kind` values
# Names written into upload_dir("ortho") by the old code and by previews: ortho_<uuid>_preview.png.
ORTHO_FILE_RE = re.compile(r"ortho_[0-9a-f]{32}(_preview\.png|\.[A-Za-z0-9]{1,5})")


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

def _preview_url(path: str | None) -> str | None:
    return f"/api/orthomosaic/file/{os.path.basename(path)}" if path else None


def _to_out(m: OrthoMosaic) -> OrthoMosaicOut:
    nodata = None if m.nodata_value is None or math.isnan(m.nodata_value) else m.nodata_value
    return OrthoMosaicOut(
        id=m.id, field_id=m.field_id, name=m.original_filename, mosaic_type=MOSAIC_TYPE[m.kind], kind=m.kind,
        preview_url=_preview_url(m.preview_path), bounds=geom_to_bounds(m.bounds), width=m.width_px,
        height=m.height_px, crs_epsg=m.crs_epsg, pixel_size_m=None if m.pixel_size_m is None else float(m.pixel_size_m),
        nodata_value=nodata, created_at=m.created_at.isoformat())


def _analysis_to_out(a: NdviAnalysis) -> OrthoMosaicOut:
    """A georeferenced NDVI analysis (single photo or Pen Tool crop) shown as an NDVI layer.
    Its id is the analysis id (the old frontend only keys layers by field_id + type)."""
    return OrthoMosaicOut(
        id=a.id, field_id=a.field_id, name=f"Analisis NDVI #{a.id}", mosaic_type="ndvi",
        preview_url=(f"/api/analyses/{a.id}/overlay" if a.overlay_png_path.startswith("analyses/")
                     else _preview_url(a.overlay_png_path)),
        bounds=geom_to_bounds(a.overlay_bounds), width=None, height=None, created_at=a.created_at.isoformat(),
    )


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
                raise ApiError(422, "File GeoTIFF tidak punya georeferensi (CRS kosong), kemungkinan ini hasil capture "
                                    "mentah, bukan orthomosaik yang sudah di-stitch. Lokasinya di peta tidak bisa "
                                    "ditentukan.", "no_crs")
            if ds.count < (3 if kind == "rgb" else 1):
                raise ApiError(422, "Jumlah band GeoTIFF tidak sesuai jenis ortomosaik", "invalid_bands")
            west, south, east, north = transform_bounds(ds.crs, "EPSG:4326", *ds.bounds)
            info = {"crs_epsg": ds.crs.to_epsg(), "width_px": ds.width, "height_px": ds.height,
                    "pixel_size_m": round(math.sqrt(pixel_area_m2(ds.transform, ds.crs, ds.width, ds.height)), 4),
                    "bounds": bounds_to_geom({"west": west, "south": south, "east": east, "north": north}),
                    "nodata_value": ds.nodata}
            _write_preview(ds, kind, preview)
            return info
    except ApiError:
        raise
    except Exception:  # rasterio, pyproj or PIL on a corrupt or odd file: the file is the problem, not the server
        log.warning("GeoTIFF tidak dapat dibaca", exc_info=True)
        raise ApiError(422, "File GeoTIFF rusak atau tidak dapat dibaca", "invalid_geotiff") from None


def _existing(db: Session, user_id: int, sha256: str) -> OrthoMosaic | None:
    return db.scalars(select(OrthoMosaic).where(OrthoMosaic.owner_id == user_id, OrthoMosaic.sha256 == sha256)).first()


async def store_ortho(db: Session, user: User, file: UploadFile, kind: str,
                      field_id: int | None = None) -> tuple[OrthoMosaic, bool]:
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
        info = await run_in_threadpool(_describe, storage.resolve(stored.rel_path), kind,
                                       upload_dir("ortho") / os.path.basename(preview_rel))
        row = OrthoMosaic(
            owner_id=user.id, field_id=field_id, kind=kind, storage_path=stored.rel_path, preview_path=preview_rel,
            original_filename=os.path.basename((file.filename or "mosaic.tif").replace("\\", "/")),
            size_bytes=stored.size_bytes, sha256=stored.sha256, **info)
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
        if write or user.role != "admin":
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
        .where(NdviAnalysis.requested_by == current_user.id, Field.deleted_at.is_(None),
               NdviAnalysis.overlay_png_path.is_not(None), NdviAnalysis.overlay_bounds.is_not(None))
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
    kind: str = Form(...),                 # 'rgb' | 'ndvi_real'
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
            owner_id=current_user.id, name=name, color="#888888", farmer_name=farmer or None,
            location_label=geo.get("location"), province=geo.get("provinsi"), regency=geo.get("kabupaten"),
            district=geo.get("kecamatan"), boundary=coords_to_geom(coords), import_source="manual")
        db.add(field)
        db.flush()
        if new:
            rgb.field_id = field.id
        analysis = None
        if ndvi_file is not None:
            ndvi, new = await store_ortho(db, current_user, ndvi_file, "ndvi_real", field.id)
            created += [ndvi] if new else []
            analysis = queue_analysis(db, current_user, ortho=ndvi, ndvi_source="real_multispectral",
                                      field_id=field.id)
        db.commit()
        db.refresh(field)
        return PlotOut(**field_to_out(field, db).model_dump(), analysis_id=analysis.id if analysis else None)
    except BaseException:
        db.rollback()
        for row in created:
            _drop(row)
        raise


@router.get("/file/{filename}")
def serve_file(
    filename: str,
    current_user: User = Depends(get_current_user),
):
    return FileResponse(stored_file(upload_dir("ortho"), filename, ORTHO_FILE_RE))


@router.get("/{mosaic_id}/file")
def get_mosaic_file(mosaic_id: int, request: Request, current_user: User = Depends(get_current_user),
                    db: Session = Depends(get_db)):
    """Berkas GeoTIFF asli."""
    m = _mosaic_for(db, mosaic_id, current_user, request)
    return FileResponse(storage.resolve(m.storage_path), media_type="image/tiff", filename=m.original_filename)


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


# ── Legacy: used only by app/api/subplots.py (Pen Tool) until it moves onto the pipeline ─────────────────

def _new_mosaic(user_id: int, field_id: int | None, mosaic_type: str, original_filename: str,
                processed: dict) -> OrthoMosaic:
    """OrthoMosaic row for a GeoTIFF already written by _process_tif / crop_tif_to_polygon."""
    with open(processed["tif_path"], "rb") as f:
        data = f.read()
    return OrthoMosaic(
        owner_id=user_id, field_id=field_id, kind=KIND[mosaic_type],
        storage_path=processed["stored_name"], preview_path=processed["preview_name"],
        original_filename=original_filename, size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(), width_px=processed["width"],
        height_px=processed["height"], bounds=bounds_to_geom(processed["bounds"]),
    )


def _ndvi_colormap(ndvi: np.ndarray, valid: np.ndarray) -> PILImage.Image:
    """Apply RdYlGn colormap to float32 NDVI array → RGBA PIL image."""
    stops = np.array([
        [215, 25,  28],
        [253, 174, 97],
        [255, 255, 191],
        [166, 217, 106],
        [26,  150, 65],
    ], dtype=np.float32)
    t   = np.clip((ndvi + 1.0) / 2.0, 0, 1)
    t4  = t * 4
    idx = np.clip(np.floor(t4).astype(int), 0, 3)
    frac = (t4 - idx)[..., np.newaxis]
    rgb  = (stops[idx] + frac * (stops[np.minimum(idx + 1, 4)] - stops[idx])).astype(np.uint8)
    alpha = np.where(valid, 210, 0).astype(np.uint8)
    rgba  = np.concatenate([rgb, alpha[..., np.newaxis]], axis=2)
    return PILImage.fromarray(rgba, "RGBA")


def _true_bounds_from_transform(transform, width: int, height: int) -> dict:
    """Correct axis-aligned bounding box for a raster transform, including
    ROTATED ones. rasterio.transform.array_bounds only checks 2 diagonal
    corners (0,0) and (width,height) — correct for north-up rasters, but
    silently wrong for a rotated transform, where the true bounding box
    depends on all 4 corners (e.g. for a rotated rectangle, the top-right
    pixel corner isn't necessarily the raster's northernmost/easternmost
    point)."""
    corners = [transform * (0, 0), transform * (width, 0), transform * (0, height), transform * (width, height)]
    xs = [c[0] for c in corners]
    ys = [c[1] for c in corners]
    return {"west": min(xs), "east": max(xs), "south": min(ys), "north": max(ys)}


def _reproject_to_north_up(arr: np.ndarray, transform, bounds: dict):
    """Resample a raster array onto a standard north-up (axis-aligned) grid.

    Leaflet's L.imageOverlay can only place an image on an axis-aligned
    rectangle — it has no way to rotate it. A raster whose transform has
    rotation (e.g. a single-capture NDVI georeferenced from a rotated drone
    footprint, or a Pen Tool crop taken from one) would otherwise be
    displayed "stretched" into its bounding box: the pixel grid is shown
    as-is inside a rectangle that doesn't match its true orientation,
    producing a visibly warped/misaligned preview.

    This reprojects the SAME real data onto a true north-up grid at roughly
    the source's own resolution, so the preview thumbnail shows the content
    correctly oriented with transparent padding outside the real footprint,
    instead of a distorted stretch. Only affects the PREVIEW PNG — the
    stored GeoTIFF keeps its true (possibly rotated) transform, since
    rasterio's mask/crop operations handle rotated transforms correctly and
    don't need this correction.

    Returns (north_up_arr, north_up_transform). No-op (returns inputs
    unchanged) if the transform is already north-up (no rotation/shear).
    """
    from rasterio import Affine

    if transform.b == 0 and transform.d == 0:
        return arr, transform  # already axis-aligned, nothing to fix

    from rasterio.warp import reproject, Resampling

    west, south, east, north = bounds["west"], bounds["south"], bounds["east"], bounds["north"]
    px_size = math.hypot(transform.a, transform.d) or math.hypot(transform.b, transform.e)
    if not px_size:
        return arr, transform
    dst_w = max(1, int(round((east - west) / px_size)))
    dst_h = max(1, int(round((north - south) / px_size)))
    dst_transform = Affine((east - west) / dst_w, 0, west, 0, -(north - south) / dst_h, north)

    dst_arr = np.full((dst_h, dst_w), np.nan, dtype=np.float32)
    reproject(
        source=arr, destination=dst_arr,
        src_transform=transform, src_crs="EPSG:4326",
        dst_transform=dst_transform, dst_crs="EPSG:4326",
        resampling=Resampling.nearest, src_nodata=np.nan, dst_nodata=np.nan,
    )
    return dst_arr, dst_transform


def _calc_area_ha(coords: list) -> float:
    R, n, area = 6_371_000, len(coords), 0.0
    if n < 3:
        return 0.0
    for i in range(n):
        j = (i + 1) % n
        lat1 = coords[i][0] * math.pi / 180
        lat2 = coords[j][0] * math.pi / 180
        dLng = (coords[j][1] - coords[i][1]) * math.pi / 180
        area += dLng * (2 + math.sin(lat1) + math.sin(lat2))
    return round(abs(area * R * R / 2) / 10_000, 6)


def _norm_band(band: np.ndarray) -> np.ndarray:
    """Stretch band to 0-255 using 2nd/98th percentile, ignoring zeros."""
    valid = band[band > 0]
    if valid.size == 0:
        return np.zeros_like(band, dtype=np.uint8)
    lo, hi = np.percentile(valid, (2, 98))
    return np.clip((band - lo) / max(hi - lo, 1e-6) * 255, 0, 255).astype(np.uint8)


def _find_damage_hotspots(ndvi_arr: np.ndarray, valid_mask: np.ndarray, transform, min_cluster_px: int = 9) -> list[dict]:
    """Real connected-component analysis (scipy.ndimage.label, 8-connectivity)
    on 'Rusak' pixels (NDVI <= 0.00) — not simulated. Finds actual contiguous
    damaged regions in the raster and returns each as a small geographic
    bounding box (for map markers), sized to the real cluster extent.

    Clusters smaller than min_cluster_px are dropped — single stray pixels
    are almost always sensor noise, not a meaningful damaged patch.
    Capped at the 200 largest clusters so a pathological all-damaged raster
    can't blow up the response.
    """
    from scipy import ndimage

    rusak_mask = valid_mask & (ndvi_arr <= 0.0)
    if not rusak_mask.any():
        return []

    structure = np.ones((3, 3), dtype=int)  # 8-connectivity (diagonals count as touching)
    labeled, num_clusters = ndimage.label(rusak_mask, structure=structure)
    if num_clusters == 0:
        return []

    # Bounding box per label in one vectorized pass (find_objects), rather
    # than a Python loop doing np.where per cluster — matters on rasters
    # with thousands of small damaged patches.
    slices = ndimage.find_objects(labeled)
    counts = np.bincount(labeled.ravel())

    hotspots = []
    for label_idx, sl in enumerate(slices, start=1):
        if sl is None:
            continue
        pixel_count = int(counts[label_idx])
        if pixel_count < min_cluster_px:
            continue
        row_slice, col_slice = sl
        row_min, row_max = row_slice.start, row_slice.stop  # stop is exclusive already
        col_min, col_max = col_slice.start, col_slice.stop

        x1, y1 = transform * (col_min, row_min)
        x2, y2 = transform * (col_max, row_max)
        hotspots.append({
            "west":  min(x1, x2), "east":  max(x1, x2),
            "south": min(y1, y2), "north": max(y1, y2),
            "pixel_count": pixel_count,
        })

    hotspots.sort(key=lambda h: h["pixel_count"], reverse=True)
    return hotspots[:200]


def _classify_ndvi_pixels(ndvi_arr: np.ndarray, valid_mask: np.ndarray, transform, field_area_ha: float) -> dict:
    """Single source of truth for the NDVI Klasifikasi thresholds — used by
    both _clip_ndvi_stats and crop_tif_to_polygon so the boundary rules can
    never drift out of sync between the two call sites.

    Classes (boundary is on the LOWER side excluded, upper side included):
        x <= 0.00        → non_veg  "Rusak / Tidak Ada Vegetasi"
        0.00 < x <= 0.33 → sparse   "Kurang Sehat"
        0.33 < x <= 0.66 → moderate "Sehat"
        0.66 < x         → dense    "Sangat Sehat"
    """
    valid_px = ndvi_arr[valid_mask]
    total = valid_px.size
    def pct(mask): return round(float(np.sum(mask) / total * 100), 4)

    non_veg  = pct(valid_px <= 0.0)
    sparse   = pct((valid_px > 0.0)  & (valid_px <= 0.33))
    moderate = pct((valid_px > 0.33) & (valid_px <= 0.66))
    dense    = pct(valid_px > 0.66)

    try:
        hotspots = _find_damage_hotspots(ndvi_arr, valid_mask, transform)
    except ImportError:
        hotspots = []  # scipy unavailable — degrade gracefully, don't crash the request

    return {
        "non_veg":        non_veg,
        "sparse":         sparse,
        "moderate":       moderate,
        "dense":          dense,
        "total_px":       total,
        "avg_ndvi":       round(float(np.mean(valid_px)),  4),
        "min_ndvi":       round(float(np.min(valid_px)),   4),
        "max_ndvi":       round(float(np.max(valid_px)),   4),
        "field_area_ha":  field_area_ha,
        "non_veg_ha":     round(non_veg  / 100 * field_area_ha, 6),
        "sparse_ha":      round(sparse   / 100 * field_area_ha, 6),
        "moderate_ha":    round(moderate / 100 * field_area_ha, 6),
        "dense_ha":       round(dense    / 100 * field_area_ha, 6),
        "damage_hotspots": hotspots,
    }


def crop_tif_to_polygon(tif_path: str, coords: list, mosaic_type: str) -> dict:
    """Crop a source orthomosaic GeoTIFF to an arbitrary hand-drawn polygon
    (Pen Tool), saving BOTH a real cropped GeoTIFF and its preview PNG to
    disk — used so a masked-out plot gets its own independent, viewable
    imagery instead of just numeric stats.

    Returns the same shape as _process_tif (stored_name/preview_name/
    tif_path/preview_path/bounds/width/height), plus 'ndvi_stats' when
    mosaic_type == 'ndvi' (computed from this exact crop — no re-read).
    Raises HTTPException on failure; caller is responsible for deleting any
    partially-written files if it aborts afterward.
    """
    import rasterio
    from rasterio.mask import mask as rio_mask
    from shapely.geometry import Polygon, mapping

    if not os.path.exists(tif_path):
        raise HTTPException(404, "TIF sumber tidak ditemukan di server")

    poly = Polygon([(c[1], c[0]) for c in coords])
    if not poly.is_valid:
        poly = poly.buffer(0)

    nodata_val = np.nan if mosaic_type == "ndvi" else 0

    with rasterio.open(tif_path) as src:
        profile = src.profile.copy()
        try:
            out_arr, out_transform = rio_mask(src, [mapping(poly)], crop=True, nodata=nodata_val)
        except Exception as exc:
            if "do not overlap" in str(exc).lower():
                raise HTTPException(
                    422,
                    "Area yang digambar berada di luar cakupan ortomosaik, "
                    "pastikan menggambar tepat di atas citra yang sudah di-upload."
                )
            raise HTTPException(500, f"Crop gagal: {exc}")

        out_h, out_w = out_arr.shape[1], out_arr.shape[2]
        bounds = _true_bounds_from_transform(out_transform, out_w, out_h)

        uid          = uuid.uuid4().hex
        stored_name  = f"ortho/ortho_{uid}.tif"
        preview_name = f"ortho/ortho_{uid}_preview.png"
        upload_dir("ortho")
        tif_out_path = os.path.join(upload_dir(), stored_name)
        preview_path = os.path.join(upload_dir(), preview_name)

        result: dict = {}

        if mosaic_type == "rgb":
            profile.update(height=out_h, width=out_w, transform=out_transform, nodata=nodata_val)
            r = _norm_band(out_arr[0].astype(np.float32))
            g = _norm_band(out_arr[1].astype(np.float32))
            b_band = _norm_band(out_arr[2].astype(np.float32))
            if out_arr.shape[0] >= 4:
                alpha = (out_arr[3] > 0).astype(np.uint8) * 255
            else:
                alpha = (((out_arr[0] > 0) | (out_arr[1] > 0) | (out_arr[2] > 0)).astype(np.uint8)) * 255

            # If cropped from a rotated source (e.g. a single-capture field's
            # georeferenced NDVI/RGB), reproject the PREVIEW onto a north-up
            # grid — Leaflet can't rotate an image overlay, so displaying the
            # rotated pixel grid as-is would stretch it into its bbox. The
            # stored GeoTIFF below keeps the true rotated transform.
            if out_transform.b != 0 or out_transform.d != 0:
                r_f, _     = _reproject_to_north_up(r.astype(np.float32), out_transform, bounds)
                g_f, _     = _reproject_to_north_up(g.astype(np.float32), out_transform, bounds)
                b_f, _     = _reproject_to_north_up(b_band.astype(np.float32), out_transform, bounds)
                alpha_f, _ = _reproject_to_north_up(alpha.astype(np.float32), out_transform, bounds)
                r      = np.nan_to_num(r_f).astype(np.uint8)
                g      = np.nan_to_num(g_f).astype(np.uint8)
                b_band = np.nan_to_num(b_f).astype(np.uint8)
                alpha  = np.nan_to_num(alpha_f).astype(np.uint8)
            img = PILImage.fromarray(np.dstack([r, g, b_band, alpha]), "RGBA")
        else:  # ndvi
            profile.update(height=out_h, width=out_w, transform=out_transform,
                            nodata=nodata_val, dtype="float32")
            ndvi_arr = out_arr[0].astype(np.float32)
            valid    = np.isfinite(ndvi_arr)

            if not valid.any():
                raise HTTPException(422, "Tidak ada piksel NDVI valid di dalam area yang digambar")

            # Stats use the TRUE native pixel data (unaffected by the preview
            # fix below) — pixel-precise classification either way.
            result["ndvi_stats"] = _classify_ndvi_pixels(ndvi_arr, valid, out_transform, _calc_area_ha(coords))

            preview_arr, _ = _reproject_to_north_up(ndvi_arr, out_transform, bounds)
            img = _ndvi_colormap(preview_arr, np.isfinite(preview_arr))

        try:
            with rasterio.open(tif_out_path, "w", **profile) as dst:
                dst.write(out_arr)
            if max(img.size) > 3000:
                img.thumbnail((3000, 3000), PILImage.LANCZOS)
            img.save(preview_path, "PNG")
        except Exception as exc:
            for p in (tif_out_path, preview_path):
                if os.path.exists(p):
                    os.remove(p)
            raise HTTPException(500, f"Gagal menyimpan hasil crop: {exc}")

    result.update({
        "stored_name": stored_name, "preview_name": preview_name,
        "tif_path": tif_out_path, "preview_path": preview_path,
        "bounds": bounds, "width": out_w, "height": out_h,
    })
    return result


