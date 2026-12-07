"""
routers/images.py — Upload & manage drone images

Endpoints:
    POST   /api/images/upload   → upload JPG, extract EXIF GPS, auto-link to field
    GET    /api/images           → list images (milik user yang login)
    GET    /api/images/{id}      → get satu image metadata
    DELETE /api/images/{id}      → hapus image (file + database)
    GET    /api/images/file/{filename} → serve image file (untuk ditampilkan di frontend)

EXIF extraction:
    - GPS coordinates (lat, lng, altitude)
    - Camera model
    - Capture date
    - Image dimensions
    - Gimbal pitch/yaw (DJI specific, dari XMP metadata)

Auto-link:
    - Cek apakah GPS coordinate jatuh di dalam polygon field yang sudah terdaftar
    - Jika ya, otomatis set field_id
"""

from __future__ import annotations

import glob
import json
import math
import os
import re
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from database import get_db
from models import User, Field, Image
from schemas.image import ImageOut
from routers.auth import get_current_user

router = APIRouter(prefix="/api/images", tags=["Images"])

# Folder penyimpanan (relatif terhadap backend/)
UPLOAD_DIR      = os.path.join(os.path.dirname(os.path.dirname(__file__)), "uploads")
CITRA_DB_DIR    = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "citra_database")
os.makedirs(UPLOAD_DIR, exist_ok=True)

# Set env DISABLE_CITRA_DB=1 to force every upload past the synthetic
# (Pix2Pix) NDVI path, for testing it in isolation from real band files.
DISABLE_CITRA_DB = os.getenv("DISABLE_CITRA_DB") == "1"

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff"}
MAX_FILE_SIZE = 200 * 1024 * 1024  # 200 MB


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

        # Camera model
        result["camera_model"] = exif.get("Model") or exif.get("Make")

        # Capture date
        result["capture_date"] = exif.get("DateTimeOriginal") or exif.get("DateTime")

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
# Point-in-polygon (ray casting) for auto-linking
# ============================================================

def point_in_polygon(lat: float, lng: float, polygon: list[list[float]]) -> bool:
    """
    Ray casting algorithm: cek apakah titik (lat, lng) berada di dalam polygon.
    polygon: [[lat, lng], [lat, lng], ...]
    """
    n = len(polygon)
    if n < 3:
        return False

    inside = False
    j = n - 1
    for i in range(n):
        yi, xi = polygon[i][0], polygon[i][1]
        yj, xj = polygon[j][0], polygon[j][1]
        if ((yi > lat) != (yj > lat)) and (lng < (xj - xi) * (lat - yi) / (yj - yi) + xi):
            inside = not inside
        j = i
    return inside


