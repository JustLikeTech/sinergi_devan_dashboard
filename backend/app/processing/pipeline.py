"""Run one NDVI analysis end to end: source -> valid mask -> NDVI -> classes -> area -> overlay and rasters."""

import logging
import shutil
import time
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import rasterio
from geoalchemy2.shape import from_shape, to_shape
from PIL import Image as PILImage
from pyproj import Transformer
from rasterio.features import geometry_mask
from rasterio.transform import array_bounds
from shapely.geometry import box
from shapely.ops import transform as shp_transform
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import upload_dir
from app.errors import ApiError
from app.models import CameraProfile, Field, Image, ModelVersion, NdviAnalysis, OrthoMosaic, UploadBatch
from app.processing.area import choose_area
from app.processing.classify import breakdown, scheme_classes
from app.processing.inference import PipelineError, load_generator, predict_tiled
from app.processing.metadata import camera_profile_for
from app.processing.overlay import hotspots, north_up, to_wgs84_north_up, write_overlay
from app.processing.raster import border_black_mask, find_band_files, ndvi_from_bands, read_band, read_geotiff
from app.services.appsettings import get_setting
from app.services.storage import resolve

__all__ = ["MESSAGES", "PipelineError", "recompute", "run_analysis"]

log = logging.getLogger(__name__)

MESSAGES = {
    "model_missing": "Model belum tersedia di server.",
    "source_missing": "File foto tidak ditemukan.",
    "bands_missing": "Band NIR dan Red tidak ditemukan untuk foto ini.",
    "bad_image": "File foto rusak atau tidak dapat dibaca.",
    "empty_valid": "Tidak ada piksel yang dapat dianalisis.",
}
SYSTEM_ERROR = "Analisis gagal karena kesalahan sistem. Silakan coba lagi."


def _stored(rel_path: str) -> Path:
    try:
        return resolve(rel_path)
    except ApiError:
        raise PipelineError("source_missing") from None


def _read(fn, path: Path):
    try:
        return fn(path)
    except FileNotFoundError:
        raise PipelineError("source_missing") from None
    except Exception as exc:
        raise PipelineError("bad_image") from exc


def _read_jpeg(path: Path) -> np.ndarray:
    with PILImage.open(path) as im:  # as stored: no exif_transpose, so pixels match the footprint
        return np.asarray(im.convert("RGB"))


def _generate(db: Session, a: NdviAnalysis, rgb: np.ndarray, heartbeat: Callable[[], None]) -> np.ndarray:
    gen = load_generator(db.get(ModelVersion, a.model_version_id))
    overlap = int(get_setting(db, "default_tile_overlap_px", 32))
    return predict_tiled(rgb, gen, tile=a.tile_size_px, overlap=overlap, on_progress=lambda _p: heartbeat())


def _inside_field(field: Field, geo) -> np.ndarray:
    """True for orthomosaic pixels inside the field boundary."""
    to_crs = Transformer.from_crs("EPSG:4326", geo.crs, always_xy=True)
    shape = shp_transform(to_crs.transform, to_shape(field.boundary))
    return geometry_mask([shape], out_shape=geo.valid.shape, transform=geo.transform, invert=True)


def _load(db: Session, a: NdviAnalysis, image, ortho, field, heartbeat):
    """-> (ndvi float32 (H,W), valid bool (H,W), GeoRaster or None)."""
    if ortho is not None:
        heartbeat()  # a big read can take longer than the stale-job window allows without a beat
        geo = _read(read_geotiff, _stored(ortho.storage_path))
        heartbeat()
        if a.ndvi_source == "real_multispectral":
            ndvi, valid = geo.bands[0], geo.valid.copy()  # ndvi_real: band 1 is NDVI
        else:
            if geo.bands.shape[0] < 3:
                raise PipelineError("bad_image")
            # shortcut: assumes 8-bit RGB values; scale 16-bit orthomosaics here if one ever arrives
            rgb = np.ascontiguousarray(np.clip(geo.bands[:3], 0, 255).astype(np.uint8).transpose(1, 2, 0))
            valid = geo.valid & ~border_black_mask(rgb)
            ndvi = _generate(db, a, rgb, heartbeat)
        if field is not None and field.boundary is not None and geo.crs is not None:
            valid &= _inside_field(field, geo)
        return ndvi, valid, geo
    if a.ndvi_source == "real_multispectral":
        bands = find_band_files(image.original_filename)
        if bands is None:
            raise PipelineError("bands_missing")
        nir, red = (_read(read_band, p) for p in bands)
        if nir.shape != red.shape:
            raise PipelineError("bad_image")
        return ndvi_from_bands(nir, red), ~border_black_mask(np.stack([nir, red], axis=2)), None
    rgb = _read(_read_jpeg, _stored(image.storage_path))
    return _generate(db, a, rgb, heartbeat), ~border_black_mask(rgb), None


