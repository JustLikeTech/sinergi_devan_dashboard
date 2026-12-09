"""Pydantic models for app/api/batches.py."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class BatchCreate(BaseModel):
    field_id: int | None = None
    settings: dict | None = None  # validated by hand: unknown keys give invalid_settings, not a generic 422


class BatchSettingsPatch(BaseModel):
    settings: dict


class BatchCreated(BaseModel):
    id: int
    code: str
    status: str
    settings: dict


class BatchFileOut(BaseModel):
    id: int
    file: str
    format: str = "JPEG"
    size: int
    camera: str | None
    captured_at: datetime | None
    lat: float | None  # exact: owner/admin responses only, never logged
    lng: float | None
    altitude_rel_m: float | None
    gimbal_pitch_deg: float | None
    gsd_cm: float | None
    metadata_status: str
    missing: list[str]
    flags: list[str]
    analysis_id: int | None
    analysis_status: str | None


class BatchSummary(BaseModel):
    files: int
    total_mb: float
    coverage_ha: float
    estimated_seconds: int


class BatchOut(BatchCreated):
    field_id: int | None
    file_count: int
    total_bytes: int
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    stage: str
    files: list[BatchFileOut]
    summary: BatchSummary


class BatchStarted(BaseModel):
    id: int
    status: str
    queued: int
