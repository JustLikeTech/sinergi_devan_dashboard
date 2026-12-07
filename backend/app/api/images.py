"""
app/api/images.py — Upload & manage drone images (PostgreSQL/PostGIS)

Endpoints:
    POST   /api/images/upload   → upload JPG, extract EXIF GPS, auto-link to field
    GET    /api/images           → list images (milik user yang login)
    GET    /api/images/{id}      → get satu image metadata
    DELETE /api/images/{id}      → hapus image (soft delete; file tetap untuk analisis)
    GET    /api/images/file/{filename} → serve image file (untuk ditampilkan di frontend)

EXIF extraction:
    - GPS coordinates (lat, lng, altitude)
    - Camera model
    - Capture date
    - Image dimensions
    - Gimbal pitch/yaw (DJI specific, dari XMP metadata)

Auto-link:
    - Cek apakah GPS coordinate jatuh di dalam polygon field yang sudah terdaftar
      (PostGIS ST_Contains(fields.boundary, gps_point))
    - Jika ya, otomatis set field_id

Upload yang sama (sha256 sama, user sama) mengembalikan image yang sudah ada.
"""

from __future__ import annotations

import glob
import hashlib
import json
import math
import os
import re
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile, File, Form, status
from fastapi.responses import FileResponse
from geoalchemy2.shape import from_shape, to_shape
from shapely.geometry import Point
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.services.sessions import get_current_user
from app.api.fields import WIB, _num, coords_to_geom, save_analysis
from app.config import BACKEND_DIR, get_settings, upload_dir
from app.db import get_db
from app.models import User, Field, Image
from app.schemas.image import ImageOut

router = APIRouter(prefix="/api/images", tags=["Images"])

# Multispectral band files (MS_NIR / MS_R) looked up by the RGB photo's name.
CITRA_DB_DIR    = str(BACKEND_DIR.parent / "citra_database")

# Set env DISABLE_CITRA_DB=1 to force every upload past the synthetic
# (Pix2Pix) NDVI path, for testing it in isolation from real band files.
DISABLE_CITRA_DB = os.getenv("DISABLE_CITRA_DB") == "1"

ALLOWED_EXTENSIONS = {".jpg", ".jpeg"}  # images.mime_type CHECK allows image/jpeg only


# ============================================================
# EXIF extraction helpers
# ============================================================

def extract_exif(file_path: str) -> dict:
    """
    Extract GPS dan metadata dari EXIF data sebuah image file.
    Returns dict dengan keys: latitude, longitude, altitude,
    camera_model, capture_date, image_width, image_height,
    gimbal_pitch, gimbal_yaw, flight_altitude
    """
    result = {
        "latitude": None,
        "longitude": None,
        "altitude": None,
        "camera_model": None,
        "capture_date": None,
        "image_width": None,
        "image_height": None,
        "gimbal_pitch": None,
        "gimbal_yaw": None,
        "flight_altitude": None,
    }

    try:
        from PIL import Image as PILImage
        from PIL.ExifTags import TAGS, GPSTAGS

        img = PILImage.open(file_path)
        result["image_width"] = img.width
        result["image_height"] = img.height

        exif_data = img._getexif()
        if not exif_data:
            # Coba XMP untuk DJI metadata
            _extract_xmp(file_path, result)
            return result

        # Parse standard EXIF tags
        exif = {}
        for tag_id, value in exif_data.items():
            tag = TAGS.get(tag_id, tag_id)
            exif[tag] = value

        # Camera model / capture date (EXIF strings may carry NUL padding PostgreSQL rejects)
        result["camera_model"] = str(exif.get("Model") or exif.get("Make") or "").strip("\x00 ") or None
        result["capture_date"] = str(exif.get("DateTimeOriginal") or exif.get("DateTime") or "").strip("\x00 ") or None

        # GPS data
        gps_info = exif.get("GPSInfo")
        if gps_info:
            gps = {}
            for key, val in gps_info.items():
                gps_tag = GPSTAGS.get(key, key)
                gps[gps_tag] = val

            lat = _convert_gps(gps.get("GPSLatitude"), gps.get("GPSLatitudeRef"))
            lng = _convert_gps(gps.get("GPSLongitude"), gps.get("GPSLongitudeRef"))
            if lat is not None:
                result["latitude"] = round(lat, 7)
            if lng is not None:
                result["longitude"] = round(lng, 7)

            alt = gps.get("GPSAltitude")
            if alt is not None:
                try:
                    result["altitude"] = float(alt)
                except (TypeError, ValueError):
                    pass

        # Try XMP for DJI-specific data (gimbal, relative altitude)
        _extract_xmp(file_path, result)

    except Exception as e:
        print(f"[EXIF] Warning: could not extract EXIF from {file_path}: {e}")

    return result


def _convert_gps(coords, ref) -> float | None:
    """Convert GPS EXIF coordinates (degrees, minutes, seconds) to decimal degrees."""
    if not coords or not ref:
        return None
    try:
        d = float(coords[0])
        m = float(coords[1])
        s = float(coords[2])
        decimal = d + m / 60.0 + s / 3600.0
        if ref in ("S", "W"):
            decimal = -decimal
        return decimal
    except (TypeError, ValueError, IndexError):
        return None