def find_matching_field(lat: float, lng: float, db: Session, user_id: int) -> Field | None:
    """
    Cari field milik user sendiri yang polygon-nya mengandung titik (lat, lng).
    Hanya milik user sendiri — tidak cross-user agar list petak tetap konsisten.
    """
    fields = db.query(Field).filter(Field.user_id == user_id).all()
    for f in fields:
        try:
            coords = json.loads(f.coords_json) if f.coords_json else []
            if coords and point_in_polygon(lat, lng, coords):
                return f
        except (json.JSONDecodeError, TypeError):
            continue
    return None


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
    stem = os.path.splitext(img.stored_filename)[0]
    ndvi_name  = stem + '_ndvi.png'
    ndvi_path  = os.path.join(UPLOAD_DIR, ndvi_name)
    ndvi_url   = f"/api/images/file/{ndvi_name}" if os.path.exists(ndvi_path) else None
    stats_path = os.path.join(UPLOAD_DIR, stem + '_ndvi_stats.json')
    ndvi_classes = None
    if os.path.exists(stats_path):
        try:
            with open(stats_path) as f:
                ndvi_classes = json.load(f)
        except Exception:
            pass
    return ImageOut(
        id=img.id,
        user_id=img.user_id,
        field_id=img.field_id,
        original_filename=img.original_filename,
        stored_filename=img.stored_filename,
        file_size=img.file_size,
        latitude=img.latitude,
        longitude=img.longitude,
        altitude=img.altitude,
        camera_model=img.camera_model,
        capture_date=img.capture_date,
        image_width=img.image_width,
        image_height=img.image_height,
        gimbal_pitch=img.gimbal_pitch,
        gimbal_yaw=img.gimbal_yaw,
        flight_altitude=img.flight_altitude,
        auto_linked=img.auto_linked,
        field_name=field_name,
        image_url=f"/api/images/file/{img.stored_filename}",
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
    from database import SessionLocal

    def _run():
        geo = reverse_geocode(lat, lng)
        if not any(geo.values()):
            return  # geocode returned nothing useful, skip DB write
        try:
            session = SessionLocal()
            field = session.query(Field).filter(Field.id == field_id).first()
            if field:
                field.location  = geo.get("location")
                field.provinsi  = geo.get("provinsi")
                field.kabupaten = geo.get("kabupaten")
                field.kecamatan = geo.get("kecamatan")
                session.commit()
                print(f"[geocode] Field {field_id} updated: {geo}")
        except Exception as e:
            print(f"[geocode] Background update failed: {e}")
        finally:
            session.close()

    threading.Thread(target=_run, daemon=True).start()


def _find_band_file(base_name: str, band_folder: str, band_suffix: str) -> str | None:
    """
    Cari file band di citra_database/{band_folder}/{base_name}_{band_suffix}.*
    Jika tidak ketemu persis, fallback ke file dengan timestamp terdekat (<=60 detik).
    """
    from datetime import datetime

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
        from routers.synthetic_ndvi import _get_model, _preview_source_image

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


def _georeference_ndvi_array(ndvi_arr, valid_mask, footprint: dict, field_id: int, user_id: int, db, plot_name: str) -> dict | None:
    """
    Georeference an already-computed NDVI array (from EITHER NIR/Red bands OR
    a direct single-capture NDVI image — same shared step regardless of
    source) using the RGB photo's ground footprint (4 rotated corners from
    EXIF GPS + altitude + gimbal yaw). Registers it as this field's NDVI
    orthomosaic so the exact same, already-tested ortho pipeline (Pen Tool
    crop, NDVI Klasifikasi, damage hotspots) works for single captures too —
    zero duplicated geometry/classification logic, and both NDVI sources end
    up producing identical, consistent field-level results.

    Note: the map PREVIEW of this image will be axis-aligned (Leaflet's
    imageOverlay can't render a rotated image), so if gimbal_yaw is far from
    0/90/180/270 the preview thumbnail may look slightly stretched into its
    bounding box. The underlying analysis (area, NDVI stats, Pen Tool crops)
    is unaffected by this — it's computed from the true rotated raster via
    rasterio, not from the preview image.

    Returns the full classification stats dict (from _classify_ndvi_pixels),
    or None if georeferencing fails for any reason — caller should fall back
    to the simpler average-only computation rather than fail the upload.
    """
    try:
        import uuid
        import numpy as np
        import rasterio
        from rasterio import Affine
        from PIL import Image as PILImage
        # Lazy import: orthomosaic.py imports FROM this module (reverse_geocode),
        # so importing it back at module load time would be circular. Safe here
        # since by request time both modules are already fully loaded.
        from routers.orthomosaic import (
            ORTHO_DIR, _classify_ndvi_pixels, _ndvi_colormap, _calc_area_ha, _reproject_to_north_up,
        )
        from models import OrthoMosaic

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
        stored_name  = f"ortho_{uid}.tif"
        preview_name = f"ortho_{uid}_preview.png"
        tif_path     = os.path.join(ORTHO_DIR, stored_name)
        preview_path = os.path.join(ORTHO_DIR, preview_name)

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
        # can't rotate an image, so displaying this rotated-footprint pixel
        # grid as-is (gimbal yaw is rarely exactly 0) would stretch it into
        # its axis-aligned bbox, showing a visibly warped thumbnail. The
        # stored GeoTIFF above keeps the true rotated transform for correct
        # Pen Tool cropping; only the preview needs this correction.
        preview_arr, _ = _reproject_to_north_up(ndvi_arr, transform, bounds)
        preview_img = _ndvi_colormap(preview_arr, np.isfinite(preview_arr))
        if max(preview_img.size) > 3000:
            preview_img.thumbnail((3000, 3000), PILImage.LANCZOS)
        preview_img.save(preview_path, "PNG")

        db.add(OrthoMosaic(
            user_id=user_id, field_id=field_id, name=f"{plot_name} (NDVI)",
            mosaic_type="ndvi", stored_filename=stored_name, preview_filename=preview_name,
            bounds_json=json.dumps(bounds), width=w, height=h,
        ))

        field_area_ha = _calc_area_ha(footprint["coords"])
        stats = _classify_ndvi_pixels(ndvi_arr, valid_mask, transform, field_area_ha)
        print(f"[single-capture ndvi] georeferenced ok: {w}x{h}px, avg_ndvi={stats['avg_ndvi']}")
        return stats
    except Exception as exc:
        print(f"[single-capture ndvi] georeference failed, falling back to average-only: {exc}")
        return None


@router.post("/upload", response_model=ImageOut, status_code=status.HTTP_201_CREATED)
async def upload_image(
    file: UploadFile = File(...),
    ndvi_file: UploadFile | None = File(None),
    field_name: str | None = Form(None),
    farmer_name: str | None = Form(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Upload gambar drone (JPG/PNG/TIFF).

    Proses otomatis:
    1. Extract EXIF GPS + metadata
    2. Hitung ground footprint dari altitude + camera specs
    3. Reverse geocode GPS → Provinsi, Kabupaten, Kecamatan
    4. Auto-create Field dengan polygon = image footprint
    5. Link image ke field yang baru dibuat
    """
    # Validasi extension
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Format file tidak didukung ({ext}). Gunakan: {', '.join(ALLOWED_EXTENSIONS)}"
        )

    # Baca file content
    content = await file.read()
    file_size = len(content)

    if file_size > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=400,
            detail=f"Ukuran file terlalu besar ({file_size // 1024 // 1024} MB). Maksimal: {MAX_FILE_SIZE // 1024 // 1024} MB"
        )

    # Generate unique filename
    unique_name = f"{uuid.uuid4().hex}{ext}"
    file_path = os.path.join(UPLOAD_DIR, unique_name)

    # Simpan file ke disk
    with open(file_path, "wb") as f:
        f.write(content)

    print(f"[upload] Saved: {file.filename} -> {unique_name} ({file_size} bytes)")

    # Extract EXIF
    exif = extract_exif(file_path)
    print(f"[upload] EXIF: lat={exif['latitude']}, lng={exif['longitude']}, "
          f"alt={exif['altitude']}, camera={exif['camera_model']}")

    # ---- Auto-create field dari image footprint ----
    field_id = None
    linked_field_name = None
    auto_linked = "false"

    if exif["latitude"] is not None and exif["longitude"] is not None:
        # 1. Cek apakah sudah ada field di lokasi ini
        matched = find_matching_field(exif["latitude"], exif["longitude"], db, current_user.id)

        if matched:
            field_id = matched.id
            linked_field_name = matched.name
            auto_linked = "true"
            print(f"[upload] Linked to existing field: {matched.name} (id={matched.id})")
        else:
            # 2. Hitung footprint
            footprint = calc_footprint(exif)

            if footprint:
                # 3. Generate field name: pakai dari form jika ada, lain dari counter
                count = db.query(Field).filter(Field.user_id == current_user.id).count()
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
                ndvi_array_data = None
                ndvi_is_synthetic = False
                orig_stem = os.path.splitext(file.filename or "")[0]  # e.g. "DJI_..._D"
                # Hapus suffix _D (atau _d) untuk dapatkan base name
                base_name = re.sub(r'[_-][Dd]$', '', orig_stem)
                nir_path = None if DISABLE_CITRA_DB else _find_band_file(base_name, 'MS_NIR', 'MS_NIR')
                red_path = None if DISABLE_CITRA_DB else _find_band_file(base_name, 'MS_R',   'MS_R')
                if nir_path and red_path:
                    computed = _compute_ndvi_from_bands(nir_path, red_path)
                    if computed is not None:
                        ndvi_default = computed
                        print(f"[ndvi] auto-detected from citra_database: {ndvi_default}")
                    ndvi_array_data = _ndvi_array_from_bands(nir_path, red_path)
                elif ndvi_file:
                    ndvi_capture_content = await ndvi_file.read()
                    computed = _compute_ndvi_from_image(ndvi_capture_content)
                    if computed is not None:
                        ndvi_default = computed
                        print(f"[ndvi] from uploaded ndvi_file (average): {ndvi_default}")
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
                        ndvi_default = round(float(np.mean(synthetic[0][synthetic[1]])), 4)
                        print(f"[ndvi] synthetic (Pix2Pix) generated: avg={ndvi_default}")
                    else:
                        print(f"[ndvi] no bands found for '{base_name}' and synthetic model "
                              f"unavailable, using default {ndvi_default}")
                yield_ha = _ndvi_to_yield(ndvi_default)

                # Generate NDVI colormap PNG + stats jika bands tersedia
                damage_from_ndvi = 0.0
                _stats_path = None
                if nir_path and red_path:
                    _ndvi_out = os.path.join(UPLOAD_DIR, os.path.splitext(unique_name)[0] + '_ndvi.png')
                    _generate_ndvi_colormap(nir_path, red_path, _ndvi_out)
                    # Baca stats yang baru disimpan untuk dapat non_veg percentage
                    _stats_path = _ndvi_out.replace('_ndvi.png', '_ndvi_stats.json')
                    if os.path.exists(_stats_path):
                        try:
                            with open(_stats_path) as _f:
                                _s = json.load(_f)
                            damage_from_ndvi = _s.get('non_veg', 0.0)
                        except Exception:
                            pass

                # 4. Create field immediately (tanpa geocode agar tidak blocking)
                new_field = Field(
                    user_id=current_user.id,
                    name=petak_name,
                    color="#1D9E75",
                    farmer=farmer_val,
                    crop_type="rice",
                    variety=None,
                    status="growing",
                    location=None,
                    provinsi=None,
                    kabupaten=None,
                    kecamatan=None,
                    special_note=("NDVI dihasilkan otomatis oleh model AI (Pix2Pix RGB->NDVI), "
                                  "bukan dari sensor NDVI asli." if ndvi_is_synthetic else None),
                    planted=None,
                    harvest=None,
                    yield_per_ha=yield_ha,
                    avg_ndvi=ndvi_default,
                    damage_percent=damage_from_ndvi,
                    last_monitoring=None,
                    coords_json=json.dumps(footprint["coords"]),
                    damage_causes_json=json.dumps([]),
                    weather_json=None,
                )
                db.add(new_field)
                db.flush()  # assign new_field.id without committing yet — the NDVI
                            # georeference step below needs it for the OrthoMosaic FK

                # NDVI available (either citra_database bands or a direct
                # single-capture upload): georeference it into a real
                # orthomosaic so Pen Tool / NDVI Klasifikasi / damage hotspots
                # work on it exactly like a true orthomosaic. Falls back to
                # the simple average already computed above if this fails for
                # any reason — never blocks the upload itself.
                if ndvi_array_data is not None:
                    ndvi_arr, ndvi_valid = ndvi_array_data
                    full_stats = _georeference_ndvi_array(
                        ndvi_arr, ndvi_valid, footprint, new_field.id, current_user.id, db, petak_name
                    )
                    if full_stats:
                        new_field.avg_ndvi = full_stats["avg_ndvi"]
                        new_field.damage_percent = full_stats["non_veg"]
                        new_field.yield_per_ha = _ndvi_to_yield(full_stats["avg_ndvi"])
                        new_field.ndvi_class_json = json.dumps({
                            "non_veg":  {"pct": full_stats["non_veg"],  "ha": full_stats["non_veg_ha"]},
                            "sparse":   {"pct": full_stats["sparse"],   "ha": full_stats["sparse_ha"]},
                            "moderate": {"pct": full_stats["moderate"], "ha": full_stats["moderate_ha"]},
                            "dense":    {"pct": full_stats["dense"],    "ha": full_stats["dense_ha"]},
                        })
                        new_field.damage_hotspots_json = json.dumps(full_stats.get("damage_hotspots") or [])

                db.commit()
                db.refresh(new_field)

                # Enrich NDVI stats JSON with ha per class now that field area is known
                if _stats_path and os.path.exists(_stats_path):
                    ground_area_ha = (
                        footprint.get("ground_w", 0) * footprint.get("ground_h", 0) / 10000
                    )
                    if ground_area_ha > 0:
                        _enrich_stats_with_area(_stats_path, ground_area_ha)

                field_id = new_field.id
                linked_field_name = new_field.name
                auto_linked = "true"
                print(f"[upload] Auto-created field: {new_field.name} (id={new_field.id}), "
                      f"footprint: {footprint['ground_w']:.0f}m × {footprint['ground_h']:.0f}m")

                # 5. Reverse geocode di background — tidak memblokir response
                _geocode_and_update(new_field.id, exif["latitude"], exif["longitude"])
            else:
                print(f"[upload] Cannot calc footprint (missing altitude/camera data)")

    # Simpan image ke database
    img = Image(
        user_id=current_user.id,
        field_id=field_id,
        original_filename=file.filename or "unknown",
        stored_filename=unique_name,
        file_path=file_path,
        file_size=file_size,
        latitude=exif["latitude"],
        longitude=exif["longitude"],
        altitude=exif["altitude"],
        camera_model=exif["camera_model"],
        capture_date=exif["capture_date"],
        image_width=exif["image_width"],
        image_height=exif["image_height"],
        gimbal_pitch=exif["gimbal_pitch"],
        gimbal_yaw=exif["gimbal_yaw"],
        flight_altitude=exif["flight_altitude"],
        auto_linked=auto_linked,
    )
    db.add(img)
    db.commit()
    db.refresh(img)

    return image_to_out(img, linked_field_name)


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
    query = db.query(Image)

    if current_user.role != "admin":
        query = query.filter(Image.user_id == current_user.id)

    if field_id is not None:
        query = query.filter(Image.field_id == field_id)

    images = query.order_by(Image.id.desc()).all()

    results = []
    for img in images:
        fname = None
        if img.field_id:
            f = db.query(Field).filter(Field.id == img.field_id).first()
            if f:
                fname = f.name
        results.append(image_to_out(img, fname))

    return results


@router.get("/file/{filename}")
def serve_image(filename: str):
    """
    Serve image file langsung dari /uploads/.
    Header CORS eksplisit diperlukan agar canvas.toDataURL() tidak diblokir
    (canvas menjadi 'tainted' jika gambar dimuat cross-origin tanpa CORS).
    """
    file_path = os.path.join(UPLOAD_DIR, filename)
    if not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="File tidak ditemukan")
    return FileResponse(file_path, headers={
        "Access-Control-Allow-Origin": "*",
        "Cross-Origin-Resource-Policy": "cross-origin",
    })


@router.get("/{image_id}", response_model=ImageOut)
def get_image(
    image_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Ambil metadata satu image."""
    img = db.query(Image).filter(Image.id == image_id).first()
    if not img:
        raise HTTPException(status_code=404, detail="Image tidak ditemukan")
    if current_user.role != "admin" and img.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Akses ditolak")

    fname = None
    if img.field_id:
        f = db.query(Field).filter(Field.id == img.field_id).first()
        if f:
            fname = f.name

    return image_to_out(img, fname)


@router.delete("/{image_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_image(
    image_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Hapus image (file + record database)."""
    img = db.query(Image).filter(Image.id == image_id).first()
    if not img:
        raise HTTPException(status_code=404, detail="Image tidak ditemukan")
    if current_user.role != "admin" and img.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Akses ditolak")

    # Hapus file dari disk
    if os.path.exists(img.file_path):
        os.remove(img.file_path)
        print(f"[delete] Removed file: {img.file_path}")

    db.delete(img)
    db.commit()
    return None