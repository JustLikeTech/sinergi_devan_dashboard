"""Pydantic models for app/api/analyses.py."""

from __future__ import annotations

from pydantic import BaseModel


class AnalysisCreate(BaseModel):
    image_id: int | None = None
    orthomosaic_id: int | None = None
    ndvi_source: str = "synthetic_pix2pix"
    model_version_id: int | None = None
    field_id: int | None = None
    manual_area_ha: float | None = None
    tile_size_px: int | None = None
    user_thresholds: dict | None = None  # {class code: lower bound}, validated by queue_analysis


class ThresholdsPatch(BaseModel):
    lower_bounds: dict | None = None  # validated by validate_lower_bounds; null resets to scheme defaults


class AnalysisQueued(BaseModel):
    id: int
    status: str
