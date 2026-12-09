"""POST /api/fields/import: GeoJSON, KML atau SHP (ZIP) menjadi petak milik user yang login."""

import csv
import io
import json
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import mapping
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.fields import CROP_RE, PHASE_RE, WIB, _check_links, filtered_fields, format_date_id
from app.db import get_db
from app.errors import ApiError
from app.models import Field, User
from app.processing.vector_io import parse_features
from app.services.insight import dominant_class, pct_sehat
from app.services.ratelimit import limiter, user_key
from app.services.sessions import get_current_user

router = APIRouter(prefix="/api/fields", tags=["Fields"])
log = logging.getLogger(__name__)
MAX_FILE = 10 * 1024 * 1024


@router.post("/import", status_code=status.HTTP_201_CREATED)
@limiter.limit("10/hour", key_func=user_key)
def import_fields(
    request: Request,
    response: Response,
    file: UploadFile = File(...),
    parent_field_id: int | None = Form(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Satu petak per fitur yang valid; fitur yang gagal dilaporkan per baris, sisanya tetap dibuat."""
    _check_links(db, current_user, {"parent_field_id": parent_field_id})
    data = file.file.read(MAX_FILE + 1)
    if len(data) > MAX_FILE:
        raise ApiError(413, f"Ukuran file melebihi batas {MAX_FILE // (1024 * 1024)} MB", "file_too_large")
    source, feats = parse_features(file.filename or "", data)
    created, errors, rows = [], [], []
    for f in feats:
        name = (f.name or f"Petak {f.index + 1}")[:100]
        if f.geom is None:
            errors.append({"index": f.index, "name": name, "code": f.error_code, "detail": f.error_detail})
            continue
        row = Field(
            owner_id=current_user.id,
            parent_field_id=parent_field_id,
            name=name,
            boundary=from_shape(f.geom, srid=4326),
            import_source=source,
        )
        db.add(row)
        rows.append((f.index, name, row))
    db.flush()
    for index, name, row in rows:
        db.refresh(row)
        created.append({"index": index, "id": row.id, "name": name, "area_ha": float(row.area_ha_polygon or 0)})
    db.commit()
    log.info("import %s: %d created, %d errors", source, len(created), len(errors))
    return {"import_source": source, "created": created, "errors": errors}


CSV_HEADER = [
    "ID",
    "Petak",
    "Lahan induk",
    "Luas (ha)",
    "Varietas",
    "Tanam",
    "Fase",
    "HST",
    "NDVI rata-rata",
    "Simpangan baku",
    "% Sehat",
    "Kelas dominan",
    "Analisis terakhir",
]


def _dec(v, nd) -> str:
    return "" if v is None else f"{float(v):.{nd}f}".replace(".", ",")


def _cell(v) -> str:
    """Text cell safe for Excel: a leading tab or CR, or a = + - @ after any leading whitespace, gets an apostrophe."""
    v = "" if v is None else str(v)
    return "'" + v if v[:1] in ("\t", "\r") or v.lstrip()[:1] in ("=", "+", "-", "@") else v


@router.get("/export")
@limiter.limit("20/hour", key_func=user_key)
def export_fields(
    request: Request,
    response: Response,
    format: str = Query(..., pattern=r"^(csv|geojson)$"),
    crop_type: str | None = Query(None, pattern=CROP_RE),
    growth_phase: str | None = Query(None, pattern=PHASE_RE),
    parent_field_id: int | None = Query(None, ge=0),
    q: str | None = Query(None, max_length=100),
    health_class: str | None = Query(None, max_length=30),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Petak milik sendiri (admin juga) dengan filter yang sama seperti daftar, tanpa paging."""
    fields, latest = filtered_fields(db, current_user, crop_type, growth_phase, parent_field_id, q, health_class)
    today = datetime.now(WIB).strftime("%Y%m%d")
    area = lambda f: f.manual_area_ha if f.manual_area_ha is not None else f.area_ha_polygon  # noqa: E731
    if format == "geojson":
        feats = []
        for f in fields:
            a, dom = latest[f.id], dominant_class(latest[f.id]["class_breakdown"])
            feats.append(
                {
                    "type": "Feature",
                    "geometry": f.boundary is not None and mapping(to_shape(f.boundary)) or None,
                    "properties": {
                        "id": f.id,
                        "name": f.name,
                        "parent_field_id": f.parent_field_id,
                        "area_ha": None if area(f) is None else float(area(f)),
                        "variety": f.variety,
                        "planting_date": f.planting_date and f.planting_date.isoformat(),
                        "growth_phase": f.growth_phase,
                        "ndvi_mean": None if a["ndvi_mean"] is None else float(a["ndvi_mean"]),
                        "dominant_class": dom and dom["class"],
                        "photo_date": a["photo_date"] and a["photo_date"].isoformat(),
                    },
                }
            )
        return Response(
            content=json.dumps({"type": "FeatureCollection", "features": feats}),
            media_type="application/geo+json",
            headers={"Content-Disposition": f'attachment; filename="sawahku-petak-{today}.geojson"'},
        )
    names = dict(
        db.execute(
            select(Field.id, Field.name).where(Field.id.in_({f.parent_field_id for f in fields if f.parent_field_id}))
        ).all()
    )
    today_wib = datetime.now(WIB).date()
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    w.writerow(CSV_HEADER)
    for f in fields:
        a = latest[f.id]
        bd, dom = a["class_breakdown"], dominant_class(a["class_breakdown"])
        pd = a["photo_date"] and a["photo_date"].astimezone(WIB)
        w.writerow(
            [
                f.id,
                _cell(f.name),
                _cell(names.get(f.parent_field_id)),
                _dec(area(f), 4),
                _cell(f.variety),
                format_date_id(f.planting_date) or "",
                _cell(f.growth_phase),
                (today_wib - f.planting_date).days if f.planting_date else "",
                _dec(a["ndvi_mean"], 4),
                _dec(a["ndvi_std"], 4),
                _dec(pct_sehat(bd), 2),
                _cell(dom and dom.get("label")),
                format_date_id(pd.date()) + pd.strftime(", %H.%M WIB") if pd else "",
            ]
        )
    return Response(
        content="﻿" + buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="sawahku-petak-{today}.csv"'},
    )