def _extract_xmp(file_path: str, result: dict):
    """
    Extract DJI-specific XMP metadata.
    DJI XMP GPS is often MORE precise than standard EXIF GPS.
    """
    try:
        with open(file_path, "rb") as f:
            data = f.read(200000)  # XMP can be larger than 64KB
        data_str = data.decode("utf-8", errors="ignore")

        # DJI XMP tags — numeric values
        patterns = {
            "gimbal_pitch": r'drone-dji:GimbalPitchDegree="([^"]+)"',
            "gimbal_yaw": r'drone-dji:GimbalYawDegree="([^"]+)"',
            "flight_altitude": r'drone-dji:RelativeAltitude="([^"]+)"',
            "gimbal_roll": r'drone-dji:GimbalRollDegree="([^"]+)"',
            "flight_yaw": r'drone-dji:FlightYawDegree="([^"]+)"',
            "flight_pitch": r'drone-dji:FlightPitchDegree="([^"]+)"',
            "flight_roll": r'drone-dji:FlightRollDegree="([^"]+)"',
            "calibrated_focal": r'drone-dji:CalibratedFocalLength="([^"]+)"',
        }
        for key, pattern in patterns.items():
            match = re.search(pattern, data_str)
            if match:
                try:
                    result[key] = round(float(match.group(1)), 4)
                except ValueError:
                    pass

        # DJI XMP GPS — PRIORITIZE over standard EXIF GPS (more precise)
        lat_match = re.search(r'drone-dji:Latitude="([^"]+)"', data_str)
        lng_match = re.search(r'drone-dji:Longitude="([^"]+)"', data_str)
        if lat_match and lng_match:
            try:
                dji_lat = float(lat_match.group(1))
                dji_lng = float(lng_match.group(1))
                # DJI XMP GPS is higher precision — overwrite EXIF GPS
                result["latitude"] = round(dji_lat, 7)
                result["longitude"] = round(dji_lng, 7)
                print(f"[EXIF] Using DJI XMP GPS: {dji_lat}, {dji_lng} (overrides EXIF)")
            except ValueError:
                pass

        # NOTE: drone-dji:CalibratedFocalLength is in PIXELS, not mm.
        # Jangan dipakai langsung sebagai focal mm — konversi dilakukan
        # di calc_footprint (perlu sensor_w + image_width). Disimpan apa adanya.

    except Exception as e:
        print(f"[XMP] Warning: {e}")


# ============================================================
# GPS auto-link (PostGIS)
# ============================================================

def find_matching_field(lat: float, lng: float, db: Session, user_id: int) -> Field | None:
    """
    Cari field milik user sendiri yang polygon-nya mengandung titik (lat, lng).
    Hanya milik user sendiri — tidak cross-user agar list petak tetap konsisten.
    """
    point = func.ST_SetSRID(func.ST_MakePoint(lng, lat), 4326)
    return db.scalars(
        select(Field)
        .where(Field.owner_id == user_id, Field.deleted_at.is_(None),
               func.ST_Contains(Field.boundary, point))
        .order_by(Field.id)
        .limit(1)
    ).first()


# ============================================================
# Camera specs & footprint calculation
# ============================================================

CAMERA_SPECS = {
    'M3M':      {'sensor_w': 17.3, 'sensor_h': 13.0, 'focal': 12.29},
    'FC3582':   {'sensor_w': 17.3, 'sensor_h': 13.0, 'focal': 12.29},
    'L2D-20c':  {'sensor_w': 17.3, 'sensor_h': 13.0, 'focal': 12.29},
    'M3E':      {'sensor_w': 17.3, 'sensor_h': 13.0, 'focal': 12.29},
    'FC3411':   {'sensor_w': 13.2, 'sensor_h': 8.8,  'focal': 8.4},
    'FC6310':   {'sensor_w': 13.2, 'sensor_h': 8.8,  'focal': 8.8},
    'FC6310R':  {'sensor_w': 13.2, 'sensor_h': 8.8,  'focal': 8.8},
    '_default': {'sensor_w': 13.2, 'sensor_h': 8.8,  'focal': 8.8},
}


def calc_footprint(exif: dict) -> dict | None:
    """
    Hitung ground footprint (4 corner coords) dari EXIF metadata.
    Bekerja di ruang meter dulu (akurat), baru konversi ke lat/lng.
    Returns: {coords: [[lat,lng],...], ground_w: m, ground_h: m, rotation: deg}
    """
    lat = exif.get("latitude")
    lng = exif.get("longitude")
    alt = exif.get("flight_altitude") or exif.get("altitude")

    if lat is None or lng is None or not alt or alt <= 0:
        return None

    camera = exif.get("camera_model") or "_default"
    spec = CAMERA_SPECS.get(camera, CAMERA_SPECS["_default"])

    # Focal default = spec (mm). DJI CalibratedFocalLength tersedia dalam PIXEL,
    # jadi konversi px → mm:  focal_mm = focal_px × (sensor_w_mm / image_width_px).
    focal = spec["focal"]
    cal_px = exif.get("calibrated_focal")
    img_w = exif.get("image_width")
    if cal_px and img_w:
        focal = cal_px * (spec["sensor_w"] / img_w)

    # Ground footprint dalam meter
    ground_w = (spec["sensor_w"] / focal) * alt
    ground_h = (spec["sensor_h"] / focal) * alt
    hw = ground_w / 2  # half-width
    hh = ground_h / 2  # half-height

    # Yaw: DJI = clockwise from North (compass heading)
    yaw = exif.get("gimbal_yaw") or 0
    yaw_rad = yaw * math.pi / 180

    # Forward direction (where image top points):
    # yaw=0 → North → (east=0, north=hh)
    # yaw=90 → East → (east=hh, north=0)
    fwd_e = hh * math.sin(yaw_rad)
    fwd_n = hh * math.cos(yaw_rad)

    # Right direction (90° clockwise from forward):
    # yaw=0 → East → (east=hw, north=0)
    # yaw=90 → South → (east=0, north=-hw)
    rgt_e = hw * math.cos(yaw_rad)
    rgt_n = -hw * math.sin(yaw_rad)

    # 4 corners in meters relative to center
    corners_m = [
        (-fwd_e - rgt_e, -fwd_n - rgt_n),  # SW
        (-fwd_e + rgt_e, -fwd_n + rgt_n),  # SE
        ( fwd_e + rgt_e,  fwd_n + rgt_n),  # NE
        ( fwd_e - rgt_e,  fwd_n - rgt_n),  # NW
    ]

    # Convert meter offsets → lat/lng offsets
    lat_rad = lat * math.pi / 180
    m_per_deg_lat = 111320.0
    m_per_deg_lng = 111320.0 * math.cos(lat_rad)

    coords = []
    for east_m, north_m in corners_m:
        d_lat = north_m / m_per_deg_lat
        d_lng = east_m / m_per_deg_lng
        coords.append([round(lat + d_lat, 7), round(lng + d_lng, 7)])

    return {
        "coords": coords,
        "ground_w": ground_w,
        "ground_h": ground_h,
        "rotation": yaw,
    }


