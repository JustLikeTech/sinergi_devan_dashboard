"""Raster input helpers: nodata masks, GeoTIFF reading, NDVI from NIR/Red band files."""

import glob
import logging
import os
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
import rasterio
from affine import Affine
from scipy import ndimage

from app.config import BACKEND_DIR

log = logging.getLogger(__name__)

CITRA_DB_DIR = BACKEND_DIR.parent / "citra_database"
BLACK_MAX = 3  # a pixel is "black" when every band is <= this
FUZZY_SECONDS = 60


@dataclass
class GeoRaster:
    bands: np.ndarray  # (C,H,W), alpha band removed
    valid: np.ndarray  # (H,W) bool
    transform: Affine
    crs: object | None  # rasterio CRS


def border_black_mask(rgb: np.ndarray) -> np.ndarray:
    """True = nodata: pure-black regions connected to the image border (interior black stays valid)."""
    black = (rgb <= BLACK_MAX).all(axis=2)
    labels, _ = ndimage.label(black)  # 4-connectivity
    edge = np.unique(np.concatenate([labels[0], labels[-1], labels[:, 0], labels[:, -1]]))
    return black & np.isin(labels, edge[edge > 0])


def read_geotiff(path: Path) -> GeoRaster:
    # shortcut: loads the whole raster, switch to windowed reads if memory becomes a problem
    with rasterio.open(path) as ds:
        data = ds.read().astype(np.float32)
        valid = ds.dataset_mask() > 0  # GeoTIFF nodata value and alpha band
        alpha = [i for i, c in enumerate(ds.colorinterp) if c == rasterio.enums.ColorInterp.alpha]
        if alpha:
            data = np.delete(data, alpha, axis=0)
        valid &= np.isfinite(data).all(axis=0)
        return GeoRaster(bands=data, valid=valid, transform=ds.transform, crs=ds.crs)


def read_band(path: Path) -> np.ndarray:
    with rasterio.open(path) as ds:
        return ds.read(1).astype(np.float32)


def ndvi_from_bands(nir: np.ndarray, red: np.ndarray) -> np.ndarray:
    nir, red = nir.astype(np.float32), red.astype(np.float32)
    denom = nir + red
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(denom != 0, (nir - red) / denom, np.nan).astype(np.float32)


def _is_tif(name: str) -> bool:
    """Band rasters only: skips sidecars such as *.aux.xml."""
    return os.path.splitext(name)[1].lower() in (".tif", ".tiff")


def _find_band(base: str, suffix: str) -> Path | None:
    """<stem>_<suffix>.* in citra_database (root or one folder deep); else nearest 14-digit timestamp within 60 s."""
    dirs = [CITRA_DB_DIR] + [d for d in CITRA_DB_DIR.glob("*") if d.is_dir()] if CITRA_DB_DIR.is_dir() else []
    for d in dirs:
        hits = glob.glob(os.path.join(glob.escape(str(d)), f"{glob.escape(base)}_{suffix}.*"))
        hits = hits or [f for f in map(str, d.iterdir())
                        if os.path.basename(f).lower().startswith(f"{base}_{suffix}.".lower())]
        hits = sorted(h for h in hits if _is_tif(h))
        if hits:
            return Path(hits[0])
    ts = re.search(r"\d{14}", base)
    if not ts:
        return None
    try:
        target = datetime.strptime(ts.group(), "%Y%m%d%H%M%S")
    except ValueError:
        return None
    best, best_delta = None, float("inf")
    for d in dirs:
        for f in sorted(d.iterdir()):
            m = re.search(r"\d{14}", f.name)
            if not m or not _is_tif(f.name) or f"_{suffix}." not in f.name.upper() + ".":
                continue
            try:
                delta = abs((datetime.strptime(m.group(), "%Y%m%d%H%M%S") - target).total_seconds())
            except ValueError:
                continue
            if delta < best_delta:
                best, best_delta = f, delta
    return best if best_delta <= FUZZY_SECONDS else None


def find_band_files(image_original_filename: str) -> tuple[Path, Path] | None:
    """(NIR, Red) band files for a drone photo. The name is client-supplied: only its basename is used,
    and the stem must be a plain filename token (no path parts)."""
    name = os.path.basename(image_original_filename.replace("\\", "/"))
    stem = re.sub(r"_D$", "", os.path.splitext(name)[0], flags=re.I)
    if not re.fullmatch(r"[A-Za-z0-9_.\- ]+", stem) or stem.startswith("."):
        return None
    nir, red = _find_band(stem, "MS_NIR"), _find_band(stem, "MS_R")
    if nir is None or red is None:
        return None
    root = CITRA_DB_DIR.resolve()
    if not all(root in p.resolve().parents for p in (nir, red)):
        return None
    return nir, red
