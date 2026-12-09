"""NDVI temporal drift between two rasters of one field."""

from __future__ import annotations

import numpy as np
from rasterio.warp import Resampling, reproject
from scipy.ndimage import label

from app.processing.classify import ClassDef


def _class_percentages(ndvi: np.ndarray, classes: list[ClassDef]) -> list[dict]:
    v = ndvi[np.isfinite(ndvi)].astype(np.float32)
    rest = np.ones(v.shape, bool)
    out = []
    for i, c in enumerate(classes):  # highest class first, same rule as classify.breakdown
        hit = rest & ((v >= np.float32(c.lo)) | (i == len(classes) - 1))
        rest &= ~hit
        out.append(
            {"class": c.code, "label": c.label, "pct": round(float(hit.sum() / len(v) * 100), 2) if len(v) else 0.0}
        )
    return out


def resize_to_match(source: np.ndarray, target_shape: tuple) -> np.ndarray:
    from PIL import Image as PILImage

    h, w = target_shape
    return np.array(PILImage.fromarray(source.astype(np.float32)).resize((w, h), PILImage.NEAREST), dtype=np.float32)


def align_to(src: np.ndarray, src_transform, src_crs, dst_shape: tuple[int, int], dst_transform, dst_crs) -> np.ndarray:
    """Resample `src` onto the destination grid (nearest); cells outside `src` are NaN."""
    out = np.full(dst_shape, np.nan, dtype=np.float32)
    reproject(
        src.astype(np.float32),
        out,
        src_transform=src_transform,
        src_crs=src_crs,
        dst_transform=dst_transform,
        dst_crs=dst_crs,
        resampling=Resampling.nearest,
        src_nodata=np.nan,
        dst_nodata=np.nan,
    )
    return out


def compute_ndvi_drift(
    ndvi_before: np.ndarray,
    ndvi_after: np.ndarray,
    classes: list[ClassDef],
    *,
    degradation_threshold: float = -0.10,
    improvement_threshold: float = 0.10,
    min_hotspot_px: int = 9,
    max_hotspots: int = 50,
) -> dict:
    """Compare two maps and report temporal vegetation-health drift."""
    if ndvi_before.shape != ndvi_after.shape:
        ndvi_after = resize_to_match(ndvi_after, ndvi_before.shape)
    diff = ndvi_after.astype(np.float32) - ndvi_before.astype(np.float32)
    valid = ~(np.isnan(ndvi_before) | np.isnan(ndvi_after))
    # like-for-like: both class tables cover only the pixels valid in both rasters
    before = _class_percentages(np.where(valid, ndvi_before, np.nan), classes)
    after = _class_percentages(np.where(valid, ndvi_after, np.nan), classes)
    if not valid.any():
        return {
            "drift_score": 0.0,
            "net_change": 0.0,
            "degraded_pct": 0.0,
            "improved_pct": 0.0,
            "class_before": before,
            "class_after": after,
            "hotspots": [],
            "is_drifting": False,
            "summary": "Tidak ada piksel valid untuk dibandingkan.",
        }
    total_valid = int(valid.sum())
    drift_score, net_change = float(np.abs(diff[valid]).mean()), float(diff[valid].mean())
    degraded_mask, improved_mask = valid & (diff < degradation_threshold), valid & (diff > improvement_threshold)
    degraded_pct, improved_pct = (
        float(degraded_mask.sum() / total_valid * 100),
        float(improved_mask.sum() / total_valid * 100),
    )
    hotspots: list[dict] = []
    if degraded_mask.any():
        labeled, n_clusters = label(degraded_mask)
        for cluster_id, size in enumerate(np.bincount(labeled.ravel())[1:], start=1):
            if size < min_hotspot_px:
                continue
            cluster = labeled == cluster_id
            ys, xs = np.where(cluster)
            hotspots.append(
                {
                    "pixels": int(size),
                    "avg_change": round(float(diff[cluster].mean()), 4),
                    "bbox": {
                        "y_min": int(ys.min()),
                        "y_max": int(ys.max()),
                        "x_min": int(xs.min()),
                        "x_max": int(xs.max()),
                    },
                }
            )
        hotspots.sort(key=lambda item: item["pixels"], reverse=True)
        hotspots = hotspots[:max_hotspots]
    is_drifting = drift_score > 0.05 or degraded_pct > 10.0
    if is_drifting and net_change < -0.05:
        summary = (
            f"Penurunan kesehatan terdeteksi: {degraded_pct:.1f}% area "
            f"mengalami penurunan NDVI rata-rata {abs(net_change):.3f}."
        )
    elif is_drifting and net_change > 0.05:
        summary = (
            f"Peningkatan kesehatan terdeteksi: {improved_pct:.1f}% area "
            f"mengalami kenaikan NDVI rata-rata {net_change:.3f}."
        )
    elif is_drifting:
        summary = f"Drift spasial terdeteksi (skor={drift_score:.3f}) tanpa perubahan rata-rata yang signifikan."
    else:
        summary = f"Tidak ada drift signifikan (skor={drift_score:.3f})."
    return {
        "drift_score": round(drift_score, 4),
        "net_change": round(net_change, 4),
        "degraded_pct": round(degraded_pct, 2),
        "improved_pct": round(improved_pct, 2),
        "class_before": before,
        "class_after": after,
        "hotspots": hotspots,
        "is_drifting": is_drifting,
        "summary": summary,
    }
