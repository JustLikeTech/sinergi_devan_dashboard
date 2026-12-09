"""
app/api/subplots.py — Pen Tool: draw a zone inside a Field and read its NDVI stats from the field's
latest analysis (the pipeline's ndvi.npy). A zone is geometry first: without a georeferenced latest
analysis it is saved with an area and no stats.

    POST   /api/fields/{field_id}/subplots  -> draw a zone (create_petak: also a child Field)
    GET    /api/fields/{field_id}/subplots  -> list zones; the owner's GET refreshes stale stats
    DELETE /api/subplots/{subplot_id}       -> delete a zone (a Petak made from it stays)
"""

from __future__ import annotations

import logging

import numpy as np
from fastapi import APIRouter, Depends, Request, Response, status
from geoalchemy2.shape import to_shape
from pyproj import Transformer
from rasterio.features import geometry_mask
from shapely.ops import transform as shp_transform
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.fields import coords_to_geom, geom_to_coords, get_owned_field, old_classification
from app.db import get_db
from app.errors import ApiError
from app.models import Field, NdviAnalysis, SubPlot, User
from app.processing.classify import breakdown, scheme_classes
from app.processing.inference import PipelineError
from app.processing.pipeline import placed_ndvi
from app.schemas.subplot import SubPlotCreate, SubPlotOut
from app.services.ratelimit import limiter, user_key
from app.services.sessions import get_current_user

router = APIRouter(tags=["SubPlots"])
log = logging.getLogger(__name__)


def _to_out(s: SubPlot) -> SubPlotOut:
    stats = s.stats or {}
    rows = stats.get("class_breakdown")
    return SubPlotOut(
        id=s.id,
        field_id=s.field_id,
        derived_field_id=stats.get("derived_field_id"),
        plot_id=s.name,
        coords=geom_to_coords(s.geom),
        area_ha=float(s.area_ha or 0.0),
        avg_ndvi=stats.get("ndvi_mean"),
        damage_percent=stats.get("damaged_pct"),
        ndvi_classification=old_classification(rows),
        class_breakdown=rows,
        stats_analysis_id=s.stats_analysis_id,
        created_at=s.created_at,
    )


def _zone_stats(db: Session, zone: SubPlot, latest_id: int | None) -> dict:
    """Stats of the zone on the latest analysis; the pure-geometry keys are None when the analysis has
    no georeferenced raster, the raster is gone, or no valid pixel falls in the zone."""
    out = {"class_breakdown": None, "ndvi_mean": None, "damaged_pct": None, "damaged_ha": None, "valid_pixels": None}
    a = db.get(NdviAnalysis, latest_id) if latest_id else None
    if a is None:
        return out
    try:
        ndvi, transform, crs = placed_ndvi(db, a)
    except ApiError:
        log.warning("zone %s: raster of analysis %s is missing", zone.id, a.id)
        return out
    if transform is None:
        return out
    to_grid = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    inside = geometry_mask(
        [shp_transform(to_grid.transform, to_shape(zone.geom))], out_shape=ndvi.shape, transform=transform, invert=True
    )
    valid = inside & np.isfinite(ndvi)
    try:
        bd = breakdown(ndvi, valid, scheme_classes(db, a.scheme_id, a.user_thresholds), float(zone.area_ha))
    except PipelineError:  # no valid pixel in the zone
        return out
    out.update(
        class_breakdown=bd.rows,
        ndvi_mean=round(bd.stats["mean"], 4),
        damaged_pct=bd.damaged_pct,
        damaged_ha=bd.damaged_ha,
        valid_pixels=bd.valid_pixels,
    )
    return out


def _apply_stats(db: Session, zone: SubPlot, latest_id: int | None) -> None:
    keep = (zone.stats or {}).get("derived_field_id")
    zone.stats = {**_zone_stats(db, zone, latest_id), "derived_field_id": keep}
    zone.stats_analysis_id = latest_id


@router.post("/api/fields/{field_id}/subplots", response_model=SubPlotOut, status_code=status.HTTP_201_CREATED)
@limiter.limit("60/hour", key_func=user_key)
def create_subplot(
    request: Request,
    response: Response,
    field_id: int,
    body: SubPlotCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    field = get_owned_field(db, field_id, current_user, write=True)
    shape = to_shape(coords_to_geom(body.coords))
    if not shape.is_valid or shape.area == 0:
        raise ApiError(422, "Bentuk area tidak valid", "invalid_zone")
    if not shape.intersects(to_shape(field.boundary)):
        raise ApiError(422, "Area harus berada di dalam petak", "outside_field")

    count = db.query(SubPlot).filter(SubPlot.field_id == field_id).count()
    name = (body.plot_id or "").strip() or f"Area {count + 1}"
    derived_id = None
    if body.create_petak:  # a zone becomes a Petak: a child Field with the zone's boundary, no imagery
        petak = Field(
            owner_id=current_user.id,
            parent_field_id=field.id,
            name=name,
            color="#888888",
            farmer_name=field.farmer_name,
            crop_type=field.crop_type,
            location_label=field.location_label,
            province=field.province,
            regency=field.regency,
            district=field.district,
            yield_t_per_ha=field.yield_t_per_ha,
            boundary=coords_to_geom(body.coords),
            import_source="manual",
        )
        db.add(petak)
        db.flush()
        derived_id = petak.id
    row = SubPlot(
        field_id=field_id,
        created_by=current_user.id,
        name=name,
        geom=coords_to_geom(body.coords),
        stats={"derived_field_id": derived_id},
    )
    db.add(row)
    db.flush()
    db.refresh(row)  # area_ha is a generated column
    _apply_stats(db, row, field.latest_analysis_id)
    db.commit()
    db.refresh(row)
    return _to_out(row)


@router.get("/api/fields/{field_id}/subplots", response_model=list[SubPlotOut])
def list_subplots(
    field_id: int, request: Request, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    field = get_owned_field(db, field_id, current_user, request=request)
    rows = db.scalars(
        select(SubPlot).where(SubPlot.field_id == field_id).order_by(SubPlot.created_at, SubPlot.id)
    ).all()
    if field.owner_id == current_user.id:  # an admin's read never writes
        stale = [r for r in rows if r.stats_analysis_id != field.latest_analysis_id]
        for r in stale:
            _apply_stats(db, r, field.latest_analysis_id)
        if stale:
            db.commit()
    return [_to_out(r) for r in rows]


@router.delete("/api/subplots/{subplot_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_subplot(subplot_id: int, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.scalar(select(SubPlot).where(SubPlot.id == subplot_id, SubPlot.created_by == current_user.id))
    if row is None:
        raise ApiError(404, "Area masking tidak ditemukan", "not_found")
    db.delete(row)
    db.commit()
