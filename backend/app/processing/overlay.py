"""Class-map overlay PNG, north-up resampling of rotated JPEG footprints, damage hotspots."""

import logging
import math
from pathlib import Path

import numpy as np
from affine import Affine
from PIL import Image as PILImage
from pyproj import Transformer
from scipy import ndimage

from app.processing.area import pixel_area_m2
from app.processing.classify import ClassDef

log = logging.getLogger(__name__)

MAX_SIDE = 2048
MIN_CLUSTER_PX = 9
MAX_HOTSPOTS = 200


def write_overlay(class_index: np.ndarray, classes: list[ClassDef], out: Path) -> None:
    """RGBA PNG, class colour at alpha 255 (opaque; the map layer sets opacity), nodata alpha 0."""
    h, w = class_index.shape
    scale = min(1.0, MAX_SIDE / max(h, w))
    img = PILImage.fromarray((class_index.astype(np.int16) + 1).astype(np.uint8), "L")  # 0 = nodata
    if scale < 1:
        img = img.resize((max(1, round(w * scale)), max(1, round(h * scale))), PILImage.NEAREST)
    lut = np.zeros((len(classes) + 1, 4), dtype=np.uint8)
    for i, c in enumerate(classes, start=1):
        lut[i] = [int(c.color[k : k + 2], 16) for k in (1, 3, 5)] + [255]
    out.parent.mkdir(parents=True, exist_ok=True)
    PILImage.fromarray(lut[np.asarray(img)], "RGBA").save(out, "PNG")


def _true_bounds(transform, width: int, height: int) -> tuple[float, float, float, float]:
    """(west, south, east, north) over all 4 corners, correct for rotated transforms."""
    pts = [transform @ p for p in ((0, 0), (width, 0), (0, height), (width, height))]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs), min(ys), max(xs), max(ys)


def north_up(array: np.ndarray, footprint, yaw_deg: float | None) -> tuple[np.ndarray, Affine]:
    """Georeference a JPEG-sized array on its footprint (EPSG:4326, corners BL, BR, TR, TL as
    metadata.footprint_polygon returns them) and resample onto a north-up grid. The yaw is already
    baked into the footprint corners, so `yaw_deg` is informational. Nodata: NaN (float) or -1 (int)."""
    from rasterio.warp import Resampling, reproject

    h, w = array.shape[:2]
    (blx, bly), _, (trx, try_), (tlx, tly) = list(footprint.exterior.coords)[:4]
    transform = Affine((trx - tlx) / w, (blx - tlx) / h, tlx, (try_ - tly) / w, (bly - tly) / h, tly)
    if transform.b == 0 and transform.d == 0:
        return array, transform
    west, south, east, north = _true_bounds(transform, w, h)
    px = math.hypot(transform.a, transform.d)
    dst_w, dst_h = max(1, round((east - west) / px)), max(1, round((north - south) / px))
    dst_transform = Affine((east - west) / dst_w, 0, west, 0, -(north - south) / dst_h, north)
    nodata = np.nan if array.dtype.kind == "f" else -1
    dst = np.full((dst_h, dst_w), nodata, dtype=array.dtype)
    reproject(
        source=array,
        destination=dst,
        src_transform=transform,
        src_crs="EPSG:4326",
        dst_transform=dst_transform,
        dst_crs="EPSG:4326",
        resampling=Resampling.nearest,
        src_nodata=nodata,
        dst_nodata=nodata,
    )
    return dst, dst_transform


def to_wgs84_north_up(array: np.ndarray, transform: Affine, crs) -> tuple[np.ndarray, Affine]:
    """Resample a raster-grid class map (int, -1 nodata) or NDVI (float, NaN nodata) onto a north-up
    EPSG:4326 grid, nearest neighbour, so Leaflet can place it on [[s, w], [n, e]]. A north-up
    EPSG:4326 raster is returned unchanged.
    shortcut: reprojects at full resolution in memory; fine for field-sized rasters, decimate first if it grows."""
    from rasterio.crs import CRS
    from rasterio.warp import Resampling, calculate_default_transform, reproject

    crs = CRS.from_user_input(crs)
    if crs.to_epsg() == 4326 and transform.b == 0 and transform.d == 0:
        return array, transform
    h, w = array.shape
    dst_transform, dst_w, dst_h = calculate_default_transform(crs, "EPSG:4326", w, h, *_true_bounds(transform, w, h))
    nodata = np.nan if array.dtype.kind == "f" else -1
    dst = np.full((dst_h, dst_w), nodata, dtype=array.dtype)
    reproject(
        source=array,
        destination=dst,
        src_transform=transform,
        src_crs=crs,
        dst_transform=dst_transform,
        dst_crs="EPSG:4326",
        resampling=Resampling.nearest,
        src_nodata=nodata,
        dst_nodata=nodata,
    )
    return dst, dst_transform


def hotspots(class_index: np.ndarray, classes: list[ClassDef], transform, crs) -> list[dict]:
    """8-connected clusters (>= 9 px, largest 200) of damaged-class pixels as EPSG:4326 boxes."""
    damaged = [i for i, c in enumerate(classes) if c.is_damaged]
    if transform is None or not damaged:
        return []
    labels, n = ndimage.label(np.isin(class_index, damaged), structure=np.ones((3, 3), dtype=int))
    if n == 0:
        return []
    h, w = class_index.shape
    to_wgs = (
        None
        if crs is None or str(crs).upper().endswith("4326")
        else Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
    )
    px_ha = pixel_area_m2(transform, crs, w, h) / 10000 if crs is not None else None
    counts = np.bincount(labels.ravel())
    found = []
    for k, sl in enumerate(ndimage.find_objects(labels), start=1):
        if sl is None or counts[k] < MIN_CLUSTER_PX:
            continue
        (r0, r1), (c0, c1) = (sl[0].start, sl[0].stop), (sl[1].start, sl[1].stop)
        pts = [transform @ p for p in ((c0, r0), (c1, r0), (c0, r1), (c1, r1))]
        if to_wgs:
            pts = [to_wgs.transform(x, y) for x, y in pts]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        found.append(
            {
                "west": min(xs),
                "east": max(xs),
                "south": min(ys),
                "north": max(ys),
                "lng": (min(xs) + max(xs)) / 2,
                "lat": (min(ys) + max(ys)) / 2,
                "pixel_count": int(counts[k]),
                "area_ha": None if px_ha is None else round(int(counts[k]) * px_ha, 4),
            }
        )
    found.sort(key=lambda x: x["pixel_count"], reverse=True)
    return found[:MAX_HOTSPOTS]
