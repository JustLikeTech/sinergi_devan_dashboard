"""
app/schemas/image.py — Pydantic models untuk Image upload & response

Dipakai oleh app/api/images.py
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel


class ImageOut(BaseModel):
    """Response setelah upload berhasil"""
    id: int
    user_id: int
    field_id: int | None

    original_filename: str
    stored_filename: str
    file_size: int | None

    # GPS
    latitude: float | None
    longitude: float | None
    altitude: float | None

    # EXIF
    camera_model: str | None
    capture_date: str | None
    image_width: int | None
    image_height: int | None
    gimbal_pitch: float | None
    gimbal_yaw: float | None
    flight_altitude: float | None

    # Status
    auto_linked: str  # "true"/"false": the old frontend compares against the string
    metadata_status: str = "stripped"
    missing: list[str] = []  # Indonesian labels, recomputed from the stored row
    field_name: str | None = None  # nama field yang di-link (untuk display)

    # URL untuk akses gambar
    image_url: str
    ndvi_image_url: str | None = None   # URL colormap NDVI (jika tersedia)
    ndvi_classes: dict | None = None    # distribusi kelas NDVI dalam persen

    created_at: datetime

    model_config = {"from_attributes": True}
