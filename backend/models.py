"""
models.py — SQLAlchemy ORM models

Tabel yang tersedia:
  - User: akun pengguna (petani / admin)
  - Field: petak lahan (sawah / edamame)
  - Image: gambar drone (RGB JPG dengan EXIF GPS)

Tabel lain (Notification) akan ditambahkan di tahap B6.
"""

from datetime import datetime, timezone

from sqlalchemy import Column, Integer, String, Float, Text, DateTime, ForeignKey
from sqlalchemy.orm import relationship

from database import Base


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    username = Column(String(50), unique=True, nullable=False, index=True)
    email = Column(String(120), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    role = Column(String(10), nullable=False, default="user")  # "user" | "admin"
    full_name = Column(String(100), nullable=True)
    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc)
    )

    # Relasi: satu user bisa punya banyak field
    fields = relationship("Field", back_populates="owner")
    # Relasi: satu user bisa punya banyak image
    images = relationship("Image", back_populates="uploader")
    # Relasi: satu user bisa punya banyak orthomosaic
    orthomosaics = relationship("OrthoMosaic", back_populates="owner")


class Field(Base):
    __tablename__ = "fields"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)

    # Identitas petak
    name = Column(String(100), nullable=False)
    color = Column(String(10), nullable=False, default="#1D9E75")
    farmer = Column(String(100), nullable=True)
    crop_type = Column(String(20), nullable=False, default="rice")  # "rice" | "edamame"
    variety = Column(String(50), nullable=True)
    status = Column(String(20), nullable=False, default="growing")  # "growing"|"ready"|"harvest"

    # Lokasi & wilayah administratif
    location = Column(String(100), nullable=True)
    provinsi = Column(String(50), nullable=True)
    kabupaten = Column(String(50), nullable=True)
    kecamatan = Column(String(50), nullable=True)
    special_note = Column(Text, nullable=True)

    # Tanggal
    planted = Column(String(20), nullable=True)    # "10 Jan 2025" format
    harvest = Column(String(20), nullable=True)

    # Yield
    yield_per_ha = Column(Float, nullable=True, default=6.0)

    # NDVI & kondisi lahan
    # NOTE: no Column-level `default=` here on purpose. SQLAlchemy applies a
    # Python-side default whenever the value is None at flush time — it
    # cannot distinguish "explicitly set to None" from "never set". Pen
    # Tool's geometry-only masks (no NDVI source) rely on avg_ndvi/
    # damage_percent genuinely storing NULL, not silently reverting to
    # 0.70/0.0 and masquerading as a real (and misleadingly poor) reading.
    # All real field-creation paths already set these explicitly (via
    # Pydantic schema defaults or computed values), so nothing relies on an
    # ORM-level default here.
    avg_ndvi = Column(Float, nullable=True)
    damage_percent = Column(Float, nullable=True)
    last_monitoring = Column(String(20), nullable=True)

    # Kompleks data (disimpan sebagai JSON string di SQLite)
    coords_json = Column(Text, nullable=False)           # [[lat,lng], ...]
    damage_causes_json = Column(Text, nullable=True)      # ["flood","pest", ...]
    weather_json = Column(Text, nullable=True)            # {temp, humidity, ...}
    ndvi_class_json = Column(Text, nullable=True)         # {non_veg:{pct,ha}, sparse:{...}, ...}
    damage_hotspots_json = Column(Text, nullable=True)    # [{west,south,east,north,pixel_count}, ...] — real "Rusak" clusters

    # Timestamps
    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc)
    )
    updated_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc)
    )

    # Relasi
    owner = relationship("User", back_populates="fields")
    images = relationship("Image", back_populates="field")
    # foreign_keys wajib eksplisit — SubPlot punya 2 FK ke fields (field_id
    # sumber & derived_field_id hasil masking), jadi join-nya ambigu tanpa ini
    subplots = relationship("SubPlot", back_populates="field", foreign_keys="SubPlot.field_id")


class Image(Base):
    __tablename__ = "images"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    field_id = Column(Integer, ForeignKey("fields.id"), nullable=True, index=True)  # nullable: bisa standalone

    # File info
    original_filename = Column(String(255), nullable=False)
    stored_filename = Column(String(255), nullable=False, unique=True)
    file_path = Column(String(500), nullable=False)
    file_size = Column(Integer, nullable=True)  # bytes

    # GPS dari EXIF
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    altitude = Column(Float, nullable=True)  # meter

    # EXIF metadata
    camera_model = Column(String(100), nullable=True)
    capture_date = Column(String(30), nullable=True)  # dari EXIF DateTimeOriginal
    image_width = Column(Integer, nullable=True)
    image_height = Column(Integer, nullable=True)
    gimbal_pitch = Column(Float, nullable=True)    # derajat, untuk overlay nanti
    gimbal_yaw = Column(Float, nullable=True)
    flight_altitude = Column(Float, nullable=True)  # relative altitude dari EXIF

    # Status
    auto_linked = Column(String(5), nullable=False, default="false")  # "true" jika auto-linked ke field

    # Timestamps
    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc)
    )

    # Relasi
    uploader = relationship("User", back_populates="images")
    field = relationship("Field", back_populates="images")


class OrthoMosaic(Base):
    __tablename__ = "orthomosaics"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    field_id = Column(Integer, ForeignKey("fields.id"), nullable=True, index=True)

    name = Column(String(200), nullable=False)
    mosaic_type = Column(String(10), nullable=False)          # 'rgb' | 'ndvi'
    stored_filename = Column(String(300), nullable=False, unique=True)
    preview_filename = Column(String(300), nullable=True)
    bounds_json = Column(Text, nullable=True)                 # {west,south,east,north}
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)

    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc)
    )

    owner = relationship("User", back_populates="orthomosaics")


class SubPlot(Base):
    """Pen-tool masking: a hand-drawn sub-region inside a Field, clipped
    against that field's NDVI orthomosaic for detailed local inspection."""
    __tablename__ = "subplots"

    id = Column(Integer, primary_key=True, index=True, autoincrement=True)
    field_id = Column(Integer, ForeignKey("fields.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    derived_field_id = Column(Integer, ForeignKey("fields.id"), nullable=True, index=True)

    plot_id = Column(String(100), nullable=False)             # user label, e.g. "A1"
    coords_json = Column(Text, nullable=False)                # [[lat,lng], ...] drawn polygon

    area_ha = Column(Float, nullable=True)
    avg_ndvi = Column(Float, nullable=True)
    damage_percent = Column(Float, nullable=True)             # non-vegetated % within this mask
    ndvi_class_json = Column(Text, nullable=True)              # {non_veg:{pct,ha}, ...}

    created_at = Column(
        DateTime,
        nullable=False,
        default=lambda: datetime.now(timezone.utc)
    )

    field = relationship("Field", back_populates="subplots", foreign_keys=[field_id])