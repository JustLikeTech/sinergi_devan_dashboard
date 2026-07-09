"""
routers/subplots.py — Pen Tool: draw a sub-region inside a Field, crop it
out of that field's RGB + NDVI orthomosaics, save the result.

Every saved sub-plot also spawns its own independent Field row ("Daftar
Petak" entry) with real, pixel-precise stats AND its own cropped RGB/NDVI
imagery — so masking a big multi-plot orthomosaic into individual plots
gives each plot real, viewable imagery of just its own shape, independent
of the full source orthomosaic.

Endpoints:
    POST   /api/fields/{field_id}/subplots  → draw + crop + save a sub-plot
    GET    /api/fields/{field_id}/subplots  → list sub-plots for a field
    DELETE /api/subplots/{subplot_id}       → delete a sub-plot (+ derived field)
"""

from __future__ import annotations

import json
import os

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from database import get_db
from models import Field, OrthoMosaic, SubPlot, User
from routers.auth import get_current_user
from routers.fields import cascade_delete_field
from routers.orthomosaic import crop_tif_to_polygon, ORTHO_DIR, _calc_area_ha
from schemas.subplot import SubPlotCreate, SubPlotOut

router = APIRouter(tags=["SubPlots"])


def _to_out(s: SubPlot) -> SubPlotOut:
    return SubPlotOut(
        id=s.id,
        field_id=s.field_id,
        derived_field_id=s.derived_field_id,
        plot_id=s.plot_id,
        coords=json.loads(s.coords_json),
        area_ha=s.area_ha or 0.0,
        avg_ndvi=s.avg_ndvi,
        damage_percent=s.damage_percent,
        ndvi_classification=json.loads(s.ndvi_class_json) if s.ndvi_class_json else None,
        created_at=s.created_at,
    )


def _ndvi_class_json(stats: dict) -> str:
    return json.dumps({
        "non_veg":  {"pct": stats["non_veg"],  "ha": stats["non_veg_ha"]},
        "sparse":   {"pct": stats["sparse"],   "ha": stats["sparse_ha"]},
        "moderate": {"pct": stats["moderate"], "ha": stats["moderate_ha"]},
        "dense":    {"pct": stats["dense"],    "ha": stats["dense_ha"]},
    })