# ============================================================
# Reverse geocoding (Nominatim / OpenStreetMap)
# ============================================================

def reverse_geocode(lat: float, lng: float) -> dict:
    """
    Reverse geocode GPS → Provinsi, Kabupaten, Kecamatan, location name.
    Uses OpenStreetMap Nominatim (free, no API key).
    Returns: {location, provinsi, kabupaten, kecamatan}
    """
    result = {
        "location": None,
        "provinsi": None,
        "kabupaten": None,
        "kecamatan": None,
    }
    try:
        import urllib.request
        url = (
            f"https://nominatim.openstreetmap.org/reverse?"
            f"lat={lat}&lon={lng}&format=json&zoom=16&addressdetails=1"
        )
        req = urllib.request.Request(url, headers={
            "User-Agent": "SawahMonitoring/1.0 (development)"
        })
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        addr = data.get("address", {})

        # Provinsi
        result["provinsi"] = addr.get("state") or addr.get("region")

        # Kabupaten / Kota
        result["kabupaten"] = (
            addr.get("county") or addr.get("city") or
            addr.get("city_district") or addr.get("municipality")
        )

        # Kecamatan
        result["kecamatan"] = (
            addr.get("suburb") or addr.get("village") or
            addr.get("town") or addr.get("neighbourhood")
        )

        # Location name (most specific available)
        result["location"] = (
            addr.get("village") or addr.get("suburb") or
            addr.get("neighbourhood") or addr.get("hamlet") or
            data.get("display_name", "")[:100]
        )

        print(f"[geocode] {lat},{lng} -> {result}")

    except Exception as e:
        print(f"[geocode] Warning: reverse geocode failed: {e}")

    return result


# ============================================================
# Helper: convert Image model to ImageOut response
# ============================================================

def image_to_out(img: Image, field_name: str | None = None) -> ImageOut:
    stored_filename = os.path.basename(img.storage_path)
    stem = os.path.splitext(stored_filename)[0]
    ndvi_name  = stem + '_ndvi.png'
    ndvi_path  = os.path.join(upload_dir(), ndvi_name)
    ndvi_url   = f"/api/images/file/{ndvi_name}" if os.path.exists(ndvi_path) else None
    stats_path = os.path.join(upload_dir(), stem + '_ndvi_stats.json')
    ndvi_classes = None
    if os.path.exists(stats_path):
        try:
            with open(stats_path) as f:
                ndvi_classes = json.load(f)
        except Exception:
            pass
    gps = to_shape(img.gps_point) if img.gps_point is not None else None
    return ImageOut(
        id=img.id,
        user_id=img.uploader_id,
        field_id=img.field_id,
        original_filename=img.original_filename,
        stored_filename=stored_filename,
        file_size=img.size_bytes,
        latitude=gps.y if gps else None,
        longitude=gps.x if gps else None,
        altitude=_num(img.altitude_abs_m),
        camera_model=img.camera_model,
        capture_date=(img.exif or {}).get("capture_date"),  # raw EXIF string, as before
        image_width=img.width_px,
        image_height=img.height_px,
        gimbal_pitch=_num(img.gimbal_pitch_deg),
        gimbal_yaw=_num(img.gimbal_yaw_deg),
        flight_altitude=_num(img.altitude_rel_m),
        auto_linked="true" if img.auto_linked else "false",
        field_name=field_name,
        image_url=f"/api/images/file/{stored_filename}",
        ndvi_image_url=ndvi_url,
        ndvi_classes=ndvi_classes,
        created_at=img.created_at,
    )


# ============================================================
# Endpoints
# ============================================================

def _geocode_and_update(field_id: int, lat: float, lng: float) -> None:
    """Run reverse geocode in a background thread and patch the field row."""
    import threading
    from app.db import SessionLocal

    def _run():
        geo = reverse_geocode(lat, lng)
        if not any(geo.values()):
            return  # geocode returned nothing useful, skip DB write
        session = None
        try:
            session = SessionLocal()
            field = session.get(Field, field_id)
            if field:
                field.location_label = geo.get("location")
                field.province       = geo.get("provinsi")
                field.regency        = geo.get("kabupaten")
                field.district       = geo.get("kecamatan")
                session.commit()
                print(f"[geocode] Field {field_id} updated: {geo}")
        except Exception as e:
            print(f"[geocode] Background update failed: {e}")
        finally:
            if session is not None:
                session.close()

    threading.Thread(target=_run, daemon=True).start()


