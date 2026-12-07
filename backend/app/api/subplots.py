"""
app/api/subplots.py — Pen Tool: draw a sub-region inside a Field, crop it
out of that field's RGB + NDVI rasters, save the result.

Every saved sub-plot also spawns its own Field row ("Daftar Petak" entry,
parent_field_id = the source field) with real, pixel-precise stats AND its
own cropped RGB/NDVI imagery — so masking a big multi-plot orthomosaic into
individual plots gives each plot real, viewable imagery of just its own shape.
The NDVI crop is recorded as the derived field's own NDVI analysis; the RGB
crop as its own RGB orthomosaic.

Endpoints:
    POST   /api/fields/{field_id}/subplots  → draw + crop + save a sub-plot
    GET    /api/fields/{field_id}/subplots  → list sub-plots for a field
    DELETE /api/subplots/{subplot_id}       → delete a sub-plot (+ derived field)
"""

from __future__ import annotations

import os

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.services.sessions import get_current_user
from app.api.fields import (bounds_to_geom, cascade_delete_field, coords_to_geom, geom_to_coords,
                            get_owned_field, save_analysis)
from app.api.orthomosaic import _new_mosaic, crop_tif_to_polygon
from app.config import upload_dir
from app.db import get_db
from app.models import Field, ModelVersion, NdviAnalysis, OrthoMosaic, SubPlot, User
from app.schemas.subplot import SubPlotCreate, SubPlotOut

router = APIRouter(tags=["SubPlots"])


def _to_out(s: SubPlot) -> SubPlotOut:
    stats = s.stats or {}
    return SubPlotOut(
        id=s.id,
        field_id=s.field_id,
        derived_field_id=stats.get("derived_field_id"),
        plot_id=s.name,
        coords=geom_to_coords(s.geom),
        area_ha=float(s.area_ha or 0.0),
        avg_ndvi=stats.get("avg_ndvi"),
        damage_percent=stats.get("damage_percent"),
        ndvi_classification=stats.get("ndvi_classification"),
        created_at=s.created_at,
    )


def _ndvi_classification(stats: dict) -> dict:
    return {key: {"pct": stats[key], "ha": stats[key + "_ha"]}
            for key in ("non_veg", "sparse", "moderate", "dense")}


def _latest(db: Session, model, *where):
    return db.scalars(select(model).where(*where).order_by(model.created_at.desc()).limit(1)).first()


def _ndvi_source(db: Session, field_id: int) -> tuple[str, OrthoMosaic | NdviAnalysis] | None:
    """Newest NDVI raster of a field: an uploaded NDVI orthomosaic or a georeferenced analysis
    (single photo / earlier crop). Returns (absolute tif path, source row)."""
    mosaic = _latest(db, OrthoMosaic, OrthoMosaic.field_id == field_id,
                     OrthoMosaic.kind == "ndvi_real", OrthoMosaic.deleted_at.is_(None))
    analysis = _latest(db, NdviAnalysis, NdviAnalysis.field_id == field_id,
                       NdviAnalysis.ndvi_geotiff_path.is_not(None))
    src = max((r for r in (mosaic, analysis) if r), key=lambda r: r.created_at, default=None)
    if src is None:
        return None
    path = src.storage_path if isinstance(src, OrthoMosaic) else src.ndvi_geotiff_path
    return os.path.join(upload_dir(), path), src