@router.post("/api/fields/{field_id}/subplots", response_model=SubPlotOut, status_code=status.HTTP_201_CREATED)
def create_subplot(
    field_id: int,
    body: SubPlotCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    field = db.query(Field).filter(
        Field.id == field_id,
        Field.user_id == current_user.id,
    ).first()
    if not field:
        raise HTTPException(404, "Petak tidak ditemukan")

    ndvi_mosaic = (
        db.query(OrthoMosaic)
        .filter(OrthoMosaic.field_id == field_id, OrthoMosaic.mosaic_type == "ndvi")
        .order_by(OrthoMosaic.created_at.desc())
        .first()
    )
    rgb_mosaic = (
        db.query(OrthoMosaic)
        .filter(OrthoMosaic.field_id == field_id, OrthoMosaic.mosaic_type == "rgb")
        .order_by(OrthoMosaic.created_at.desc())
        .first()
    )

    written_paths: list[str] = []

    try:
        stats = None
        ndvi_crop = None
        rgb_crop = None

        if ndvi_mosaic:
            # Crop NDVI out of the source raster — real cropped GeoTIFF +
            # preview PNG saved to disk, plus pixel-precise stats computed
            # from that exact crop.
            ndvi_tif_path = os.path.join(ORTHO_DIR, ndvi_mosaic.stored_filename)
            ndvi_crop = crop_tif_to_polygon(ndvi_tif_path, body.coords, "ndvi")
            written_paths += [ndvi_crop["tif_path"], ndvi_crop["preview_path"]]
            stats = ndvi_crop["ndvi_stats"]

            # Crop RGB too, if the parent field has one — gives the masked
            # plot its own real visual imagery, not just an NDVI colormap.
            if rgb_mosaic:
                rgb_tif_path = os.path.join(ORTHO_DIR, rgb_mosaic.stored_filename)
                rgb_crop = crop_tif_to_polygon(rgb_tif_path, body.coords, "rgb")
                written_paths += [rgb_crop["tif_path"], rgb_crop["preview_path"]]
        # else: no NDVI ortho at all for this field (e.g. masking directly on
        # the base map, or a field with no imagery yet) — fall back to pure
        # geometry, like Google Maps' "ukur luas": just the drawn shape's
        # real area, no NDVI stats, no fake health reading.

        count = db.query(SubPlot).filter(SubPlot.field_id == field_id).count()
        plot_id = (body.plot_id or "").strip() or f"Area {count + 1}"
        area_ha = stats["field_area_ha"] if stats else _calc_area_ha(body.coords)

        # Sub-plot masking doubles as plot extraction: spawn a real, independent
        # Field ("Daftar Petak" entry) from this exact drawn shape. Farmer/
        # location are inherited from the parent field (same real orthomosaic,
        # same real place) rather than left blank — adjustable later via the
        # normal edit-petak flow.
        derived_field = Field(
            user_id=current_user.id,
            name=plot_id,
            color="#888888",
            farmer=field.farmer,
            crop_type=field.crop_type,
            location=field.location,
            provinsi=field.provinsi,
            kabupaten=field.kabupaten,
            kecamatan=field.kecamatan,
            yield_per_ha=(max(1.0, round(stats["avg_ndvi"] * 8.5, 1)) if stats else field.yield_per_ha),
            avg_ndvi=(stats["avg_ndvi"] if stats else None),
            damage_percent=(stats["non_veg"] if stats else None),
            coords_json=json.dumps(body.coords),
            ndvi_class_json=(_ndvi_class_json(stats) if stats else None),
            damage_hotspots_json=(json.dumps(stats.get("damage_hotspots") or []) if stats else None),
        )
        db.add(derived_field)
        db.flush()  # assign derived_field.id without committing yet

        # Register the cropped rasters as this derived field's OWN orthomosaics
        # — so selecting it in "Daftar Petak" shows its own cropped RGB/NDVI
        # imagery, independent of the full source orthomosaic.
        if ndvi_crop:
            db.add(OrthoMosaic(
                user_id=current_user.id,
                field_id=derived_field.id,
                name=f"{plot_id} (NDVI)",
                mosaic_type="ndvi",
                stored_filename=ndvi_crop["stored_name"],
                preview_filename=ndvi_crop["preview_name"],
                bounds_json=json.dumps(ndvi_crop["bounds"]),
                width=ndvi_crop["width"],
                height=ndvi_crop["height"],
            ))
        if rgb_crop:
            db.add(OrthoMosaic(
                user_id=current_user.id,
                field_id=derived_field.id,
                name=f"{plot_id} (RGB)",
                mosaic_type="rgb",
                stored_filename=rgb_crop["stored_name"],
                preview_filename=rgb_crop["preview_name"],
                bounds_json=json.dumps(rgb_crop["bounds"]),
                width=rgb_crop["width"],
                height=rgb_crop["height"],
            ))

        row = SubPlot(
            field_id=field_id,
            user_id=current_user.id,
            derived_field_id=derived_field.id,
            plot_id=plot_id,
            coords_json=json.dumps(body.coords),
            area_ha=area_ha,
            avg_ndvi=(stats["avg_ndvi"] if stats else None),
            damage_percent=(stats["non_veg"] if stats else None),
            ndvi_class_json=(_ndvi_class_json(stats) if stats else None),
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
    field = db.query(Field).filter(
        Field.id == field_id,
        Field.user_id == current_user.id,
    ).first()
    if not field:
        raise HTTPException(404, "Petak tidak ditemukan")

    rows = (
        db.query(SubPlot)
        .filter(SubPlot.field_id == field_id)
        .order_by(SubPlot.created_at.asc())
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
        SubPlot.user_id == current_user.id,
    ).first()
    if not row:
        raise HTTPException(404, "Area masking tidak ditemukan")

    if row.derived_field_id:
        derived = db.query(Field).filter(Field.id == row.derived_field_id).first()
        if derived:
            cascade_delete_field(derived, db)  # juga hapus file ortomosaik hasil crop
            db.delete(derived)

    db.delete(row)
    db.commit()