def _find_band_file(base_name: str, band_folder: str, band_suffix: str) -> str | None:
    """
    Cari file band di citra_database/{band_folder}/{base_name}_{band_suffix}.*
    Jika tidak ketemu persis, fallback ke file dengan timestamp terdekat (<=60 detik).
    """
    from datetime import datetime

    base_name = os.path.basename(base_name.replace("\\", "/"))  # client-supplied: no path parts
    if not base_name:
        return None
    band_dir = os.path.join(CITRA_DB_DIR, band_folder)
    if not os.path.isdir(band_dir):
        print(f"[ndvi] folder '{band_folder}' tidak ditemukan di citra_database/")
        return None

    # 1. Coba exact match (case-insensitive on Windows via glob)
    pattern = os.path.join(band_dir, f"{base_name}_{band_suffix}.*")
    matches = glob.glob(pattern) or glob.glob(pattern.upper()) or glob.glob(pattern.lower())
    if matches:
        return matches[0]

    # 2. Fallback: cari timestamp (14 digit) di base_name, lalu cocokkan ke file terdekat
    ts_match = re.search(r'(\d{14})', base_name)
    if not ts_match:
        print(f"[ndvi] tidak ada timestamp di base_name '{base_name}', skip fuzzy match")
        return None

    try:
        target_dt = datetime.strptime(ts_match.group(1), '%Y%m%d%H%M%S')
    except ValueError:
        return None

    best_path  = None
    best_delta = float('inf')

    for fname in os.listdir(band_dir):
        # Harus mengandung suffix band (e.g. _MS_NIR)
        if f'_{band_suffix}' not in fname.upper():
            continue
        fm = re.search(r'(\d{14})', fname)
        if not fm:
            continue
        try:
            file_dt = datetime.strptime(fm.group(1), '%Y%m%d%H%M%S')
            delta = abs((file_dt - target_dt).total_seconds())
            if delta < best_delta:
                best_delta = delta
                best_path = os.path.join(band_dir, fname)
        except ValueError:
            continue

    if best_path and best_delta <= 60:
        print(f"[ndvi] fuzzy match '{band_suffix}': {os.path.basename(best_path)} "
              f"(delta {best_delta:.0f}s dari '{base_name}')")
        return best_path

    if best_path:
        print(f"[ndvi] kandidat '{band_suffix}' ditemukan tapi terlalu jauh "
              f"({best_delta:.0f}s > 60s): {os.path.basename(best_path)}")
    else:
        print(f"[ndvi] tidak ada file '{band_suffix}' di {band_dir}")
    return None


def _compute_ndvi_from_bands(nir_path: str, red_path: str) -> float | None:
    """Hitung rata-rata NDVI dari file NIR dan Red band."""
    try:
        import numpy as np
        from PIL import Image as PILImage

        nir = np.array(PILImage.open(nir_path), dtype=np.float32)
        red = np.array(PILImage.open(red_path), dtype=np.float32)

        if nir.ndim == 3: nir = nir[:, :, 0]
        if red.ndim == 3: red = red[:, :, 0]

        denom = nir + red
        with np.errstate(invalid='ignore', divide='ignore'):
            ndvi = np.where(denom > 0, (nir - red) / denom, np.nan)

        valid = ndvi[np.isfinite(ndvi) & (ndvi > -1.0) & (ndvi < 1.0)]
        if valid.size == 0:
            return None

        avg = float(np.mean(valid))
        print(f"[ndvi] bands -> avg={avg:.4f} ({valid.size} px) | NIR={nir_path}, R={red_path}")
        return round(max(-1.0, min(1.0, avg)), 4)
    except Exception as e:
        print(f"[ndvi] band computation failed: {e}")
        return None


def _generate_ndvi_colormap(nir_path: str, red_path: str, output_path: str) -> bool:
    """Buat PNG colormap NDVI dari NIR dan Red band. Disimpan di uploads/."""
    try:
        import numpy as np
        from PIL import Image as PILImage

        nir = np.array(PILImage.open(nir_path), dtype=np.float32)
        red = np.array(PILImage.open(red_path), dtype=np.float32)

        if nir.ndim == 3: nir = nir[:, :, 0]
        if red.ndim == 3: red = red[:, :, 0]

        denom = nir + red
        with np.errstate(invalid='ignore', divide='ignore'):
            ndvi = np.where(denom > 0, (nir - red) / denom, np.nan)

        # RdYlGn colormap: red (−1) → orange (−0.5) → yellow (0) → yellow-green (0.5) → green (1)
        stops = np.array([
            [215, 25,  28 ],
            [253, 174, 97 ],
            [255, 255, 191],
            [166, 217, 106],
            [26,  150, 65 ],
        ], dtype=np.float32)

        t = np.clip((ndvi + 1.0) / 2.0, 0, 1)
        t4 = t * 4
        idx = np.clip(np.floor(t4).astype(int), 0, 3)
        frac = (t4 - idx)[..., np.newaxis]
        rgb = (stops[idx] + frac * (stops[np.minimum(idx + 1, 4)] - stops[idx])).astype(np.uint8)
        alpha = np.where(np.isnan(ndvi) | (denom <= 0), 0, 210).astype(np.uint8)
        rgba = np.concatenate([rgb, alpha[..., np.newaxis]], axis=2)

        img_pil = PILImage.fromarray(rgba, 'RGBA')
        w, h = img_pil.size
        max_dim = 2048
        if max(w, h) > max_dim:
            scale = max_dim / max(w, h)
            img_pil = img_pil.resize((int(w * scale), int(h * scale)), PILImage.LANCZOS)

        img_pil.save(output_path, 'PNG')
        print(f"[ndvi colormap] saved {img_pil.size[0]}x{img_pil.size[1]}px -> {output_path}")

        # Hitung distribusi kelas NDVI dan simpan sebagai JSON pendamping
        valid_mask = np.isfinite(ndvi) & (denom > 0)
        valid_px = ndvi[valid_mask]
        total = valid_px.size
        if total > 0:
            import json as _json
            def _pct(mask): return round(float(np.sum(mask) / total * 100), 2)
            stats = {
                "non_veg":  _pct(valid_px < 0.0),
                "sparse":   _pct((valid_px >= 0.0) & (valid_px < 0.33)),
                "moderate": _pct((valid_px >= 0.33) & (valid_px < 0.66)),
                "dense":    _pct(valid_px >= 0.66),
                "total_px": int(total),
            }
            stats_path = output_path.replace('_ndvi.png', '_ndvi_stats.json')
            with open(stats_path, 'w') as f:
                _json.dump(stats, f)
            print(f"[ndvi stats] {stats}")

        return True
    except Exception as e:
        print(f"[ndvi colormap] failed: {e}")
        return False


