"""
app/api/dashboard.py: farmer dashboard (own fields only, admin included) and group summary

    GET /api/dashboard/overview       totals, class areas, attention count, first 5 alerts
    GET /api/dashboard/map            GeoJSON of own fields with a boundary
    GET /api/dashboard/alerts         all alerts (R29)
    GET /api/dashboard/group/{id}     read-only group summary: no geometry, photos or contacts (R30)
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from geoalchemy2.shape import to_shape
from shapely.geometry import mapping
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.api.analyses import DONE, analysis_out
from app.api.groups import _member_out, group_for_member
from app.db import get_db
from app.models import FarmerGroupMember, Field, HealthClassScheme, Image, NdviAnalysis, OrthoMosaic, User
from app.processing.classify import scheme_classes
from app.services.insight import aggregate, alerts, dominant_class, latest_rows, pct_sehat
from app.services.sessions import get_current_user

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])


def _classes(db: Session):
    return scheme_classes(db, db.scalar(select(HealthClassScheme.id).where(HealthClassScheme.is_active)))


def _num(v):
    return None if v is None else float(v)


@router.get("/overview")
def overview(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = latest_rows(db, owner_id=user.id)
    agg = aggregate(rows, _classes(db))
    found = alerts(db, rows)
    v = db.execute(text("SELECT * FROM v_user_overview WHERE user_id = :u"), {"u": user.id}).mappings().one()
    yields = {
        f.id: f.yield_t_per_ha
        for f in db.scalars(
            select(Field).where(
                Field.owner_id == user.id, Field.deleted_at.is_(None), Field.yield_t_per_ha.is_not(None)
            )
        )
    }
    harvest = [
        float(r["field_area_ha"] or 0) * float(yields[r["field_id"]])
        for r in rows
        if r["is_leaf"] and r["field_id"] in yields
    ]
    return {
        "field_count": v["field_count"],
        "lahan_count": v["lahan_count"],
        "total_ha": _num(v["total_ha"]),
        "damaged_ha": _num(v["damaged_ha"]),
        "classes": agg["classes"],
        "pct_only_count": agg["pct_only_count"],
        "fields_needing_attention": len({a["field_id"] for a in found}),
        "latest_upload_at": v["latest_upload_at"],
        "latest_photo_date": v["latest_photo_date"],
        "estimated_harvest_t": round(sum(harvest), 2) if harvest else None,
        "alerts": found[:5],
    }


@router.get("/alerts")
def dashboard_alerts(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return {"items": alerts(db, latest_rows(db, owner_id=user.id))}


@router.get("/map")
def dashboard_map(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    fields = db.scalars(
        select(Field)
        .where(Field.owner_id == user.id, Field.deleted_at.is_(None), Field.boundary.is_not(None))
        .order_by(Field.id)
    ).all()
    latest = {r["field_id"]: r for r in latest_rows(db, owner_id=user.id)}
    wanted = [r["analysis_id"] for r in latest.values() if r["analysis_id"] is not None]
    overlays = {
        a.id: analysis_out(db, a, user)["overlay"]
        for a in db.scalars(select(NdviAnalysis).where(NdviAnalysis.id.in_(wanted)))
    }
    real: dict[int, dict | None] = {}
    for a in db.scalars(
        select(NdviAnalysis)
        .outerjoin(Image, Image.id == NdviAnalysis.image_id)
        .outerjoin(OrthoMosaic, OrthoMosaic.id == NdviAnalysis.orthomosaic_id)
        .where(
            NdviAnalysis.field_id.in_([f.id for f in fields]),
            NdviAnalysis.ndvi_source == "real_multispectral",
            NdviAnalysis.status.in_(DONE),
            NdviAnalysis.overlay_png_path.is_not(None),
        )
        .order_by(
            func.coalesce(Image.captured_at, OrthoMosaic.captured_at, NdviAnalysis.queued_at).desc(),
            NdviAnalysis.id.desc(),
        )
    ):
        if a.field_id not in real:
            real[a.field_id] = analysis_out(db, a, user)["overlay"]
    features = []
    for f in fields:
        r = latest[f.id]
        dom = dominant_class(r["class_breakdown"])
        features.append(
            {
                "type": "Feature",
                "geometry": mapping(to_shape(f.boundary)),
                "properties": {
                    "id": f.id,
                    "name": f.name,
                    "parent_field_id": f.parent_field_id,
                    "is_leaf": r["is_leaf"],
                    "analysis_id": r["analysis_id"],
                    "dominant_class": dom["class"] if dom else None,
                    "label": dom["label"] if dom else "Belum dianalisis",
                    "color": dom["color"] if dom else None,
                    "ndvi_mean": _num(r["ndvi_mean"]),
                    "damaged_pct": _num(r["damaged_pct"]),
                    "photo_date": r["photo_date"],
                    "overlay": overlays.get(r["analysis_id"]),
                    "real_overlay": real.get(f.id),
                },
            }
        )
    return {"type": "FeatureCollection", "features": features}


@router.get("/group/{group_id}")
def group_summary(
    group_id: int, request: Request, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    group_for_member(db, group_id, user, request)
    v = db.execute(text("SELECT * FROM v_group_overview WHERE group_id = :g"), {"g": group_id}).mappings().one()
    rows = latest_rows(db, group_id=group_id)
    agg = aggregate(rows, _classes(db))
    owners = {u.id: u.username for u in db.scalars(select(User).where(User.id.in_({r["owner_id"] for r in rows})))}
    members = db.execute(
        select(FarmerGroupMember, User)
        .join(User, User.id == FarmerGroupMember.user_id)
        .where(FarmerGroupMember.group_id == group_id, User.deleted_at.is_(None))
        .order_by(FarmerGroupMember.joined_at, User.id)
    ).all()
    return {
        "group_id": group_id,
        "field_count": v["field_count"],
        "lahan_count": v["lahan_count"],
        "total_ha": _num(v["total_ha"]),
        "damaged_ha": _num(v["damaged_ha"]),
        "fields_flagged": len({a["field_id"] for a in alerts(db, rows)}),
        "latest_photo_date": v["latest_photo_date"],
        "latest_upload_at": v["latest_upload_at"],
        "classes": agg["classes"],
        "pct_only_count": agg["pct_only_count"],
        "fields": [
            {
                "field_id": r["field_id"],
                "name": r["name"],
                "owner_username": owners[r["owner_id"]],
                "area_ha": _num(r["field_area_ha"]),
                "dominant_class": (dominant_class(r["class_breakdown"]) or {}).get("class"),
                "pct_sehat": pct_sehat(r["class_breakdown"]),
                "damaged_pct": _num(r["damaged_pct"]),
                "photo_date": r["photo_date"],
            }
            for r in rows
            if r["is_leaf"]
        ],
        "members": [_member_out(m, u) for m, u in members],
    }
