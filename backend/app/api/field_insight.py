"""
app/api/field_insight.py: per-field analysis history (included before `fields`)

    GET /api/fields/{id}/analyses    all analyses of the field (page, limit, status), newest queued first
    GET /api/fields/{id}/timeseries  completed analyses by photo date, CycleGAN included (ndvi_source)
    GET /api/fields/{id}/compare     two completed analyses of the field side by side (a, b)
    GET /api/fields/{id}/drift       NDVI change between two analyses (from, to; default the two newest)
    POST /api/fields/bulk/reanalyze  re-queue the latest source of each selected field (R28)
"""

from __future__ import annotations

from typing import Literal

import numpy as np
from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, field_validator
from pydantic import Field as PField
from rasterio.transform import array_bounds
from rasterio.warp import transform_bounds
from rasterio.windows import Window
from rasterio.windows import transform as window_transform
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.analyses import DONE, _f, _list_item, analysis_out
from app.api.fields import get_owned_field
from app.db import get_db
from app.errors import ApiError
from app.models import Field, Image, NdviAnalysis, OrthoMosaic, User
from app.processing.area import pixel_area_m2
from app.processing.classify import scheme_classes
from app.processing.drift import align_to, compute_ndvi_drift, resize_to_match
from app.processing.pipeline import placed_ndvi, recency
from app.services.analyses import queue_analysis
from app.services.insight import list_breakdown
from app.services.ratelimit import limiter, user_key
from app.services.sessions import get_current_user
from app.services.storage import resolve

router = APIRouter(prefix="/api/fields", tags=["Field insight"])

Source = Literal["real_multispectral", "synthetic_pix2pix", "synthetic_cyclegan"]


