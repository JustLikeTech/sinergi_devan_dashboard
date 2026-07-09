"""
routers/fields.py — CRUD endpoints untuk petak lahan

Endpoints:
    GET    /api/fields         → list fields (milik user yang login)
    GET    /api/fields/{id}    → get satu field
    POST   /api/fields         → buat field baru
    PUT    /api/fields/{id}    → update field
    DELETE /api/fields/{id}    → hapus field

Semua endpoint membutuhkan autentikasi (Bearer token).
User hanya bisa mengakses field miliknya sendiri.
"""

from __future__ import annotations

import json
import math
import os

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from database import get_db
from models import User, Field, Image, OrthoMosaic, SubPlot
from schemas.field import FieldCreate, FieldUpdate, FieldOut
from routers.auth import get_current_user

router = APIRouter(prefix="/api/fields", tags=["Fields"])


# ============================================================
# Helper functions
# ============================================================

def calc_area_ha(coords: list[list[float]]) -> float:
    """
    Hitung luas area dari koordinat polygon menggunakan Spherical Excess.
    Sama dengan calcAreaHa di app.js.
    coords: [[lat, lng], ...]
    Returns: luas dalam hektar
    """
    R = 6371000  # radius bumi dalam meter
    n = len(coords)
    if n < 3:
        return 0.0
    area = 0.0
    for i in range(n):
        j = (i + 1) % n
        lat1 = coords[i][0] * math.pi / 180
        lat2 = coords[j][0] * math.pi / 180
        dLng = (coords[j][1] - coords[i][1]) * math.pi / 180
        area += dLng * (2 + math.sin(lat1) + math.sin(lat2))
    area = abs(area * R * R / 2) / 10000
    return round(area, 4)


def derive_health(ndvi: float | None) -> str:
    """Derive health category using standard NDVI index:
    very_healthy >=0.66 | healthy 0.33-0.66 | less_healthy 0.0-0.33 | broken <0.0
    ndvi=None (e.g. a pure geometry/area-only Pen Tool mask with no NDVI
    source) must NOT silently default to a fake health reading - return a
    distinct "no_data" instead of coercing to 0.0's "less_healthy" bucket.
    """
    if ndvi is None:
        return "no_data"
    if ndvi >= 0.66:
        return "very_healthy"
    if ndvi >= 0.33:
        return "healthy"
    if ndvi >= 0.0:
        return "less_healthy"
    return "broken"


def field_to_out(f: Field) -> FieldOut:
    """
    Convert SQLAlchemy Field object ke FieldOut response.
    Parse JSON strings, hitung computed fields.
    """
    coords = json.loads(f.coords_json) if f.coords_json else []
    damage_causes = json.loads(f.damage_causes_json) if f.damage_causes_json else []
    weather = json.loads(f.weather_json) if f.weather_json else None

    # avg_ndvi stays None when there's genuinely no NDVI source (e.g. a pure
    # geometry/area-only Pen Tool mask on the base map) — coercing to 0.0
    # would misrepresent "no data" as a real (and alarmingly low) reading.
    avg_ndvi = f.avg_ndvi
    yield_per_ha = f.yield_per_ha if f.yield_per_ha is not None else 0.0
    area_ha = calc_area_ha(coords)
    damage_pct = f.damage_percent if f.damage_percent is not None else 0.0
    damaged_area_ha = round(area_ha * damage_pct / 100, 6)
    effective_area_ha = round(area_ha - damaged_area_ha, 6)
    ndvi_classification = json.loads(f.ndvi_class_json) if f.ndvi_class_json else None
    damage_hotspots = json.loads(f.damage_hotspots_json) if f.damage_hotspots_json else None

    return FieldOut(
        id=f.id,
        user_id=f.user_id,
        name=f.name,
        color=f.color,
        farmer=f.farmer,
        crop_type=f.crop_type,
        variety=f.variety,
        status=f.status,
        location=f.location,
        provinsi=f.provinsi,
        kabupaten=f.kabupaten,
        kecamatan=f.kecamatan,
        special_note=f.special_note,
        planted=f.planted,
        harvest=f.harvest,
        yield_per_ha=yield_per_ha,
        avg_ndvi=avg_ndvi,
        damage_percent=f.damage_percent,
        last_monitoring=f.last_monitoring,
        damage_causes=damage_causes,
        coords=coords,
        weather=weather,
        area_ha=area_ha,
        total_yield=round(area_ha * yield_per_ha, 2),
        health_category=derive_health(avg_ndvi),
        damaged_area_ha=damaged_area_ha,
        effective_area_ha=effective_area_ha,
        ndvi_classification=ndvi_classification,
        damage_hotspots=damage_hotspots,
        created_at=f.created_at,
        updated_at=f.updated_at,
    )


# ============================================================
# Endpoints
# ============================================================

