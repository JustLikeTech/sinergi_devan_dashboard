"""Fields (Lahan/Petak) and Pen Tool subplots (BSD 2.2)."""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import Computed, ForeignKey, Index, Numeric, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, IdPk, Timestamps, enum_check

AREA_HA = "ST_Area({}::geography) / 10000.0"


class Field(IdPk, Timestamps, Base):
    __tablename__ = "fields"
    __table_args__ = (
        enum_check("fields", "crop_type", "rice", "edamame"),
        enum_check("fields", "growth_phase", "vegetative", "generative", "ripening", "other"),
        enum_check("fields", "import_source", "manual", "geojson", "kml", "shp", "gps_walk"),
        Index("idx_fields_owner", "owner_id", postgresql_where=text("deleted_at IS NULL")),
    )

    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    parent_field_id: Mapped[int | None] = mapped_column(ForeignKey("fields.id"), index=True)
    farmer_group_id: Mapped[int | None] = mapped_column(ForeignKey("farmer_groups.id"), index=True)
    name: Mapped[str]
    color: Mapped[str | None]
    farmer_name: Mapped[str | None]
    crop_type: Mapped[str] = mapped_column(server_default="rice")
    variety: Mapped[str | None]
    growth_phase: Mapped[str | None]
    status: Mapped[str | None]
    province: Mapped[str | None]
    regency: Mapped[str | None]
    district: Mapped[str | None]
    village: Mapped[str | None]
    location_label: Mapped[str | None]
    import_source: Mapped[str | None]
    boundary = mapped_column(Geometry("POLYGON", srid=4326, spatial_index=True), nullable=True)
    area_ha_polygon: Mapped[Decimal | None] = mapped_column(
        Numeric(12, 4), Computed(AREA_HA.format("boundary"), persisted=True)
    )
    manual_area_ha: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    planting_date: Mapped[date | None]
    expected_harvest_date: Mapped[date | None]
    yield_t_per_ha: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    weather: Mapped[Any | None] = mapped_column(JSONB)
    damage_causes: Mapped[Any | None] = mapped_column(JSONB)
    # fields <-> ndvi_analyses is circular, so this FK is added after both tables exist.
    latest_analysis_id: Mapped[int | None] = mapped_column(
        ForeignKey("ndvi_analyses.id", use_alter=True, name="fk_fields_latest_analysis", ondelete="SET NULL"),
        index=True,
    )
    deleted_at: Mapped[datetime | None]

    owner: Mapped["User"] = relationship(back_populates="fields")  # noqa: F821
    parent: Mapped["Field | None"] = relationship(remote_side="Field.id")
    subplots: Mapped[list["SubPlot"]] = relationship(back_populates="field")


class SubPlot(IdPk, Timestamps, Base):
    __tablename__ = "subplots"

    field_id: Mapped[int] = mapped_column(ForeignKey("fields.id"), index=True)
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    name: Mapped[str]
    geom = mapped_column(Geometry("POLYGON", srid=4326, spatial_index=True), nullable=False)
    area_ha: Mapped[Decimal | None] = mapped_column(Numeric(12, 4), Computed(AREA_HA.format("geom"), persisted=True))
    stats: Mapped[Any | None] = mapped_column(JSONB)
    stats_analysis_id: Mapped[int | None] = mapped_column(ForeignKey("ndvi_analyses.id"), index=True)

    field: Mapped[Field] = relationship(back_populates="subplots")
