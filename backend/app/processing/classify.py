"""NDVI class breakdown on a health-class scheme; ranges are [lo, hi), the top class includes 1.0."""

import math
from dataclasses import dataclass

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.errors import ApiError
from app.models import HealthClass
from app.processing.inference import PipelineError

NON_VEG = "non_vegetasi"


@dataclass
class ClassDef:
    code: str
    label: str
    color: str
    lo: float
    hi: float
    is_damaged: bool
    sort_order: int


@dataclass
class Breakdown:
    rows: list[dict]
    damaged_pct: float
    damaged_ha: float | None
    stats: dict
    valid_pixels: int
    nodata_pixels: int
    class_index: np.ndarray  # (H,W) int8, index into `classes`, -1 = nodata


def scheme_classes(db: Session, scheme_id: int, lower_bounds: dict[str, float] | None = None) -> list[ClassDef]:
    rows = db.scalars(
        select(HealthClass).where(HealthClass.scheme_id == scheme_id).order_by(HealthClass.sort_order)
    ).all()
    out: list[ClassDef] = []
    for i, r in enumerate(rows):
        lo = -1.0 if i == len(rows) - 1 else float((lower_bounds or {}).get(r.code, r.ndvi_min))
        out.append(ClassDef(r.code, r.label_id, r.color_hex, lo, 1.0, r.is_damaged, r.sort_order))
    for upper, lower in zip(out, out[1:]):
        lower.hi = upper.lo
    return out


def validate_lower_bounds(classes: list[ClassDef], lower_bounds: dict[str, float]) -> None:
    def bad(detail: str):
        raise ApiError(422, detail, "invalid_thresholds")

    known = {c.code for c in classes}
    for code, value in lower_bounds.items():
        if code not in known:
            bad(f"Kelas '{code}' tidak dikenal.")
        if code == classes[-1].code:  # scheme_classes pins the lowest class at -1
            bad(f"Batas bawah kelas '{code}' selalu -1 dan tidak dapat diubah.")
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not -1 <= value <= 1
        ):
            bad(f"Batas kelas '{code}' harus berada di antara -1 dan 1.")
    los = [float(lower_bounds.get(c.code, c.lo)) for c in classes]
    if any(a <= b for a, b in zip(los, los[1:])):
        bad("Batas bawah kelas harus menurun dari kelas tertinggi ke terendah.")


def breakdown(ndvi: np.ndarray, valid: np.ndarray, classes: list[ClassDef], total_area_ha: float | None) -> Breakdown:
    valid = valid & np.isfinite(ndvi)
    n_valid = int(valid.sum())
    if n_valid == 0:
        raise PipelineError("empty_valid")
    v32 = ndvi.astype(np.float32)
    idx = np.full(ndvi.shape, -1, dtype=np.int8)
    todo = valid.copy()
    for i, c in enumerate(classes):  # highest class first; float32 compare so 0.2 lands in [0.2, ...)
        hit = todo & ((v32 >= np.float32(c.lo)) | (i == len(classes) - 1))
        idx[hit] = i
        todo &= ~hit
    counts = [int((idx == i).sum()) for i in range(len(classes))]
    rows = [
        {
            "class": c.code,
            "label": c.label,
            "color": c.color,
            "pixels": n,
            "pct": round(n / n_valid * 100, 2),
            "ha": None if total_area_ha is None else round(n / n_valid * total_area_ha, 4),
        }
        for c, n in zip(classes, counts)
    ]
    damaged = sum(n for c, n in zip(classes, counts) if c.is_damaged)
    vegetated = n_valid - sum(n for c, n in zip(classes, counts) if c.code == NON_VEG)
    vals = ndvi[valid]
    return Breakdown(
        rows=rows,
        damaged_pct=round(damaged / vegetated * 100, 2) if vegetated else 0.0,
        damaged_ha=None if total_area_ha is None else round(damaged / n_valid * total_area_ha, 4),
        stats={
            "mean": float(vals.mean()),
            "min": float(vals.min()),
            "max": float(vals.max()),
            "std": float(vals.std()),
        },
        valid_pixels=n_valid,
        nodata_pixels=int(ndvi.size - n_valid),
        class_index=idx,
    )
