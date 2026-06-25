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
from models import User, Field, Image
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


def derive_health(ndvi: float) -> str:
    """Derive health category aligned with 4 NDVI classes:
    dense ≥0.5 | moderate 0.2–0.5 | sparse 0.0–0.2 | non-veg <0.0
    """
    if ndvi >= 0.5:
        return "very_healthy"
    if ndvi >= 0.2:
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

    avg_ndvi = f.avg_ndvi if f.avg_ndvi is not None else 0.0
    yield_per_ha = f.yield_per_ha if f.yield_per_ha is not None else 0.0
    area_ha = calc_area_ha(coords)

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
        damage_percent=f.damage_percent or 0.0,
        last_monitoring=f.last_monitoring,
        damage_causes=damage_causes,
        coords=coords,
        weather=weather,
        area_ha=area_ha,
        total_yield=round(area_ha * yield_per_ha, 2),
        health_category=derive_health(avg_ndvi),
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

    # Cascade: hapus semua citra milik petak ini (record + file di disk),
    # supaya marker label-nya tidak muncul lagi saat frontend reload.
    images = db.query(Image).filter(Image.field_id == field_id).all()
    for img in images:
        if img.file_path and os.path.exists(img.file_path):
            try:
                os.remove(img.file_path)
            except OSError:
                pass
        db.delete(img)

    db.delete(f)
    db.commit()
    return None