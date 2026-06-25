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
    avg_ndvi = Column(Float, nullable=True, default=0.70)
    damage_percent = Column(Float, nullable=True, default=0.0)
    last_monitoring = Column(String(20), nullable=True)

    # Kompleks data (disimpan sebagai JSON string di SQLite)
    coords_json = Column(Text, nullable=False)           # [[lat,lng], ...]
    damage_causes_json = Column(Text, nullable=True)      # ["flood","pest", ...]
    weather_json = Column(Text, nullable=True)            # {temp, humidity, ...}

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