def _place(class_index: np.ndarray, geo, image):
    """-> (index, transform, crs, bounds): the class map on the north-up grid the overlay and hotspots use.
    `geo` is anything with .transform/.crs (GeoRaster); a GeoTIFF is resampled to EPSG:4326, a georeferenced
    JPEG is rotated north-up on its footprint, bounds = the EPSG:4326 envelope (None when not georeferenced)."""
    if geo is not None and geo.crs is not None:
        index, transform = to_wgs84_north_up(class_index, geo.transform, geo.crs)
        return index, transform, "EPSG:4326", array_bounds(*index.shape, transform)
    if image is not None and image.footprint is not None:
        index, transform = north_up(class_index, to_shape(image.footprint), image.gimbal_yaw_deg)
        return index, transform, "EPSG:4326", array_bounds(*index.shape, transform)
    return class_index, None, None, None


def _georeferenced_ndvi(ndvi_out: np.ndarray, geo, image):
    """-> (array, transform, crs) for ndvi.tif: the input CRS for a GeoTIFF, EPSG:4326 for a JPEG footprint."""
    if geo is not None and geo.crs is not None:
        return ndvi_out, geo.transform, geo.crs
    if image is not None and image.footprint is not None:
        arr, transform = north_up(ndvi_out, to_shape(image.footprint), image.gimbal_yaw_deg)
        return arr, transform, "EPSG:4326"
    return None


def _process(db: Session, a: NdviAnalysis, out_dir: Path, heartbeat: Callable[[], None]) -> None:
    image = db.get(Image, a.image_id) if a.image_id else None
    ortho = db.get(OrthoMosaic, a.orthomosaic_id) if a.orthomosaic_id else None
    field = db.get(Field, a.field_id) if a.field_id else None
    ndvi, valid, geo = _load(db, a, image, ortho, field, heartbeat)
    heartbeat()

    valid &= np.isfinite(ndvi)
    n_valid = int(valid.sum())
    if n_valid == 0:
        raise PipelineError("empty_valid")
    profile = None
    scale = 1.0
    if image is not None:
        profile = (
            db.get(CameraProfile, image.camera_profile_id)
            if image.camera_profile_id
            else camera_profile_for(db, image.camera_model)
        )
        if image.width_px and image.height_px:  # band rasters are smaller than the JPEG the GSD refers to
            scale = image.width_px * image.height_px / ndvi.size
    total, area_source = choose_area(a, image, geo, field, profile, round(n_valid * scale))
    classes = scheme_classes(db, a.scheme_id, a.user_thresholds)
    bd = breakdown(ndvi, valid, classes, total)

    out_dir.mkdir(parents=True, exist_ok=True)
    rel = f"analyses/{a.id}"
    ndvi_out = np.where(bd.class_index >= 0, ndvi, np.nan).astype(np.float32)
    np.save(out_dir / "ndvi.npy", ndvi_out)

    heartbeat()
    index, transform, crs, bounds = _place(bd.class_index, geo, image)
    write_overlay(index, classes, out_dir / "overlay.png")
    heartbeat()

    batch = db.get(UploadBatch, a.batch_id) if a.batch_id else None
    placed = (
        _georeferenced_ndvi(ndvi_out, geo, image)
        if batch is not None and (batch.settings or {}).get("save_geotiff")
        else None
    )
    if placed is not None:
        arr, tif_transform, tif_crs = placed
        with rasterio.open(
            out_dir / "ndvi.tif",
            "w",
            driver="GTiff",
            height=arr.shape[0],
            width=arr.shape[1],
            count=1,
            dtype="float32",
            crs=tif_crs,
            transform=tif_transform,
            nodata=np.nan,
        ) as ds:
            ds.write(arr, 1)
        heartbeat()
    a.ndvi_geotiff_path = f"{rel}/ndvi.tif" if placed is not None else None

    stats = bd.stats
    a.ndvi_raster_path, a.overlay_png_path = f"{rel}/ndvi.npy", f"{rel}/overlay.png"
    a.overlay_bounds = from_shape(box(*bounds), srid=4326) if bounds else None
    a.ndvi_mean, a.ndvi_min = round(stats["mean"], 4), round(stats["min"], 4)
    a.ndvi_max, a.ndvi_std = round(stats["max"], 4), round(stats["std"], 4)
    a.valid_pixels, a.nodata_pixels = bd.valid_pixels, bd.nodata_pixels
    a.total_area_ha = None if total is None else round(total, 4)
    a.area_source = area_source
    a.class_breakdown, a.damaged_pct, a.damaged_ha = bd.rows, bd.damaged_pct, bd.damaged_ha
    a.hotspots = hotspots(index, classes, transform, crs)
    a.status = "completed" if total is not None else "completed_pct_only"
    a.error_message = None
    a.finished_at = datetime.now(UTC)
    if field is not None and a.ndvi_source != "synthetic_cyclegan":  # R18: comparison only
        field = db.execute(
            select(Field).where(Field.id == field.id).with_for_update().execution_options(populate_existing=True)
        ).scalar_one()
        latest = db.get(NdviAnalysis, field.latest_analysis_id) if field.latest_analysis_id else None
        if latest is None or recency(db, a) >= recency(db, latest):
            field.latest_analysis_id = a.id
    db.flush()  # inside the caller's try: a bad value fails this analysis, not the worker


