"""NDVI temporal drift detection."""

from __future__ import annotations

from typing import Dict, List

import numpy as np
from scipy.ndimage import label

NDVI_CLASSES: Dict[str, tuple] = {
    "Rusak": (-1.0, 0.00), "Kurang Sehat": (0.00, 0.33),
    "Sehat": (0.33, 0.66), "Sangat Sehat": (0.66, 1.01),
}


def _class_percentages(ndvi: np.ndarray) -> Dict[str, float]:
    valid = ndvi[~np.isnan(ndvi)]
    total = len(valid)
    if total == 0:
        return {name: 0.0 for name in NDVI_CLASSES}
    return {name: float(np.sum((valid >= low) & (valid < high)) / total * 100)
            for name, (low, high) in NDVI_CLASSES.items()}


def _resize_to_match(source: np.ndarray, target_shape: tuple) -> np.ndarray:
    from PIL import Image as PILImage
    h, w = target_shape
    return np.array(PILImage.fromarray(source.astype(np.float32)).resize((w, h), PILImage.NEAREST), dtype=np.float32)


def compute_ndvi_drift(
    ndvi_before: np.ndarray, ndvi_after: np.ndarray,
    degradation_threshold: float = -0.10, improvement_threshold: float = 0.10,
    min_hotspot_px: int = 9, max_hotspots: int = 50,
) -> Dict:
    """Compare two maps and report temporal vegetation-health drift."""
    if ndvi_before.shape != ndvi_after.shape:
        ndvi_after = _resize_to_match(ndvi_after, ndvi_before.shape)
    diff = ndvi_after.astype(np.float32) - ndvi_before.astype(np.float32)
    valid = ~(np.isnan(ndvi_before) | np.isnan(ndvi_after))
    if not valid.any():
        return {"drift_score": 0.0, "net_change": 0.0, "degraded_pct": 0.0, "improved_pct": 0.0,
                "class_before": _class_percentages(ndvi_before), "class_after": _class_percentages(ndvi_after),
                "hotspots": [], "is_drifting": False, "summary": "No valid pixels to compare."}
    total_valid = int(valid.sum())
    drift_score, net_change = float(np.abs(diff[valid]).mean()), float(diff[valid].mean())
    degraded_mask, improved_mask = valid & (diff < degradation_threshold), valid & (diff > improvement_threshold)
    degraded_pct, improved_pct = float(degraded_mask.sum() / total_valid * 100), float(improved_mask.sum() / total_valid * 100)
    hotspots: List[Dict] = []
    if degraded_mask.any():
        labeled, n_clusters = label(degraded_mask)
        for cluster_id, size in enumerate(np.bincount(labeled.ravel())[1:], start=1):
            if size < min_hotspot_px:
                continue
            cluster = labeled == cluster_id
            ys, xs = np.where(cluster)
            hotspots.append({"pixels": int(size), "avg_change": round(float(diff[cluster].mean()), 4),
                             "bbox": {"y_min": int(ys.min()), "y_max": int(ys.max()), "x_min": int(xs.min()), "x_max": int(xs.max())}})
        hotspots.sort(key=lambda item: item["pixels"], reverse=True)
        hotspots = hotspots[:max_hotspots]
    is_drifting = drift_score > 0.05 or degraded_pct > 10.0
    if is_drifting and net_change < -0.05:
        summary = f"Penurunan kesehatan terdeteksi: {degraded_pct:.1f}% area mengalami penurunan NDVI rata-rata {abs(net_change):.3f}."
    elif is_drifting and net_change > 0.05:
        summary = f"Peningkatan kesehatan terdeteksi: {improved_pct:.1f}% area mengalami kenaikan NDVI rata-rata {net_change:.3f}."
    elif is_drifting:
        summary = f"Drift spasial terdeteksi (skor={drift_score:.3f}) tanpa perubahan rata-rata yang signifikan."
    else:
        summary = f"Tidak ada drift signifikan (skor={drift_score:.3f})."
    return {"drift_score": round(drift_score, 4), "net_change": round(net_change, 4),
            "degraded_pct": round(degraded_pct, 2), "improved_pct": round(improved_pct, 2),
            "class_before": _class_percentages(ndvi_before), "class_after": _class_percentages(ndvi_after),
            "hotspots": hotspots, "is_drifting": is_drifting, "summary": summary}