def _enrich_stats_with_area(stats_path: str, field_area_ha: float) -> None:
    """Add per-class area (ha) to an existing _ndvi_stats.json file.

    Formula: class_area_ha = (class_pct / 100) × field_area_ha
    """
    try:
        with open(stats_path) as f:
            stats = json.load(f)
        stats["field_area_ha"] = round(field_area_ha, 6)
        for key in ("non_veg", "sparse", "moderate", "dense"):
            if key in stats:
                stats[key + "_ha"] = round(stats[key] / 100 * field_area_ha, 6)
        with open(stats_path, "w") as f:
            json.dump(stats, f)
        print(f"[ndvi stats] enriched with area: {field_area_ha:.4f} ha")
    except Exception as e:
        print(f"[ndvi stats] area enrich failed: {e}")


def _ndvi_to_yield(ndvi: float) -> float:
    """Estimate yield (ton/ha) from NDVI for paddy rice."""
    return max(1.0, round(ndvi * 8.5, 1))


def _compute_ndvi_from_image(content: bytes) -> float | None:
    """
    Hitung rata-rata NDVI dari file gambar NDVI.
    Mendukung 8-bit (0–255 → dipetakan ke 0–1) dan float32 TIFF (nilai sudah -1..1).
    Return None jika gagal.
    """
    try:
        import io
        import numpy as np
        from PIL import Image as PILImage

        img = PILImage.open(io.BytesIO(content))
        arr = np.array(img, dtype=np.float32)

        # Ambil channel pertama saja (grayscale atau band tunggal)
        if arr.ndim == 3:
            arr = arr[:, :, 0]

        # Deteksi apakah nilai sudah dalam range NDVI (-1..1) atau 8-bit (0..255)
        if arr.max() > 1.0:
            # 8-bit: 0=NDVI 0.0, 255=NDVI 1.0 (asumsi peta NDVI positif)
            arr = arr / 255.0

        # Mask piksel invalid (NoData: 0 atau negatif setelah normalisasi)
        valid = arr[arr > 0.01]
        if valid.size == 0:
            return None

        avg = float(np.mean(valid))
        avg = max(-1.0, min(1.0, avg))   # clamp ke range NDVI
        print(f"[ndvi] computed avg NDVI = {avg:.4f} from {valid.size} valid pixels")
        return round(avg, 4)
    except Exception as e:
        print(f"[ndvi] compute failed: {e}")
        return None


def _ndvi_array_from_bands(nir_path: str, red_path: str):
    """Full 2D NDVI array + validity mask from NIR/Red band files (citra_database
    auto-detect path). Returns (ndvi_arr, valid_mask) or None on failure."""
    try:
        import numpy as np
        from PIL import Image as PILImage

        nir = np.array(PILImage.open(nir_path), dtype=np.float32)
        red = np.array(PILImage.open(red_path), dtype=np.float32)
        if nir.ndim == 3: nir = nir[:, :, 0]
        if red.ndim == 3: red = red[:, :, 0]

        denom = nir + red
        with np.errstate(invalid='ignore', divide='ignore'):
            ndvi = np.where(denom > 0, (nir - red) / denom, np.nan)
        valid = np.isfinite(ndvi) & (denom > 0)
        if not valid.any():
            return None
        return ndvi.astype(np.float32), valid
    except Exception as e:
        print(f"[ndvi] band array computation failed: {e}")
        return None


def _ndvi_array_from_image(content: bytes):
    """Full 2D NDVI array + validity mask from a single uploaded NDVI image/
    TIFF (no georeferencing of its own). Returns (ndvi_arr, valid_mask) or
    None on failure.

    Two source conventions: 8-bit maps (raw pixel 0-255, always positive) vs.
    real float32 NDVI (already in -1..1, where genuinely negative values are
    valid "Rusak" pixels, not nodata). Using the 8-bit heuristic (value >
    0.01 == valid) on real float32 data would wrongly discard every negative
    pixel as "missing" — exactly the pixels the damage classification needs
    to detect.
    """
    try:
        import io
        import numpy as np
        from PIL import Image as PILImage

        img = PILImage.open(io.BytesIO(content))
        arr = np.array(img, dtype=np.float32)
        if arr.ndim == 3:
            arr = arr[:, :, 0]
        h, w = arr.shape
        if h < 2 or w < 2:
            return None

        is_8bit_source = arr.max() > 1.0
        if is_8bit_source:
            arr = arr / 255.0
            valid = arr > 0.01
        else:
            valid = np.isfinite(arr) & (arr != 0.0)
        if not valid.any():
            return None
        return arr.astype(np.float32), valid
    except Exception as e:
        print(f"[ndvi] image array computation failed: {e}")
        return None


def _ndvi_array_from_synthetic(rgb_content: bytes):
    """Full 2D NDVI array + validity mask generated by the trained Pix2Pix
    RGB->NDVI model — a real deep-learning simulation, not a guess — used as
    the last-resort NDVI source when neither citra_database bands nor a
    direct ndvi_file upload are available.

    Resizes the RGB image before tiled inference (mirrors
    routers.synthetic_ndvi's own preview sizing) so this stays fast enough
    to run synchronously inside the upload request — a few seconds, not the
    ~80s a full-resolution multi-megapixel drone photo would take tiled at
    native size.

    Reuses routers.synthetic_ndvi's cached model instance (lazy import,
    avoids loading the ~250MB checkpoint twice) rather than loading its own
    copy. Returns None if the checkpoint isn't installed or torch isn't
    available — callers must fall back to the flat NDVI default, never fail
    the upload over this.
    """
    try:
        import io
        import numpy as np
        from PIL import Image as PILImage
        from app.api.synthetic_ndvi import _get_model, _preview_source_image

        model = _get_model()
        img = PILImage.open(io.BytesIO(rgb_content)).convert("RGB")
        img = _preview_source_image(img)
        ndvi_arr = model.predict_full_res(img)
        valid = np.isfinite(ndvi_arr)
        if not valid.any():
            return None
        return ndvi_arr.astype(np.float32), valid
    except Exception as e:
        print(f"[ndvi] synthetic (Pix2Pix) generation failed: {e}")
        return None


