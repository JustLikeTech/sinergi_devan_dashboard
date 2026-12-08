"""POST /api/fields/import: GeoJSON, KML atau SHP (ZIP) menjadi petak milik user yang login."""

import logging

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile, status
from geoalchemy2.shape import from_shape
from sqlalchemy.orm import Session

from app.api.fields import _check_links
from app.db import get_db
from app.errors import ApiError
from app.models import Field, User
from app.processing.vector_io import parse_features
from app.services.ratelimit import limiter, user_key
from app.services.sessions import get_current_user

router = APIRouter(prefix="/api/fields", tags=["Fields"])
log = logging.getLogger(__name__)
MAX_FILE = 10 * 1024 * 1024


@router.post("/import", status_code=status.HTTP_201_CREATED)
@limiter.limit("10/hour", key_func=user_key)
def import_fields(request: Request, response: Response, file: UploadFile = File(...),
                  parent_field_id: int | None = Form(None),
                  current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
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
        row = Field(owner_id=current_user.id, parent_field_id=parent_field_id, name=name,
                    boundary=from_shape(f.geom, srid=4326), import_source=source)
        db.add(row)
        rows.append((f.index, name, row))
    db.flush()
    for index, name, row in rows:
        db.refresh(row)
        created.append({"index": index, "id": row.id, "name": name, "area_ha": float(row.area_ha_polygon or 0)})
    db.commit()
    log.info("import %s: %d created, %d errors", source, len(created), len(errors))
    return {"import_source": source, "created": created, "errors": errors}
