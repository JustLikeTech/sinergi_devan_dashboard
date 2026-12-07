"""
app/schemas/field.py — Pydantic models untuk Field CRUD

Dipakai oleh app/api/fields.py untuk validasi input dan format output.

Catatan:
  - coords, damageCauses, weather disimpan sebagai JSON di database
    tapi di-expose sebagai tipe Python native (list, dict) di schema.
  - areaHa, totalYield, healthCategory dihitung di server, bukan di client.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


# ---- Nested types (untuk weather) ----

class ForecastDay(BaseModel):
    date: str
    condition: str
    tempMin: float
    tempMax: float


class WeatherData(BaseModel):
    temp: float
    humidity: float
    rainfall: float
    condition: str
    forecast: list[ForecastDay] = []


# ---- Request: Create ----

class FieldCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    color: str = Field(default="#1D9E75", max_length=10)
    farmer: str | None = Field(default=None, max_length=100)
    crop_type: str = Field(default="rice", pattern=r"^(rice|edamame)$")
    variety: str | None = Field(default=None, max_length=50)
    status: str = Field(default="growing", pattern=r"^(growing|ready|harvest|persemaian|vegetatif_awal|vegetatif_akhir|reproduktif|pengisian|pematangan)$")

    # Lokasi
    location: str | None = Field(default=None, max_length=100)
    provinsi: str | None = Field(default=None, max_length=50)
    kabupaten: str | None = Field(default=None, max_length=50)
    kecamatan: str | None = Field(default=None, max_length=50)
    special_note: str | None = None

    # Tanggal
    planted: str | None = None
    harvest: str | None = None

    # Yield
    yield_per_ha: float = Field(default=6.0, ge=0, le=30)

    # NDVI & kondisi
    avg_ndvi: float = Field(default=0.70, ge=-1.0, le=1.0)
    damage_percent: float = Field(default=0.0, ge=0, le=100)
    last_monitoring: str | None = None
    damage_causes: list[str] = []

    # Koordinat (wajib)
    coords: list[list[float]] = Field(min_length=3)

    # Cuaca (opsional)
    weather: WeatherData | None = None


# ---- Request: Update (semua field opsional) ----

class FieldUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    color: str | None = Field(default=None, max_length=10)
    farmer: str | None = None
    crop_type: str | None = Field(default=None, pattern=r"^(rice|edamame)$")
    variety: str | None = None
    status: str | None = Field(default=None, pattern=r"^(growing|ready|harvest|persemaian|vegetatif_awal|vegetatif_akhir|reproduktif|pengisian|pematangan)$")

    location: str | None = None
    provinsi: str | None = None
    kabupaten: str | None = None
    kecamatan: str | None = None
    special_note: str | None = None

    planted: str | None = None
    harvest: str | None = None

    yield_per_ha: float | None = Field(default=None, ge=0, le=30)

    avg_ndvi: float | None = Field(default=None, ge=-1.0, le=1.0)
    damage_percent: float | None = Field(default=None, ge=0, le=100)
    last_monitoring: str | None = None
    damage_causes: list[str] | None = None

    coords: list[list[float]] | None = Field(default=None, min_length=3)

    weather: WeatherData | None = None


# ---- Response ----

class FieldOut(BaseModel):
    id: int
    user_id: int

    name: str
    color: str
    farmer: str | None
    crop_type: str
    variety: str | None
    status: str

    location: str | None
    provinsi: str | None
    kabupaten: str | None
    kecamatan: str | None
    special_note: str | None

    planted: str | None
    harvest: str | None

    yield_per_ha: float | None

    avg_ndvi: float | None
    damage_percent: float | None
    last_monitoring: str | None
    damage_causes: list[str]

    coords: list[list[float]]

    weather: WeatherData | None

    # Computed fields (dihitung server-side)
    area_ha: float
    total_yield: float
    health_category: str
    damaged_area_ha: float
    effective_area_ha: float
    ndvi_classification: dict[str, Any] | None
    damage_hotspots: list[dict[str, Any]] | None

    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}