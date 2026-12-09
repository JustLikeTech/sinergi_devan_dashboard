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
from typing import Annotated, Any

from pydantic import AfterValidator, BaseModel, Field, field_validator

RANGE_MSG = "Koordinat di luar jangkauan: lintang -90 sampai 90, bujur -180 sampai 180."
_Num = Annotated[float, Field(allow_inf_nan=False)]


def _check_point(v: list[float], lat_first: bool) -> list[float]:
    lat, lng = v if lat_first else v[::-1]
    if not (-90 <= lat <= 90 and -180 <= lng <= 180):
        raise ValueError(RANGE_MSG)
    return v


# One [lat, lng] point: exactly two finite numbers inside the valid ranges.
Point = Annotated[
    list[_Num], Field(min_length=2, max_length=2), AfterValidator(lambda v: _check_point(v, lat_first=True))
]
# One GeoJSON [lng, lat] position, same rules.
LngLat = Annotated[
    list[_Num], Field(min_length=2, max_length=2), AfterValidator(lambda v: _check_point(v, lat_first=False))
]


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
    status: str = Field(
        default="growing",
        pattern=r"^(growing|ready|harvest|persemaian|vegetatif_awal|vegetatif_akhir|reproduktif|pengisian|pematangan)$",
    )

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

    # Hierarki dan kelompok
    parent_field_id: int | None = None
    farmer_group_id: int | None = None
    growth_phase: str | None = Field(default=None, pattern=r"^(vegetative|generative|ripening|other)$")
    village: str | None = Field(default=None, max_length=100)
    manual_area_ha: float | None = Field(default=None, gt=0, le=10000)

    # Koordinat (wajib)
    coords: list[Point] = Field(min_length=3)

    # Cuaca (opsional)
    weather: WeatherData | None = None


# ---- Request: Update (semua field opsional) ----


class FieldUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    color: str | None = Field(default=None, max_length=10)
    farmer: str | None = None
    crop_type: str | None = Field(default=None, pattern=r"^(rice|edamame)$")
    variety: str | None = None
    status: str | None = Field(
        default=None,
        pattern=r"^(growing|ready|harvest|persemaian|vegetatif_awal|vegetatif_akhir|reproduktif|pengisian|pematangan)$",
    )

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

    # Hierarki dan kelompok
    parent_field_id: int | None = None
    farmer_group_id: int | None = None
    growth_phase: str | None = Field(default=None, pattern=r"^(vegetative|generative|ripening|other)$")
    village: str | None = Field(default=None, max_length=100)
    manual_area_ha: float | None = Field(default=None, gt=0, le=10000)

    coords: list[Point] | None = Field(default=None, min_length=3)

    weather: WeatherData | None = None

    @field_validator("name", "crop_type", "coords")
    @classmethod
    def _not_null(cls, v):  # omit the key to leave it unchanged; null would hit a NOT NULL column
        if v is None:
            raise ValueError("tidak boleh kosong")
        return v


# ---- Response ----


class LatestOut(BaseModel):
    analysis_id: int
    ndvi_source: str | None
    ndvi_mean: float | None
    ndvi_std: float | None
    pct_sehat: float | None
    dominant_class: str | None
    dominant_label: str | None
    dominant_color: str | None
    damaged_pct: float | None
    damaged_ha: float | None
    area_source: str | None
    photo_date: datetime | None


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

    parent_field_id: int | None
    farmer_group_id: int | None
    growth_phase: str | None
    village: str | None
    manual_area_ha: float | None
    import_source: str | None
    is_lahan: bool
    days_after_planting: int | None
    latest: LatestOut | None
    summary: dict[str, Any] | None

    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class LineStringIn(BaseModel):
    type: str = Field(pattern=r"^LineString$")
    coordinates: list[LngLat] = Field(min_length=2)


class SplitIn(BaseModel):
    line: LineStringIn