@router.get("/{field_id}/analyses")
def field_analyses(
    field_id: int,
    request: Request,
    page: int = Query(1, ge=1, le=100000),
    limit: int = Query(20, ge=1, le=100),
    status: Literal["queued", "running", "completed", "completed_pct_only", "failed"] | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    get_owned_field(db, field_id, user, request=request)
    q = select(NdviAnalysis).where(NdviAnalysis.field_id == field_id)
    if status:
        q = q.where(NdviAnalysis.status == status)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    q = q.order_by(NdviAnalysis.queued_at.desc(), NdviAnalysis.id.desc()).offset((page - 1) * limit).limit(limit)
    return {"items": [_list_item(a) for a in db.scalars(q)], "total": total}


@router.get("/{field_id}/timeseries")
def field_timeseries(
    field_id: int,
    request: Request,
    ndvi_source: Source | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    get_owned_field(db, field_id, user, request=request)
    rows = db.execute(
        text(
            "SELECT t.analysis_id, t.photo_date, t.ndvi_source, m.name AS model, t.ndvi_mean, t.damaged_pct,"
            " t.damaged_ha, t.class_breakdown FROM v_field_timeseries t"
            " JOIN ndvi_analyses a ON a.id = t.analysis_id LEFT JOIN model_versions m ON m.id = a.model_version_id"
            " WHERE t.field_id = :f AND (CAST(:s AS text) IS NULL OR t.ndvi_source = :s)"
            " ORDER BY t.photo_date, t.analysis_id"
        ),
        {"f": field_id, "s": ndvi_source},
    ).mappings()
    return {
        "field_id": field_id,
        "points": [
            {
                "analysis_id": r["analysis_id"],
                "photo_date": r["photo_date"],
                "ndvi_source": r["ndvi_source"],
                "model": r["model"],
                "ndvi_mean": _f(r["ndvi_mean"]),
                "damaged_pct": _f(r["damaged_pct"]),
                "damaged_ha": _f(r["damaged_ha"]),
                "classes": [
                    {"class": c["class"], "pct": c.get("pct"), "ha": c.get("ha")}
                    for c in list_breakdown(db, r["class_breakdown"]) or []
                ],
            }
            for r in rows
        ],
    }


def _side(db: Session, field: Field, analysis_id: int) -> NdviAnalysis:
    a = db.get(NdviAnalysis, analysis_id)
    other = db.get(Field, a.field_id) if a is not None and a.field_id is not None else None
    # Another owner's analysis looks exactly like a missing one (no existence oracle).
    if a is None or other is None or other.owner_id != field.owner_id:
        raise ApiError(404, "Analisis tidak ditemukan", "not_found")
    field_id = field.id
    if a.field_id != field_id:
        raise ApiError(422, "Kedua analisis harus milik lahan yang sama", "not_same_field")
    if a.status not in DONE:
        raise ApiError(409, "Analisis belum selesai", "not_ready")
    return a


def _delta(a: float | None, b: float | None) -> float | None:
    return None if a is None or b is None else round(b - a, 2)


@router.get("/{field_id}/compare")
def field_compare(
    field_id: int,
    request: Request,
    a: int,
    b: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    f = get_owned_field(db, field_id, user, request=request)
    na, nb = _side(db, f, a), _side(db, f, b)
    ca = {c["class"]: c for c in list_breakdown(db, na.class_breakdown) or []}
    cb = {c["class"]: c for c in list_breakdown(db, nb.class_breakdown) or []}
    classes = []
    for code in [*cb, *(k for k in ca if k not in cb)]:  # b's scheme first, then a-only
        pa, pb = ca.get(code, {}).get("pct"), cb.get(code, {}).get("pct")
        classes.append(
            {
                "class": code,
                "label": (cb.get(code) or ca[code]).get("label"),
                "pct_a": pa,
                "pct_b": pb,
                "delta": _delta(pa, pb),
            }
        )
    return {
        "a": analysis_out(db, na, user),
        "b": analysis_out(db, nb, user),
        "schemes_differ": na.scheme_id != nb.scheme_id,
        "diff": {
            "ndvi_mean": _delta(_f(na.ndvi_mean), _f(nb.ndvi_mean)),
            "damaged_pct": _delta(_f(na.damaged_pct), _f(nb.damaged_pct)),
            "damaged_ha": _delta(_f(na.damaged_ha), _f(nb.damaged_ha)),
            "classes": classes,
        },
    }


def _has_file(a: NdviAnalysis) -> bool:
    try:
        resolve(a.ndvi_raster_path)  # raises ApiError 404 when the file is gone
    except ApiError:
        return False
    return True


def _hotspot_bounds(h: dict, transform, crs) -> list[list[float]]:
    b = h["bbox"]
    win = Window(b["x_min"], b["y_min"], b["x_max"] - b["x_min"] + 1, b["y_max"] - b["y_min"] + 1)
    west, south, east, north = transform_bounds(
        crs, "EPSG:4326", *array_bounds(win.height, win.width, window_transform(win, transform))
    )
    return [[south, west], [north, east]]


@router.get("/{field_id}/drift")
@limiter.limit("30/hour", key_func=user_key)
def field_drift(
    field_id: int,
    request: Request,
    response: Response,
    from_id: int | None = Query(None, alias="from"),
    to_id: int | None = Query(None, alias="to"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    f = get_owned_field(db, field_id, user, request=request)
    if (from_id is None) != (to_id is None):
        raise ApiError(422, "Isi kedua parameter from dan to, atau kosongkan keduanya.", "drift_pair_incomplete")
    if from_id is not None and from_id == to_id:
        raise ApiError(422, "Pilih dua analisis yang berbeda.", "drift_same")
    if from_id is None:
        rows = [
            a
            for a in db.scalars(
                select(NdviAnalysis).where(
                    NdviAnalysis.field_id == field_id,
                    NdviAnalysis.status.in_(DONE),
                    NdviAnalysis.ndvi_source != "synthetic_cyclegan",
                    NdviAnalysis.ndvi_raster_path.is_not(None),
                )
            )
            if _has_file(a)
        ]
        if len(rows) < 2:
            raise ApiError(409, "Butuh minimal dua analisis selesai untuk lahan ini.", "drift_needs_two")
        rows.sort(key=lambda a: (recency(db, a), a.id))
        before, after = rows[-2], rows[-1]
    else:
        before, after = _side(db, f, from_id), _side(db, f, to_id)
    nb, tb, cb = placed_ndvi(db, before)
    na, ta, ca = placed_ndvi(db, after)
    aligned = tb is not None and ta is not None
    if aligned:
        na = align_to(na, ta, ca, nb.shape, tb, cb)
    elif na.shape != nb.shape:
        na = resize_to_match(na, nb.shape)
    valid_b = np.isfinite(nb)
    common = int((valid_b & np.isfinite(na)).sum())
    if common == 0:
        raise ApiError(409, "Kedua foto tidak bertumpang tindih", "no_overlap")
    overlap_pct = round(common / int(valid_b.sum()) * 100, 2)
    overlap_ha = round(common * pixel_area_m2(tb, cb, nb.shape[1], nb.shape[0]) / 10000, 4) if aligned else None
    warnings = [] if aligned else ["Foto tidak bergeoreferensi; perbandingan per piksel hanya perkiraan."]
    if overlap_pct < 50:
        warnings.append(
            f"Kedua foto hanya tumpang tindih {f'{overlap_pct:.1f}'.replace('.', ',')}% dari area; "
            "hasil hanya berlaku di bagian itu."
        )
    d = compute_ndvi_drift(nb, na, scheme_classes(db, after.scheme_id))
    for h in d["hotspots"]:
        h["bounds"] = _hotspot_bounds(h, tb, cb) if aligned else None
    return {
        "field_id": field_id,
        "from_analysis_id": before.id,
        "to_analysis_id": after.id,
        "aligned": aligned,
        "warning": " ".join(warnings) or None,
        "overlap_pct": overlap_pct,
        "overlap_ha": overlap_ha,
        **d,
    }


class BulkReanalyzeIn(BaseModel):
    field_ids: list[int] = PField(min_length=1, max_length=100)

    @field_validator("field_ids")
    @classmethod
    def _unique(cls, v: list[int]) -> list[int]:
        if len(set(v)) != len(v):
            raise ValueError("field_ids harus unik")
        return v


def _latest_source(db: Session, f: Field) -> Image | OrthoMosaic | None:
    """The source of the field's latest analysis, else its newest linked live photo or ortho."""
    a = db.get(NdviAnalysis, f.latest_analysis_id) if f.latest_analysis_id else None
    src = (
        db.get(Image, a.image_id)
        if a and a.image_id
        else db.get(OrthoMosaic, a.orthomosaic_id)
        if a and a.orthomosaic_id
        else None
    )
    if src is not None and src.deleted_at is None:
        return src
    linked = [
        *db.scalars(select(Image).where(Image.field_id == f.id, Image.deleted_at.is_(None))),
        *db.scalars(select(OrthoMosaic).where(OrthoMosaic.field_id == f.id, OrthoMosaic.deleted_at.is_(None))),
    ]
    return max(linked, key=lambda s: (s.captured_at or s.created_at, s.id), default=None)


@router.post("/bulk/reanalyze", status_code=202)
@limiter.limit("10/hour", key_func=user_key)
def bulk_reanalyze(
    request: Request,
    response: Response,
    body: BulkReanalyzeIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    queued, skipped = [], []

    def skip(fid: int, code: str, detail: str):
        skipped.append({"field_id": fid, "code": code, "detail": detail})

    for fid in body.field_ids:
        f = db.get(Field, fid)
        # missing, deleted, someone else's and admin-vs-farmer all look alike: no existence oracle
        if f is None or f.deleted_at is not None or f.owner_id != user.id:
            skip(fid, "forbidden", "Anda tidak memiliki akses ke lahan ini")
            continue
        latest = db.get(NdviAnalysis, f.latest_analysis_id) if f.latest_analysis_id else None
        if latest is not None and latest.ndvi_source == "real_multispectral":
            skip(fid, "real_ndvi", "NDVI terukur tidak diganti dengan estimasi.")
            continue
        src = _latest_source(db, f)
        if src is None or (isinstance(src, OrthoMosaic) and src.kind == "ndvi_real"):
            skip(fid, "no_source", "Belum ada foto untuk lahan ini.")
            continue
        col = NdviAnalysis.image_id if isinstance(src, Image) else NdviAnalysis.orthomosaic_id
        if db.scalar(
            select(NdviAnalysis.id)
            .where(NdviAnalysis.field_id == fid, col == src.id, NdviAnalysis.status.in_(("queued", "running")))
            .limit(1)
        ):
            skip(fid, "already_queued", "Analisis lahan ini sedang diproses.")
            continue
        try:
            a = queue_analysis(db, user, **({"image": src} if isinstance(src, Image) else {"ortho": src}), field_id=fid)
        except ApiError as e:
            skip(fid, e.code, e.detail)
            continue
        queued.append({"field_id": fid, "analysis_id": a.id})
    db.commit()
    return {"queued": queued, "skipped": skipped}
