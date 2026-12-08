"""
app/schemas/subplot.py — Pydantic models untuk Pen Tool (sub-plot masking)

SubPlot = area yang digambar manual (point-by-point) oleh user di dalam
sebuah Field, dihitung terhadap raster NDVI analisis terakhir field tersebut untuk
inspeksi detail (luas + statistik NDVI area itu saja).
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.schemas.field import Point


class SubPlotCreate(BaseModel):
    plot_id: str | None = Field(default=None, max_length=100)
    coords: list[Point] = Field(min_length=3)
    create_petak: bool = False


class SubPlotOut(BaseModel):
    id: int
    field_id: int
    derived_field_id: int | None
    plot_id: str
    coords: list[list[float]]
    area_ha: float
    avg_ndvi: float | None
    damage_percent: float | None
    ndvi_classification: dict[str, Any] | None
    class_breakdown: list | None = None
    stats_analysis_id: int | None = None
    created_at: datetime

    model_config = {"from_attributes": True}
