"""Photo metadata: EXIF + DJI XMP, camera profile lookup, ground footprint and GSD."""

import logging
import math
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
from typing import Literal

from PIL import Image as PILImage
from PIL.ExifTags import GPSTAGS, TAGS
from shapely.geometry import Polygon
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import CameraProfile

log = logging.getLogger(__name__)

WIB = timezone(timedelta(hours=7))
CAMERA_ALIASES = {"FC300S": "DJI Phantom 3 Standard", "M3M": "DJI Mavic 3M RGB"}
XMP_NUMBERS = {  # DJI XMP attribute -> key in PhotoMeta.xmp
    "GimbalPitchDegree": "gimbal_pitch",
    "GimbalYawDegree": "gimbal_yaw",
    "GimbalRollDegree": "gimbal_roll",
    "RelativeAltitude": "relative_altitude",
    "AbsoluteAltitude": "absolute_altitude",
    "FlightYawDegree": "flight_yaw",
    "FlightPitchDegree": "flight_pitch",
    "FlightRollDegree": "flight_roll",
    "CalibratedFocalLength": "calibrated_focal",
    "Latitude": "latitude",
    "Longitude": "longitude",
}
NADIR_TOLERANCE_DEG = 5


@dataclass
class PhotoMeta:
    width_px: int | None
    height_px: int | None
    captured_at: datetime | None  # tz-aware UTC
    camera_model: str | None
    lat: float | None
    lng: float | None
    altitude_abs_m: float | None
    altitude_rel_m: float | None
    focal_length_mm: float | None
    gimbal_pitch_deg: float | None
    gimbal_yaw_deg: float | None
    gimbal_roll_deg: float | None
    exif: dict = field(default_factory=dict)
    xmp: dict = field(default_factory=dict)
    metadata_status: Literal["complete", "partial", "stripped"] = "stripped"
    missing: list[str] = field(default_factory=list)


def _convert_gps(coords, ref) -> float | None:
    if not coords or not ref:
        return None
    try:
        d, m, s = (float(c) for c in coords[:3])
    except (TypeError, ValueError):
        return None
    value = d + m / 60 + s / 3600
    return -value if ref in ("S", "W") else value


def _extract_xmp(path: Path) -> dict:
    with open(path, "rb") as f:
        text = f.read(200_000).decode("utf-8", errors="ignore")  # XMP can exceed 64 KB
    out = {}
    for attr, key in XMP_NUMBERS.items():
        m = re.search(rf'drone-dji:{attr}="([^"]+)"', text)
        if m:
            try:
                out[key] = float(m.group(1))
            except ValueError:
                pass
    return out


def _clean(value) -> str | None:
    return str(value).strip("\x00 ") or None if value is not None else None  # NUL padding breaks PostgreSQL


def _captured_at(date: str | None, offset: str | None) -> datetime | None:
    """EXIF dates carry no zone; DJI flights in Indonesia are taken as WIB unless OffsetTimeOriginal says otherwise."""
    try:
        naive = datetime.strptime(date, "%Y:%m:%d %H:%M:%S")
    except (TypeError, ValueError):
        return None
    tz = WIB
    m = re.fullmatch(r"([+-])(\d{2}):(\d{2})", offset or "")
    if m:
        tz = timezone(timedelta(hours=int(m[2]), minutes=int(m[3])) * (-1 if m[1] == "-" else 1))
    return naive.replace(tzinfo=tz).astimezone(UTC)


def _status(m: PhotoMeta) -> tuple[Literal["complete", "partial", "stripped"], list[str]]:
    checks = [
        ("Lokasi GPS", m.lat is not None and m.lng is not None),
        ("Ketinggian terbang", m.altitude_rel_m is not None),
        ("Sudut gimbal", m.gimbal_pitch_deg is not None),
        ("Waktu pengambilan", m.captured_at is not None),
        ("Model kamera", m.camera_model is not None),
    ]
    missing = [label for label, ok in checks if not ok]
    gps, when, cam = checks[0][1], checks[3][1], checks[4][1]
    if not (gps or when or cam):
        return "stripped", missing
    core = [ok for label, ok in checks if label != "Model kamera"]
    return ("complete" if all(core) else "partial"), missing