@router.post("/api/fields/{field_id}/subplots", response_model=SubPlotOut, status_code=status.HTTP_201_CREATED)
def create_subplot(
    field_id: int,
    body: SubPlotCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    field = get_owned_field(db, field_id, current_user, write=True)

    ndvi_source = _ndvi_source(db, field_id)
    rgb_mosaic = _latest(db, OrthoMosaic, OrthoMosaic.field_id == field_id,
                         OrthoMosaic.kind == "rgb", OrthoMosaic.deleted_at.is_(None))

    written_paths: list[str] = []

    try:
        stats = None
        ndvi_crop = None
        rgb_crop = None

        if ndvi_source:
            # Crop NDVI out of the source raster — real cropped GeoTIFF +
            # preview PNG saved to disk, plus pixel-precise stats computed
            # from that exact crop.
            ndvi_crop = crop_tif_to_polygon(ndvi_source[0], body.coords, "ndvi")
            written_paths += [ndvi_crop["tif_path"], ndvi_crop["preview_path"]]
            stats = ndvi_crop["ndvi_stats"]

            # Crop RGB too, if the parent field has one — gives the masked
            # plot its own real visual imagery, not just an NDVI colormap.
            if rgb_mosaic:
                rgb_crop = crop_tif_to_polygon(os.path.join(upload_dir(), rgb_mosaic.storage_path),
                                               body.coords, "rgb")
                written_paths += [rgb_crop["tif_path"], rgb_crop["preview_path"]]
        # else: no NDVI raster at all for this field (e.g. masking directly on
        # the base map, or a field with no imagery yet) — fall back to pure
        # geometry, like Google Maps' "ukur luas": just the drawn shape's
        # real area (PostGIS), no NDVI stats, no fake health reading.

        count = db.query(SubPlot).filter(SubPlot.field_id == field_id).count()
        plot_id = (body.plot_id or "").strip() or f"Area {count + 1}"

        # Sub-plot masking doubles as plot extraction: spawn a real Field
        # (child of the source field) from this exact drawn shape. Farmer/
        # location are inherited from the parent field.
        derived_field = Field(
            owner_id=current_user.id,
            parent_field_id=field.id,
            name=plot_id,
            color="#888888",
            farmer_name=field.farmer_name,
            crop_type=field.crop_type,
            location_label=field.location_label,
            province=field.province,
            regency=field.regency,
            district=field.district,
            yield_t_per_ha=(max(1.0, round(stats["avg_ndvi"] * 8.5, 1)) if stats else field.yield_t_per_ha),
            boundary=coords_to_geom(body.coords),
            import_source="manual",
        )
        db.add(derived_field)
        db.flush()  # assign derived_field.id without committing yet

        # The crops become this derived field's OWN imagery, independent of the source raster.
        if ndvi_crop:
            src = ndvi_source[1]
            is_mosaic = isinstance(src, OrthoMosaic)
            model = None if is_mosaic or not src.model_version_id else db.get(ModelVersion, src.model_version_id)
            save_analysis(
                db, user_id=current_user.id, field=derived_field,
                ndvi_source="real_multispectral" if is_mosaic else src.ndvi_source,
                model_name=model.name if model else None, stats=stats,
                image_id=None if is_mosaic else src.image_id,
                orthomosaic_id=src.id if is_mosaic else src.orthomosaic_id,
                area_ha=stats["field_area_ha"], area_source="field_polygon",
                ndvi_geotiff_path=ndvi_crop["stored_name"], overlay_png_path=ndvi_crop["preview_name"],
                overlay_bounds=bounds_to_geom(ndvi_crop["bounds"]))
        if rgb_crop:
            db.add(_new_mosaic(current_user.id, derived_field.id, "rgb", f"{plot_id} (RGB)", rgb_crop))

        row = SubPlot(
            field_id=field_id,
            created_by=current_user.id,
            name=plot_id,
            geom=coords_to_geom(body.coords),
            stats={
                "derived_field_id": derived_field.id,  # no column for it in BSD v0.4
                "avg_ndvi": stats["avg_ndvi"] if stats else None,
                "damage_percent": stats["non_veg"] if stats else None,
                "ndvi_classification": _ndvi_classification(stats) if stats else None,
            },
        )
        db.add(row)
        db.commit()
        db.refresh(row)
    except HTTPException:
        db.rollback()
        for p in written_paths:
            if os.path.exists(p):
                os.remove(p)
        raise
    except Exception as exc:
        db.rollback()
        for p in written_paths:
            if os.path.exists(p):
                os.remove(p)
        raise HTTPException(500, f"Gagal menyimpan area masking: {exc}")

    return _to_out(row)


@router.get("/api/fields/{field_id}/subplots", response_model=list[SubPlotOut])
def list_subplots(
    field_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    get_owned_field(db, field_id, current_user, write=True)  # owner only, as before
    rows = (
        db.query(SubPlot)
        .filter(SubPlot.field_id == field_id)
        .order_by(SubPlot.created_at.asc(), SubPlot.id.asc())
        .all()
    )
    return [_to_out(r) for r in rows]


@router.delete("/api/subplots/{subplot_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_subplot(
    subplot_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    row = db.query(SubPlot).filter(
        SubPlot.id == subplot_id,
        SubPlot.created_by == current_user.id,
    ).first()
    if not row:
        raise HTTPException(404, "Area masking tidak ditemukan")

    derived_id = (row.stats or {}).get("derived_field_id")
    derived = db.get(Field, derived_id) if derived_id else None
    if derived and derived.deleted_at is None:
        cascade_delete_field(derived, db)

    db.delete(row)
    db.commit()
