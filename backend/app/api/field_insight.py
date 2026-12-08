"""
app/api/field_insight.py: per-field analysis history (included before `fields`)

    GET /api/fields/{id}/analyses    all analyses of the field (page, limit, status), newest queued first
    GET /api/fields/{id}/timeseries  completed analyses by photo date, CycleGAN included (ndvi_source)
    GET /api/fields/{id}/compare     two completed analyses of the field side by side (a, b)
"""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.analyses import DONE, _f, _list_item, analysis_out
from app.api.fields import get_owned_field
from app.db import get_db
from app.errors import ApiError
from app.models import Field, NdviAnalysis, User
from app.services.sessions import get_current_user

router = APIRouter(prefix="/api/fields", tags=["Field insight"])

Source = Literal["real_multispectral", "synthetic_pix2pix", "synthetic_cyclegan"]


@router.get("/{field_id}/analyses")
def field_analyses(field_id: int, request: Request, page: int = Query(1, ge=1, le=100000),
                   limit: int = Query(20, ge=1, le=100),
                   status: Literal["queued", "running", "completed", "completed_pct_only", "failed"] | None = None,
                   user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    get_owned_field(db, field_id, user, request=request)
    q = select(NdviAnalysis).where(NdviAnalysis.field_id == field_id)
    if status:
        q = q.where(NdviAnalysis.status == status)
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    q = q.order_by(NdviAnalysis.queued_at.desc(), NdviAnalysis.id.desc()).offset((page - 1) * limit).limit(limit)
    return {"items": [_list_item(a) for a in db.scalars(q)], "total": total}


@router.get("/{field_id}/timeseries")
def field_timeseries(field_id: int, request: Request, ndvi_source: Source | None = None,
                     user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    get_owned_field(db, field_id, user, request=request)
    rows = db.execute(text(
        "SELECT t.analysis_id, t.photo_date, t.ndvi_source, m.name AS model, t.ndvi_mean, t.damaged_pct,"
        " t.damaged_ha, t.class_breakdown FROM v_field_timeseries t"
        " JOIN ndvi_analyses a ON a.id = t.analysis_id LEFT JOIN model_versions m ON m.id = a.model_version_id"
        " WHERE t.field_id = :f AND (CAST(:s AS text) IS NULL OR t.ndvi_source = :s)"
        " ORDER BY t.photo_date, t.analysis_id"), {"f": field_id, "s": ndvi_source}).mappings()
    return {"field_id": field_id, "points": [
        {"analysis_id": r["analysis_id"], "photo_date": r["photo_date"], "ndvi_source": r["ndvi_source"],
         "model": r["model"], "ndvi_mean": _f(r["ndvi_mean"]), "damaged_pct": _f(r["damaged_pct"]),
         "damaged_ha": _f(r["damaged_ha"]),
         "classes": [{"class": c["class"], "pct": c.get("pct"), "ha": c.get("ha")}
                     for c in r["class_breakdown"] or []]} for r in rows]}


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
def field_compare(field_id: int, request: Request, a: int, b: int,
                  user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    f = get_owned_field(db, field_id, user, request=request)
    na, nb = _side(db, f, a), _side(db, f, b)
    ca = {c["class"]: c for c in na.class_breakdown or []}
    cb = {c["class"]: c for c in nb.class_breakdown or []}
    classes = []
    for code in [*cb, *(k for k in ca if k not in cb)]:  # b's scheme first, then a-only
        pa, pb = ca.get(code, {}).get("pct"), cb.get(code, {}).get("pct")
        classes.append({"class": code, "label": (cb.get(code) or ca[code]).get("label"),
                        "pct_a": pa, "pct_b": pb, "delta": _delta(pa, pb)})
    return {"a": analysis_out(db, na, user), "b": analysis_out(db, nb, user),
            "schemes_differ": na.scheme_id != nb.scheme_id,
            "diff": {"ndvi_mean": _delta(_f(na.ndvi_mean), _f(nb.ndvi_mean)),
                     "damaged_pct": _delta(_f(na.damaged_pct), _f(nb.damaged_pct)),
                     "damaged_ha": _delta(_f(na.damaged_ha), _f(nb.damaged_ha)), "classes": classes}}