def read_photo_meta(path: Path) -> PhotoMeta:
    meta = PhotoMeta(None, None, None, None, None, None, None, None, None, None, None, None)
    try:
        with PILImage.open(path) as img:
            meta.width_px, meta.height_px = img.size
            raw = img.getexif()
            tags = {TAGS.get(k, k): v for k, v in {**raw, **raw.get_ifd(0x8769)}.items()}
            gps = {GPSTAGS.get(k, k): v for k, v in raw.get_ifd(0x8825).items()}
    except Exception:
        log.warning("EXIF tidak terbaca dari %s", path.name, exc_info=True)
        tags, gps = {}, {}
    try:
        meta.xmp = _extract_xmp(path)
    except OSError:
        log.warning("XMP tidak terbaca dari %s", path.name, exc_info=True)

    meta.camera_model = _clean(tags.get("Model") or tags.get("Make"))
    date = _clean(tags.get("DateTimeOriginal") or tags.get("DateTime"))
    meta.captured_at = _captured_at(date, _clean(tags.get("OffsetTimeOriginal")))
    meta.lat = _convert_gps(gps.get("GPSLatitude"), gps.get("GPSLatitudeRef"))
    meta.lng = _convert_gps(gps.get("GPSLongitude"), gps.get("GPSLongitudeRef"))
    if "latitude" in meta.xmp and "longitude" in meta.xmp:  # DJI XMP GPS is more precise than EXIF
        meta.lat, meta.lng = meta.xmp["latitude"], meta.xmp["longitude"]
    if meta.lat is not None and meta.lng is not None:
        meta.lat, meta.lng = round(meta.lat, 7), round(meta.lng, 7)
    else:
        meta.lat = meta.lng = None
    try:
        meta.altitude_abs_m = float(gps["GPSAltitude"]) if "GPSAltitude" in gps else None
        meta.focal_length_mm = float(tags["FocalLength"]) if "FocalLength" in tags else None
    except (TypeError, ValueError):
        pass
    meta.altitude_abs_m = meta.xmp.get("absolute_altitude", meta.altitude_abs_m)
    meta.altitude_rel_m = meta.xmp.get("relative_altitude")
    meta.gimbal_pitch_deg = meta.xmp.get("gimbal_pitch")
    meta.gimbal_yaw_deg = meta.xmp.get("gimbal_yaw")
    meta.gimbal_roll_deg = meta.xmp.get("gimbal_roll")
    meta.exif = {
        k: v
        for k, v in {
            "model": meta.camera_model,
            "make": _clean(tags.get("Make")),
            "date_time_original": date,
            "offset_time_original": _clean(tags.get("OffsetTimeOriginal")),
            "focal_length_mm": meta.focal_length_mm,
        }.items()
        if v is not None
    }
    meta.metadata_status, meta.missing = _status(meta)
    return meta


def camera_profile_for(db: Session, camera_model: str | None) -> CameraProfile | None:
    if not camera_model:
        return None
    for name in (camera_model, CAMERA_ALIASES.get(camera_model)):
        if name:
            profile = db.scalars(select(CameraProfile).where(CameraProfile.model == name)).first()
            if profile:
                return profile
    return None


def gsd_from_numbers(
    profile: CameraProfile | None,
    width_px: int | None,
    altitude_rel_m: float | None,
    gimbal_pitch_deg: float | None,
    focal_length_mm: float | None,
) -> float | None:
    """Ground sample distance in metres; only for near-nadir shots with every input known."""
    if (
        profile is None
        or not width_px
        or not altitude_rel_m
        or altitude_rel_m <= 0
        or gimbal_pitch_deg is None
        or abs(gimbal_pitch_deg + 90) > NADIR_TOLERANCE_DEG
    ):
        return None
    focal = focal_length_mm or float(profile.focal_length_mm)
    return float(profile.sensor_width_mm) * altitude_rel_m / (focal * width_px)


def gsd_m(meta: PhotoMeta, profile: CameraProfile | None) -> float | None:
    return gsd_from_numbers(profile, meta.width_px, meta.altitude_rel_m, meta.gimbal_pitch_deg, meta.focal_length_mm)


def footprint_polygon(meta: PhotoMeta, profile: CameraProfile | None) -> Polygon | None:
    """Ground rectangle (EPSG:4326, lng/lat) of the frame, rotated by gimbal yaw (clockwise from north)."""
    if profile is None or meta.lat is None or meta.lng is None or not meta.altitude_rel_m or meta.altitude_rel_m <= 0:
        return None
    focal = meta.focal_length_mm or float(profile.focal_length_mm)
    hw = float(profile.sensor_width_mm) / focal * meta.altitude_rel_m / 2
    hh = float(profile.sensor_height_mm) / focal * meta.altitude_rel_m / 2
    yaw = math.radians(meta.gimbal_yaw_deg or 0)
    fwd = (hh * math.sin(yaw), hh * math.cos(yaw))  # east, north of the image's top direction
    rgt = (hw * math.cos(yaw), -hw * math.sin(yaw))
    m_lat = 111320.0
    m_lng = 111320.0 * math.cos(math.radians(meta.lat))
    corners = [
        (-fwd[0] - rgt[0], -fwd[1] - rgt[1]),
        (-fwd[0] + rgt[0], -fwd[1] + rgt[1]),
        (fwd[0] + rgt[0], fwd[1] + rgt[1]),
        (fwd[0] - rgt[0], fwd[1] - rgt[1]),
    ]
    return Polygon([(meta.lng + e / m_lng, meta.lat + n / m_lat) for e, n in corners])
