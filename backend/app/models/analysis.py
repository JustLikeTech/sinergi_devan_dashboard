"""Model versions, health class schemes and NDVI analyses / job queue (BSD 2.4, 2.5)."""

from datetime import datetime
from decimal import Decimal
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, IdPk, Timestamps, enum_check


class HealthClassScheme(IdPk, Base):
    __tablename__ = "health_class_schemes"
    __table_args__ = (
        Index("uq_health_class_schemes_one_active", "is_active", unique=True,
              postgresql_where=text("is_active")),
    )

    code: Mapped[str] = mapped_column(unique=True)
    name: Mapped[str]
    source_citation: Mapped[str | None]
    is_active: Mapped[bool] = mapped_column(server_default=text("false"))
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())

    classes: Mapped[list["HealthClass"]] = relationship(
        back_populates="scheme", order_by="HealthClass.sort_order")


class HealthClass(IdPk, Timestamps, Base):
    __tablename__ = "health_classes"
    __table_args__ = (
        UniqueConstraint("scheme_id", "code"),
        CheckConstraint("color_hex ~ '^#[0-9A-Fa-f]{6}$'", name="health_classes_color_hex_check"),
    )

    scheme_id: Mapped[int] = mapped_column(ForeignKey("health_class_schemes.id"))
    code: Mapped[str]
    label_id: Mapped[str]
    ndvi_min: Mapped[Decimal] = mapped_column(Numeric(4, 3))
    ndvi_max: Mapped[Decimal] = mapped_column(Numeric(4, 3))
    color_hex: Mapped[str]
    is_damaged: Mapped[bool] = mapped_column(server_default=text("false"))
    sort_order: Mapped[int] = mapped_column(SmallInteger)

    scheme: Mapped[HealthClassScheme] = relationship(back_populates="classes")


class ModelVersion(IdPk, Base):
    __tablename__ = "model_versions"
    __table_args__ = (
        enum_check("model_versions", "family", "pix2pix", "cyclegan"),
        Index("uq_model_versions_default_per_family", "family", unique=True,
              postgresql_where=text("is_default")),
    )

    name: Mapped[str] = mapped_column(unique=True)
    family: Mapped[str]
    checkpoint_path: Mapped[str]
    checkpoint_sha256: Mapped[str | None]
    input_size_px: Mapped[int | None]
    tile_overlap_px: Mapped[int | None]
    ndvi_range: Mapped[str | None]
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    is_default: Mapped[bool] = mapped_column(server_default=text("false"))
    is_selectable: Mapped[bool] = mapped_column(server_default=text("false"))
    scheme_id: Mapped[int] = mapped_column(ForeignKey("health_class_schemes.id"), index=True)
    supported_tile_sizes: Mapped[list[int]] = mapped_column(
        ARRAY(Integer), server_default=text("'{256}'"))
    notes: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class NdviAnalysis(IdPk, Timestamps, Base):
    __tablename__ = "ndvi_analyses"
    __table_args__ = (
        enum_check("ndvi_analyses", "ndvi_source",
                   "real_multispectral", "synthetic_pix2pix", "synthetic_cyclegan"),
        enum_check("ndvi_analyses", "status",
                   "queued", "running", "completed", "completed_pct_only", "failed"),
        enum_check("ndvi_analyses", "area_source",
                   "geotiff_crs", "exif_estimated", "field_polygon", "manual", "none"),
        CheckConstraint("(image_id IS NULL) <> (orthomosaic_id IS NULL)", name="one_source"),
        CheckConstraint("ndvi_source = 'real_multispectral' OR model_version_id IS NOT NULL",
                        name="model_required"),
        Index("idx_analyses_queue", "queued_at", postgresql_where=text("status = 'queued'")),
        Index("idx_analyses_field", "field_id", text("finished_at DESC")),
    )

    requested_by: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    field_id: Mapped[int | None] = mapped_column(ForeignKey("fields.id"))
    image_id: Mapped[int | None] = mapped_column(ForeignKey("images.id"), index=True)
    orthomosaic_id: Mapped[int | None] = mapped_column(ForeignKey("orthomosaics.id"), index=True)
    ndvi_source: Mapped[str]
    model_version_id: Mapped[int | None] = mapped_column(ForeignKey("model_versions.id"), index=True)
    scheme_id: Mapped[int] = mapped_column(ForeignKey("health_class_schemes.id"), index=True)
    batch_id: Mapped[int | None] = mapped_column(ForeignKey("upload_batches.id"), index=True)
    tile_size_px: Mapped[int] = mapped_column(SmallInteger, server_default="256")
    status: Mapped[str] = mapped_column(server_default="queued")
    attempts: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    worker_id: Mapped[str | None]
    ndvi_raster_path: Mapped[str | None]
    overlay_png_path: Mapped[str | None]
    ndvi_geotiff_path: Mapped[str | None]
    overlay_bounds = mapped_column(Geometry("POLYGON", srid=4326, spatial_index=True), nullable=True)
    ndvi_mean: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    ndvi_min: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    ndvi_max: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    ndvi_std: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    valid_pixels: Mapped[int | None] = mapped_column(BigInteger)
    nodata_pixels: Mapped[int | None] = mapped_column(BigInteger)
    total_area_ha: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    area_source: Mapped[str | None]
    class_breakdown: Mapped[Any | None] = mapped_column(JSONB)
    damaged_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    damaged_ha: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    user_thresholds: Mapped[Any | None] = mapped_column(JSONB)
    hotspots: Mapped[Any | None] = mapped_column(JSONB)
    queued_at: Mapped[datetime] = mapped_column(server_default=func.now())
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    duration_ms: Mapped[int | None]
    error_message: Mapped[str | None]