def _georeference_ndvi_array(ndvi_arr, valid_mask, footprint: dict) -> dict | None:
    """
    Georeference an already-computed NDVI array (from EITHER NIR/Red bands OR
    a direct single-capture NDVI image OR the synthetic model — same shared
    step regardless of source) using the RGB photo's ground footprint (4
    rotated corners from EXIF GPS + altitude + gimbal yaw). The GeoTIFF and
    its north-up preview become the analysis' ndvi_geotiff_path /
    overlay_png_path, so the already-tested ortho pipeline (Pen Tool crop,
    NDVI Klasifikasi, damage hotspots) works for single captures too.

    Note: the map PREVIEW of this image is reprojected north-up (Leaflet's
    imageOverlay can't render a rotated image). The underlying analysis
    (area, NDVI stats, Pen Tool crops) is computed from the true rotated
    raster via rasterio, not from the preview image.

    Returns {"stats": <_classify_ndvi_pixels dict>, "paths": <NdviAnalysis
    path/bounds columns>}, or None if georeferencing fails for any reason —
    caller should fall back to the simpler average-only computation rather
    than fail the upload.
    """
    try:
        import numpy as np
        import rasterio
        from rasterio import Affine
        from PIL import Image as PILImage
        # Lazy import: orthomosaic.py imports FROM this module (reverse_geocode),
        # so importing it back at module load time would be circular. Safe here
        # since by request time both modules are already fully loaded.
        from app.api.fields import bounds_to_geom
        from app.api.orthomosaic import (
            _classify_ndvi_pixels, _ndvi_colormap, _calc_area_ha, _reproject_to_north_up,
        )

        h, w = ndvi_arr.shape
        if h < 2 or w < 2 or not valid_mask.any():
            return None
        ndvi_arr = np.where(valid_mask, ndvi_arr, np.nan).astype(np.float32)

        sw, se, ne, nw = footprint["coords"]  # each [lat, lng]
        x0, y0 = nw[1], nw[0]
        x1, y1 = ne[1], ne[0]
        x2, y2 = sw[1], sw[0]
        # Affine mapping pixel->lng/lat from 3 known corners: (0,0)->NW,
        # (w,0)->NE, (0,h)->SW. Correct regardless of yaw rotation, since the
        # rotation is already baked into the corner coordinates themselves.
        transform = Affine((x1 - x0) / w, (x2 - x0) / h, x0,
                            (y1 - y0) / w, (y2 - y0) / h, y0)

        uid          = uuid.uuid4().hex
        stored_name  = f"ortho/ortho_{uid}.tif"
        preview_name = f"ortho/ortho_{uid}_preview.png"
        upload_dir("ortho")
        tif_path     = os.path.join(upload_dir(), stored_name)
        preview_path = os.path.join(upload_dir(), preview_name)

        with rasterio.open(
            tif_path, "w", driver="GTiff", height=h, width=w, count=1,
            dtype="float32", crs="EPSG:4326", transform=transform, nodata=np.nan,
        ) as dst:
            dst.write(ndvi_arr, 1)

        all_lats = [sw[0], se[0], ne[0], nw[0]]
        all_lngs = [sw[1], se[1], ne[1], nw[1]]
        bounds = {"west": min(all_lngs), "east": max(all_lngs),
                  "south": min(all_lats), "north": max(all_lats)}

        # Preview reprojected onto a north-up grid — Leaflet's imageOverlay
        # can't rotate an image. The stored GeoTIFF above keeps the true
        # rotated transform for correct Pen Tool cropping.
        preview_arr, _ = _reproject_to_north_up(ndvi_arr, transform, bounds)
        preview_img = _ndvi_colormap(preview_arr, np.isfinite(preview_arr))
        if max(preview_img.size) > 3000:
            preview_img.thumbnail((3000, 3000), PILImage.LANCZOS)
        preview_img.save(preview_path, "PNG")

        field_area_ha = _calc_area_ha(footprint["coords"])
        stats = _classify_ndvi_pixels(ndvi_arr, valid_mask, transform, field_area_ha)
        print(f"[single-capture ndvi] georeferenced ok: {w}x{h}px, avg_ndvi={stats['avg_ndvi']}")
        return {"stats": stats, "paths": {
            "ndvi_geotiff_path": stored_name, "overlay_png_path": preview_name,
            "overlay_bounds": bounds_to_geom(bounds)}}
    except Exception as exc:
        print(f"[single-capture ndvi] georeference failed, falling back to average-only: {exc}")
        return None


def _captured_at(exif_date: str | None) -> datetime | None:
    # shortcut: EXIF DateTimeOriginal has no timezone; assume WIB (drones fly in Indonesia), M3 reads OffsetTime
    try:
        return datetime.strptime(exif_date, "%Y:%m:%d %H:%M:%S").replace(tzinfo=WIB)
    except (TypeError, ValueError):
        return None


def _metadata_status(exif: dict) -> str:
    """complete: GPS + altitude + capture time; stripped: none of those and no camera."""
    has = [exif["latitude"] is not None, bool(exif["flight_altitude"] or exif["altitude"]),
           exif["capture_date"] is not None]
    if all(has):
        return "complete"
    return "partial" if any(has) or exif["camera_model"] else "stripped"


def _field_name(db: Session, field_id: int | None) -> str | None:
    f = db.get(Field, field_id) if field_id else None
    return f.name if f else None