@router.get("", response_model=list[FieldOut])
def list_fields(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Daftar semua petak milik user yang login.
    Admin bisa melihat semua petak (semua user).
    """
    if current_user.role == "admin":
        fields = db.query(Field).order_by(Field.id).all()
    else:
        fields = (
            db.query(Field)
            .filter(Field.user_id == current_user.id)
            .order_by(Field.id)
            .all()
        )
    return [field_to_out(f) for f in fields]


@router.get("/{field_id}", response_model=FieldOut)
def get_field(
    field_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Ambil satu petak berdasarkan ID."""
    f = db.query(Field).filter(Field.id == field_id).first()
    if not f:
        raise HTTPException(status_code=404, detail="Petak tidak ditemukan")
    if current_user.role != "admin" and f.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Akses ditolak")
    return field_to_out(f)


@router.post("", response_model=FieldOut, status_code=status.HTTP_201_CREATED)
def create_field(
    body: FieldCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Buat petak baru. Otomatis dikaitkan dengan user yang login."""
    f = Field(
        user_id=current_user.id,
        name=body.name,
        color=body.color,
        farmer=body.farmer,
        crop_type=body.crop_type,
        variety=body.variety,
        status=body.status,
        location=body.location,
        provinsi=body.provinsi,
        kabupaten=body.kabupaten,
        kecamatan=body.kecamatan,
        special_note=body.special_note,
        planted=body.planted,
        harvest=body.harvest,
        yield_per_ha=body.yield_per_ha,
        avg_ndvi=body.avg_ndvi,
        damage_percent=body.damage_percent,
        last_monitoring=body.last_monitoring,
        coords_json=json.dumps(body.coords),
        damage_causes_json=json.dumps(body.damage_causes),
        weather_json=json.dumps(body.weather.model_dump()) if body.weather else None,
    )
    db.add(f)
    db.commit()
    db.refresh(f)
    return field_to_out(f)


@router.put("/{field_id}", response_model=FieldOut)
def update_field(
    field_id: int,
    body: FieldUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update petak. Hanya field yang dikirim yang akan diubah."""
    f = db.query(Field).filter(Field.id == field_id).first()
    if not f:
        raise HTTPException(status_code=404, detail="Petak tidak ditemukan")
    if current_user.role != "admin" and f.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Akses ditolak")

    # Update hanya field yang dikirim (tidak None)
    update_data = body.model_dump(exclude_unset=True)

    # Handle JSON fields specially
    if "coords" in update_data:
        f.coords_json = json.dumps(update_data.pop("coords"))
    if "damage_causes" in update_data:
        f.damage_causes_json = json.dumps(update_data.pop("damage_causes"))
    if "weather" in update_data:
        w = update_data.pop("weather")
        f.weather_json = json.dumps(w) if w else None

    # Apply remaining simple fields
    for key, value in update_data.items():
        if hasattr(f, key):
            setattr(f, key, value)

    db.commit()
    db.refresh(f)
    return field_to_out(f)


def cascade_delete_field(field: Field, db: Session) -> None:
    """Hapus semua data turunan sebuah field: images (+file), subplots (+field
    hasil masking-nya, rekursif), orthomosaics (+file). Tidak commit — caller
    yang commit supaya bisa digabung dalam satu transaksi dengan delete field itu sendiri.
    """
    images = db.query(Image).filter(Image.field_id == field.id).all()
    for img in images:
        if img.file_path and os.path.exists(img.file_path):
            try:
                os.remove(img.file_path)
            except OSError:
                pass
        db.delete(img)

    # Subplot (pen tool) milik field ini — kalau sebuah subplot sudah
    # menghasilkan field turunan ("Daftar Petak" hasil masking), hapus juga
    # field turunan itu secara rekursif.
    for sp in db.query(SubPlot).filter(SubPlot.field_id == field.id).all():
        if sp.derived_field_id:
            derived = db.query(Field).filter(Field.id == sp.derived_field_id).first()
            if derived:
                cascade_delete_field(derived, db)
                db.delete(derived)
        db.delete(sp)

    ortho_dir = os.path.join(os.path.dirname(__file__), "..", "uploads", "ortho")
    for m in db.query(OrthoMosaic).filter(OrthoMosaic.field_id == field.id).all():
        for fname in (m.stored_filename, m.preview_filename):
            if fname:
                p = os.path.join(ortho_dir, fname)
                if os.path.exists(p):
                    try:
                        os.remove(p)
                    except OSError:
                        pass
        db.delete(m)


@router.delete("/{field_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_field(
    field_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Hapus petak."""
    f = db.query(Field).filter(Field.id == field_id).first()
    if not f:
        raise HTTPException(status_code=404, detail="Petak tidak ditemukan")
    if current_user.role != "admin" and f.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Akses ditolak")

    cascade_delete_field(f, db)
    db.delete(f)
    db.commit()
    return None