def recency(db: Session, a: NdviAnalysis) -> datetime:
    """Which analysis describes the field's newest state: the photo's capture time, else queued_at."""
    source = (
        db.get(Image, a.image_id) if a.image_id else db.get(OrthoMosaic, a.orthomosaic_id) if a.orthomosaic_id else None
    )
    return (source.captured_at if source is not None else None) or a.queued_at


def run_analysis(db: Session, analysis_id: int, *, heartbeat: Callable[[], None]) -> None:
    """Compute one analysis and commit its result or its failure. Nothing is staged on the session
    before the end, so `heartbeat` may commit its own UPDATE on this session mid-run."""
    t0 = time.monotonic()
    a = db.get(NdviAnalysis, analysis_id)
    if a is None:
        log.warning("analysis %s not found", analysis_id)
        return
    out_dir = upload_dir("analyses") / str(analysis_id)
    try:
        _process(db, a, out_dir, heartbeat)
    except Exception as exc:
        db.rollback()
        if isinstance(exc, PipelineError):
            log.warning("analysis %s failed: %s", analysis_id, exc.code, exc_info=exc.__cause__ is not None)
            message = MESSAGES.get(exc.code, SYSTEM_ERROR)
        else:
            log.exception("analysis %s crashed", analysis_id)
            message = SYSTEM_ERROR
        shutil.rmtree(out_dir, ignore_errors=True)
        a = db.get(NdviAnalysis, analysis_id)
        a.status, a.error_message, a.finished_at = "failed", message, datetime.now(UTC)
    a.started_at = a.started_at or a.finished_at
    a.duration_ms = int((time.monotonic() - t0) * 1000)
    db.commit()
    log.info("analysis %s %s in %d ms", analysis_id, a.status, a.duration_ms)


def _snapshot(db: Session, a: NdviAnalysis):
    """-> (ndvi, geo, image) from the analysis's ndvi.npy and, for an orthomosaic, its transform/CRS.
    ApiError 409 raster_missing when the snapshot or the orthomosaic file is gone."""
    missing = ApiError(
        409, "Data NDVI untuk analisis ini tidak tersedia lagi. Jalankan analisis ulang.", "raster_missing"
    )
    image = db.get(Image, a.image_id) if a.image_id else None
    geo = None
    try:  # load everything first: a missing file must leave no partial write
        ndvi = np.load(resolve(a.ndvi_raster_path)) if a.ndvi_raster_path else None
        if ndvi is not None and a.orthomosaic_id:
            with rasterio.open(resolve(db.get(OrthoMosaic, a.orthomosaic_id).storage_path)) as ds:
                geo = SimpleNamespace(transform=ds.transform, crs=ds.crs)
    except (
        ApiError,
        AttributeError,
        OSError,
        ValueError,
        EOFError,
        rasterio.errors.RasterioIOError,
    ):  # incl. a corrupt .npy
        ndvi = None
    if ndvi is None:
        raise missing
    return ndvi, geo, image


def placed_ndvi(db: Session, a: NdviAnalysis):
    """-> (ndvi, transform, crs) on a georeferenced grid, or (ndvi, None, None) when the analysis has none.
    ApiError 409 raster_missing when the snapshot is gone."""
    ndvi, geo, image = _snapshot(db, a)
    return _georeferenced_ndvi(ndvi, geo, image) or (ndvi, None, None)


def recompute(db: Session, analysis: NdviAnalysis, lower_bounds: dict[str, float] | None) -> None:
    """Re-class a completed analysis from its stored ndvi.npy with new class lower bounds (None = scheme
    defaults). No inference. Area, stats and file of the NDVI are unchanged; the overlay goes to a new
    file name (so cached copies are not shown stale) and the old file is removed. The caller commits."""
    a = analysis
    ndvi, geo, image = _snapshot(db, a)
    classes = scheme_classes(db, a.scheme_id, lower_bounds)
    bd = breakdown(ndvi, np.isfinite(ndvi), classes, None if a.total_area_ha is None else float(a.total_area_ha))
    index, transform, crs, _ = _place(bd.class_index, geo, image)
    name = f"overlay-{uuid.uuid4().hex[:8]}.png"
    out_dir = upload_dir("analyses") / str(a.id)
    out_dir.mkdir(parents=True, exist_ok=True)
    write_overlay(index, classes, out_dir / name)
    a.overlay_png_path = f"analyses/{a.id}/{name}"
    a.class_breakdown, a.damaged_pct, a.damaged_ha = bd.rows, bd.damaged_pct, bd.damaged_ha
    a.hotspots = hotspots(index, classes, transform, crs)
    a.user_thresholds = lower_bounds or None
    db.flush()
