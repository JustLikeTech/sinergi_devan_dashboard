"""Drone photos, upload batches, orthomosaics and camera profiles (BSD 2.3)."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    CHAR,
    BigInteger,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Numeric,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, IdPk, Timestamps, enum_check

EMPTY_JSONB = text("'{}'::jsonb")


class UploadBatch(IdPk, Base):
    __tablename__ = "upload_batches"
    __table_args__ = (
        enum_check(
            "upload_batches",
            "status",
            "uploading",
            "validating",
            "queued",
            "processing",
            "completed",
            "partly_failed",
            "failed",
        ),
    )

    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    field_id: Mapped[int | None] = mapped_column(ForeignKey("fields.id"), index=True)
    code: Mapped[str]
    status: Mapped[str] = mapped_column(server_default="uploading")
    file_count: Mapped[int] = mapped_column(server_default="0")
    total_bytes: Mapped[int] = mapped_column(BigInteger, server_default="0")
    settings: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=EMPTY_JSONB)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class CameraProfile(IdPk, Timestamps, Base):
    __tablename__ = "camera_profiles"

    model: Mapped[str] = mapped_column(unique=True)
    sensor_width_mm: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    sensor_height_mm: Mapped[Decimal] = mapped_column(Numeric(6, 3))
    focal_length_mm: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    image_width_px: Mapped[int]
    image_height_px: Mapped[int]
    notes: Mapped[str | None]


class Image(IdPk, Timestamps, Base):
    __tablename__ = "images"
    __table_args__ = (
        CheckConstraint("mime_type = 'image/jpeg'", name="images_mime_type_check"),
        enum_check("images", "metadata_status", "complete", "partial", "stripped"),
        UniqueConstraint("uploader_id", "sha256"),
        Index("idx_images_field_captured", "field_id", text("captured_at DESC")),
        Index("idx_images_gps", "gps_point", postgresql_using="gist"),  # BSD name
    )

    uploader_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    field_id: Mapped[int | None] = mapped_column(ForeignKey("fields.id"))
    auto_linked: Mapped[bool] = mapped_column(server_default=text("false"))
    storage_path: Mapped[str]
    original_filename: Mapped[str]
    mime_type: Mapped[str]
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(CHAR(64))
    width_px: Mapped[int | None]
    height_px: Mapped[int | None]
    captured_at: Mapped[datetime | None]
    camera_profile_id: Mapped[int | None] = mapped_column(ForeignKey("camera_profiles.id"), index=True)
    camera_model: Mapped[str | None]
    gps_point = mapped_column(Geometry("POINT", srid=4326, spatial_index=False), nullable=True)
    altitude_abs_m: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    altitude_rel_m: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    focal_length_mm: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    gimbal_pitch_deg: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    gimbal_yaw_deg: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    gimbal_roll_deg: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    footprint = mapped_column(Geometry("POLYGON", srid=4326, spatial_index=True), nullable=True)
    exif: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=EMPTY_JSONB)
    xmp: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=EMPTY_JSONB)
    metadata_status: Mapped[str]
    location_label: Mapped[str | None]
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("upload_batches.id"), index=True)
    deleted_at: Mapped[datetime | None]


class OrthoMosaic(IdPk, Timestamps, Base):
    __tablename__ = "orthomosaics"
    __table_args__ = (enum_check("orthomosaics", "kind", "rgb", "ndvi_real"),)

    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    field_id: Mapped[int | None] = mapped_column(ForeignKey("fields.id"), index=True)
    kind: Mapped[str]
    storage_path: Mapped[str]
    preview_path: Mapped[str | None]
    original_filename: Mapped[str]
    size_bytes: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(CHAR(64))
    crs_epsg: Mapped[int | None]
    pixel_size_m: Mapped[Decimal | None] = mapped_column(Numeric(8, 4))
    width_px: Mapped[int | None]
    height_px: Mapped[int | None]
    bounds = mapped_column(Geometry("POLYGON", srid=4326, spatial_index=True), nullable=True)
    nodata_value: Mapped[float | None] = mapped_column(Float)
    captured_at: Mapped[datetime | None]
    deleted_at: Mapped[datetime | None]
