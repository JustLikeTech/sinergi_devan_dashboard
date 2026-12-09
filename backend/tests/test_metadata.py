import glob
from datetime import UTC, datetime
from pathlib import Path

import pytest
from PIL import Image

from app.cli import seed
from app.config import BACKEND_DIR
from app.processing.metadata import PhotoMeta, camera_profile_for, footprint_polygon, gsd_m, read_photo_meta

SAMPLES = sorted(glob.glob(str(BACKEND_DIR.parent / "citra_database" / "D" / "*_D.JPG")))


def meta(**kw) -> PhotoMeta:
    base = dict(
        width_px=4000,
        height_px=3000,
        captured_at=None,
        camera_model=None,
        lat=-7.5,
        lng=110.5,
        altitude_abs_m=None,
        altitude_rel_m=None,
        focal_length_mm=None,
        gimbal_pitch_deg=None,
        gimbal_yaw_deg=None,
        gimbal_roll_deg=None,
    )
    return PhotoMeta(**{**base, **kw})


@pytest.mark.skipif(not SAMPLES, reason="citra_database/D not present")
def test_reads_dji_sample():
    m = read_photo_meta(Path(SAMPLES[0]))
    assert m.lat is not None and m.lng is not None
    assert m.camera_model
    assert m.metadata_status in {"complete", "partial"}


def test_stripped_jpeg_meta(tmp_path):
    path = tmp_path / "wa.jpg"
    Image.new("RGB", (64, 48)).save(path)
    m = read_photo_meta(path)
    assert (m.width_px, m.height_px) == (64, 48)
    assert m.metadata_status == "stripped"
    assert "Lokasi GPS" in m.missing


def test_camera_alias(db):
    seed(db)
    assert camera_profile_for(db, "FC300S").model == "DJI Phantom 3 Standard"
    assert camera_profile_for(db, "DJI Mavic 3M RGB").model == "DJI Mavic 3M RGB"
    assert camera_profile_for(db, "Nokia 3310") is None and camera_profile_for(db, None) is None


def test_gsd_needs_nadir(db):
    seed(db)
    profile = camera_profile_for(db, "FC300S")
    assert gsd_m(meta(altitude_rel_m=50, gimbal_pitch_deg=-60), profile) is None
    assert gsd_m(meta(altitude_rel_m=50, gimbal_pitch_deg=-89), None) is None
    assert gsd_m(meta(altitude_rel_m=50, gimbal_pitch_deg=-89), profile) == pytest.approx(
        6.17 * 50 / (3.61 * 4000), abs=1e-9
    )
    poly = footprint_polygon(meta(altitude_rel_m=50, gimbal_pitch_deg=-89, gimbal_yaw_deg=0), profile)
    assert poly.is_valid and poly.contains(poly.centroid) and abs(poly.centroid.x - 110.5) < 1e-6
    assert footprint_polygon(meta(altitude_rel_m=None), profile) is None


def test_captured_at_is_utc(tmp_path):
    def photo(name, offset=None):
        exif = Image.Exif()
        ifd = exif.get_ifd(0x8769)
        ifd[0x9003] = "2026:05:31 08:56:49"
        if offset:
            ifd[0x9011] = offset
        path = tmp_path / name
        Image.new("RGB", (8, 8)).save(path, exif=exif)
        return read_photo_meta(path)

    assert photo("a.jpg").captured_at == datetime(2026, 5, 31, 1, 56, 49, tzinfo=UTC)
    assert photo("b.jpg").captured_at.isoformat() == "2026-05-31T01:56:49+00:00"
    assert photo("c.jpg", "+09:00").captured_at == datetime(2026, 5, 30, 23, 56, 49, tzinfo=UTC)