@router.post("/upload", response_model=ImageOut, status_code=status.HTTP_201_CREATED)
async def upload_image(
    response: Response,
    file: UploadFile = File(...),
    ndvi_file: UploadFile | None = File(None),
    field_name: str | None = Form(None),
    farmer_name: str | None = Form(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Upload foto drone JPEG (disimpan utuh tanpa kompresi).

    Proses otomatis:
    1. Extract EXIF GPS + metadata
    2. Hitung ground footprint dari altitude + camera specs
    3. Reverse geocode GPS → Provinsi, Kabupaten, Kecamatan
    4. Auto-create Field dengan polygon = image footprint
    5. Link image ke field yang baru dibuat; analisis NDVI inline (sampai M3)

    Foto yang sama (sha256 sama) dari user yang sama → kembalikan image lama (200).
    """
    # Validasi extension
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Format file tidak didukung ({ext}). Gunakan: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
        )

    # Baca file content
    content = await file.read()
    file_size = len(content)

    max_mb = get_settings().max_upload_mb
    if file_size > max_mb * 1024 * 1024:
        raise HTTPException(
            status_code=400,
            detail=f"Ukuran file terlalu besar ({file_size // 1024 // 1024} MB). Maksimal: {max_mb} MB"
        )
    if not content.startswith(b"\xff\xd8\xff"):
        raise HTTPException(status_code=400, detail="File bukan foto JPEG yang valid")

    sha256 = hashlib.sha256(content).hexdigest()
    existing = db.scalars(select(Image).where(Image.uploader_id == current_user.id,
                                              Image.sha256 == sha256)).first()
    if existing:
        existing.deleted_at = None  # re-uploading a deleted photo restores it
        db.commit()
        response.status_code = status.HTTP_200_OK
        return image_to_out(existing, _field_name(db, existing.field_id))

    # Generate unique filename
    unique_name = f"{uuid.uuid4().hex}{ext}"
    file_path = os.path.join(upload_dir(), unique_name)

    # Simpan file ke disk
    with open(file_path, "wb") as f:
        f.write(content)

    print(f"[upload] Saved: {file.filename} -> {unique_name} ({file_size} bytes)")

    # Extract EXIF
    exif = extract_exif(file_path)
    print(f"[upload] EXIF: lat={exif['latitude']}, lng={exif['longitude']}, "
          f"alt={exif['altitude']}, camera={exif['camera_model']}")

    has_gps = exif["latitude"] is not None and exif["longitude"] is not None
    footprint = calc_footprint(exif)
    img = Image(
        uploader_id=current_user.id,
        storage_path=unique_name,
        original_filename=file.filename or "unknown",
        mime_type="image/jpeg",
        size_bytes=file_size,
        sha256=sha256,
        width_px=exif["image_width"],
        height_px=exif["image_height"],
        captured_at=_captured_at(exif["capture_date"]),
        camera_model=exif["camera_model"],
        gps_point=from_shape(Point(exif["longitude"], exif["latitude"]), srid=4326) if has_gps else None,
        altitude_abs_m=exif["altitude"],
        altitude_rel_m=exif["flight_altitude"],
        gimbal_pitch_deg=exif["gimbal_pitch"],
        gimbal_yaw_deg=exif["gimbal_yaw"],
        gimbal_roll_deg=exif.get("gimbal_roll"),
        footprint=coords_to_geom(footprint["coords"]) if footprint else None,
        exif=exif,
        metadata_status=_metadata_status(exif),
    )
    db.add(img)

    # ---- Auto-create field dari image footprint ----
    if has_gps:
        # 1. Cek apakah sudah ada field di lokasi ini
        matched = find_matching_field(exif["latitude"], exif["longitude"], db, current_user.id)

        if matched:
            img.field_id = matched.id
            img.auto_linked = True
            print(f"[upload] Linked to existing field: {matched.name} (id={matched.id})")
        elif footprint:
            # 3. Generate field name: pakai dari form jika ada, lain dari counter
            count = db.scalar(select(func.count()).select_from(Field)
                              .where(Field.owner_id == current_user.id))
            provided_name = (field_name or "").strip()
            petak_name = provided_name if provided_name else f"Petak L{count + 1}"
            if petak_name and not petak_name.startswith("Petak "):
                petak_name = "Petak " + petak_name

            provided_farmer = (farmer_name or "").strip()
            farmer_val = provided_farmer if provided_farmer else (current_user.full_name or current_user.username)

            # Hitung NDVI — prioritas: auto-detect dari citra_database >
            # ndvi_file upload > synthetic (Pix2Pix RGB->NDVI model) > default.
            # ndvi_array_data (kalau ada) dipakai SETELAH field dibuat untuk
            # georeference penuh (Pen Tool, Klasifikasi, hotspot) — sama
            # persis untuk SEMUA sumber (bands, file upload, ATAU sintetis).
            ndvi_default = 0.70
            ndvi_measured = None  # set only from a real computation, never the 0.70 guess
            ndvi_array_data = None
            ndvi_is_synthetic = False
            orig_stem = os.path.splitext(file.filename or "")[0]  # e.g. "DJI_..._D"
            # Hapus suffix _D (atau _d) untuk dapatkan base name
            base_name = re.sub(r'[_-][Dd]$', '', orig_stem)
            nir_path = None if DISABLE_CITRA_DB else _find_band_file(base_name, 'MS_NIR', 'MS_NIR')
            red_path = None if DISABLE_CITRA_DB else _find_band_file(base_name, 'MS_R',   'MS_R')
            if nir_path and red_path:
                ndvi_measured = _compute_ndvi_from_bands(nir_path, red_path)
                ndvi_array_data = _ndvi_array_from_bands(nir_path, red_path)
            elif ndvi_file:
                ndvi_capture_content = await ndvi_file.read()
                ndvi_measured = _compute_ndvi_from_image(ndvi_capture_content)
                ndvi_array_data = _ndvi_array_from_image(ndvi_capture_content)
            else:
                # No real NDVI source at all — generate one via the
                # trained Pix2Pix model instead of a flat guessed
                # default, so RGB-only uploads still get a genuine
                # (if synthetic) classification, not a fabricated number.
                synthetic = _ndvi_array_from_synthetic(content)
                if synthetic is not None:
                    import numpy as np
                    ndvi_array_data = synthetic
                    ndvi_is_synthetic = True
                    ndvi_measured = round(float(np.mean(synthetic[0][synthetic[1]])), 4)
                    print(f"[ndvi] synthetic (Pix2Pix) generated: avg={ndvi_measured}")
                else:
                    print(f"[ndvi] no bands found for '{base_name}' and synthetic model "
                          f"unavailable, using default {ndvi_default}")
            if ndvi_measured is not None:
                ndvi_default = ndvi_measured

            # Generate NDVI colormap PNG + stats jika bands tersedia
            _stats_path = None
            if nir_path and red_path:
                _ndvi_out = os.path.join(upload_dir(), os.path.splitext(unique_name)[0] + '_ndvi.png')
                _generate_ndvi_colormap(nir_path, red_path, _ndvi_out)
                _stats_path = _ndvi_out.replace('_ndvi.png', '_ndvi_stats.json')

            # 4. Create field immediately (tanpa geocode agar tidak blocking)
            new_field = Field(
                owner_id=current_user.id,
                name=petak_name,
                color="#1D9E75",
                farmer_name=farmer_val,
                crop_type="rice",
                status="growing",
                yield_t_per_ha=_ndvi_to_yield(ndvi_default),
                boundary=coords_to_geom(footprint["coords"]),
                damage_causes=[],
            )
            db.add(new_field)
            db.flush()  # field id + image id for the analysis FKs
            img.field_id = new_field.id
            img.auto_linked = True
            db.flush()

            # NDVI available: georeference it so Pen Tool / NDVI Klasifikasi /
            # damage hotspots work on it exactly like a true orthomosaic. Falls
            # back to the simple average if this fails — never blocks the upload.
            source = "synthetic_pix2pix" if ndvi_is_synthetic else "real_multispectral"
            model_name = "pix2pix_v4" if ndvi_is_synthetic else None
            geo = None
            if ndvi_array_data is not None:
                geo = _georeference_ndvi_array(*ndvi_array_data, footprint)
            if geo:
                stats = geo["stats"]
                new_field.yield_t_per_ha = _ndvi_to_yield(stats["avg_ndvi"])
                save_analysis(db, user_id=current_user.id, field=new_field, ndvi_source=source,
                              stats=stats, model_name=model_name, image_id=img.id,
                              area_ha=stats["field_area_ha"], area_source="exif_estimated",
                              **geo["paths"])
            elif ndvi_measured is not None:
                save_analysis(db, user_id=current_user.id, field=new_field, ndvi_source=source,
                              stats={"avg_ndvi": ndvi_measured}, model_name=model_name,
                              image_id=img.id)

            # Enrich NDVI stats JSON with ha per class now that field area is known
            if _stats_path and os.path.exists(_stats_path):
                ground_area_ha = (
                    footprint.get("ground_w", 0) * footprint.get("ground_h", 0) / 10000
                )
                if ground_area_ha > 0:
                    _enrich_stats_with_area(_stats_path, ground_area_ha)

            print(f"[upload] Auto-created field: {new_field.name} (id={new_field.id}), "
                  f"footprint: {footprint['ground_w']:.0f}m × {footprint['ground_h']:.0f}m")

            # 5. Reverse geocode di background — tidak memblokir response
            db.commit()
            _geocode_and_update(new_field.id, exif["latitude"], exif["longitude"])
        else:
            print(f"[upload] Cannot calc footprint (missing altitude/camera data)")

    db.commit()
    db.refresh(img)
    return image_to_out(img, _field_name(db, img.field_id))


@router.get("", response_model=list[ImageOut])
def list_images(
    field_id: int | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Daftar semua image milik user (atau semua jika admin).
    Opsional filter by field_id.
    """
    query = select(Image).where(Image.deleted_at.is_(None)).order_by(Image.id.desc())

    if current_user.role != "admin":
        query = query.where(Image.uploader_id == current_user.id)

    if field_id is not None:
        query = query.where(Image.field_id == field_id)

    return [image_to_out(img, _field_name(db, img.field_id)) for img in db.scalars(query)]


# Names this code writes into upload_dir(): <uuid>.jpg, <uuid>_ndvi.png, <uuid>_ndvi_stats.json,
# <uuid>_cyclegan_ndvi(.png|_stats.json), <uuid>_synthetic_ndvi.png.
IMAGE_FILE_RE = re.compile(r"[0-9a-f]{32}(\.jpe?g|(_synthetic|_cyclegan)?_ndvi(\.png|_stats\.json))")


def stored_file(base, filename: str, pattern: re.Pattern) -> str:
    """Path of a file this app generated directly inside `base`, else 404.
    Allow-list plus resolve(): blocks '..', separators and Windows drive-relative names (D:foo)."""
    base = base.resolve()
    path = (base / filename).resolve()
    if not pattern.fullmatch(filename) or path.parent != base or not path.is_file():
        raise HTTPException(status_code=404, detail="File tidak ditemukan")
    return str(path)


@router.get("/file/{filename}")
def serve_image(filename: str):
    """
    Serve image file langsung dari folder upload.
    Header CORS eksplisit diperlukan agar canvas.toDataURL() tidak diblokir
    (canvas menjadi 'tainted' jika gambar dimuat cross-origin tanpa CORS).
    """
    file_path = stored_file(upload_dir(), filename, IMAGE_FILE_RE)
    return FileResponse(file_path, headers={
        "Access-Control-Allow-Origin": "*",
        "Cross-Origin-Resource-Policy": "cross-origin",
    })


def _get_owned_image(db: Session, image_id: int, user: User, write: bool = False) -> Image:
    img = db.get(Image, image_id)
    if not img or img.deleted_at is not None:
        raise HTTPException(status_code=404, detail="Image tidak ditemukan")
    if img.uploader_id != user.id and (write or user.role != "admin"):
        raise HTTPException(status_code=403, detail="Akses ditolak")
    return img


@router.get("/{image_id}", response_model=ImageOut)
def get_image(
    image_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Ambil metadata satu image."""
    img = _get_owned_image(db, image_id, current_user)
    return image_to_out(img, _field_name(db, img.field_id))


@router.delete("/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_image(
    image_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Hapus image (soft delete). File tetap di disk karena analisis NDVI merujuknya."""
    img = _get_owned_image(db, image_id, current_user, write=True)
    img.deleted_at = func.now()
    db.commit()
