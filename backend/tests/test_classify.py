from types import SimpleNamespace

import numpy as np
import pytest
from affine import Affine
from sqlalchemy import select

from app.errors import ApiError
from app.models import HealthClassScheme
from app.processing.area import choose_area
from app.processing.classify import breakdown, scheme_classes, validate_lower_bounds
from app.processing.overlay import hotspots
from app.processing.raster import GeoRaster, border_black_mask


@pytest.fixture
def seeded(db, monkeypatch):
    from app import cli

    monkeypatch.setattr(cli, "_sha256", lambda path: None)
    cli.seed(db)


def classes_of(db, code):
    sid = db.scalar(select(HealthClassScheme.id).where(HealthClassScheme.code == code))
    return scheme_classes(db, sid)


def test_boundaries_half_open(db, seeded):
    cls = classes_of(db, "model_v4_5")
    ndvi = np.array([[-0.01, 0.0, 0.2, 0.4, 0.6, 1.0]], dtype=np.float32)
    b = breakdown(ndvi, np.ones_like(ndvi, bool), cls, None)
    names = [cls[i].code for i in b.class_index[0]]
    assert names == ["non_vegetasi", "rusak", "kurang_sehat", "sehat", "sangat_sehat", "sangat_sehat"]


def test_nodata_excluded_from_breakdown(db, seeded):
    rgb = np.full((100, 100, 3), 120, np.uint8)
    rgb[:20] = rgb[-20:] = 0
    rgb[:, :20] = rgb[:, -20:] = 0
    rgb[50, 50] = 0  # black interior pixel stays valid
    nodata = border_black_mask(rgb)
    assert not nodata[50, 50]
    valid = ~nodata
    ndvi = np.full((100, 100), 0.5, np.float32)
    ndvi[40:60, 40:60] = 0.1
    b = breakdown(ndvi, valid, classes_of(db, "model_v4_5"), None)
    assert b.valid_pixels == 3600 and b.nodata_pixels == 6400
    assert abs(sum(r["pct"] for r in b.rows) - 100) <= 0.01


def test_nan_is_nodata(db, seeded):
    ndvi = np.array([[np.nan, 0.5]], np.float32)
    b = breakdown(ndvi, np.ones((1, 2), bool), classes_of(db, "model_v4_5"), None)
    assert b.valid_pixels == 1 and b.nodata_pixels == 1


def test_damaged_against_vegetated(db, seeded):
    ndvi = np.array([-0.5] * 40 + [0.1] * 0 + [0.0] * 30 + [0.5] * 30, np.float32).reshape(10, 10)
    b = breakdown(ndvi, np.ones((10, 10), bool), classes_of(db, "model_v4_5"), None)
    assert b.damaged_pct == 50.00


def test_thesis4_no_non_veg(db, seeded):
    cls = classes_of(db, "thesis_4")
    assert "non_vegetasi" not in [c.code for c in cls]
    ndvi = np.array([-0.5] * 25 + [0.5] * 75, np.float32).reshape(10, 10)
    assert breakdown(ndvi, np.ones((10, 10), bool), cls, None).damaged_pct == 25.00


def test_ha_split(db, seeded):
    ndvi = np.array([0.5] * 25 + [0.7] * 75, np.float32).reshape(10, 10)
    b = breakdown(ndvi, np.ones((10, 10), bool), classes_of(db, "model_v4_5"), 2.0)
    assert {r["class"]: r["ha"] for r in b.rows}["sehat"] == 0.5
    assert breakdown(ndvi, np.ones((10, 10), bool), classes_of(db, "model_v4_5"), None).damaged_ha is None


def test_lower_bounds_must_descend(db, seeded):
    cls = classes_of(db, "model_v4_5")
    for bad in ({"sehat": 0.7}, {"sehat": 1.5}, {"bogus": 0.1}):
        with pytest.raises(ApiError) as e:
            validate_lower_bounds(cls, bad)
        assert e.value.status_code == 422 and e.value.code == "invalid_thresholds"
    validate_lower_bounds(cls, {"sehat": 0.5})
    over = scheme_classes(
        db,
        cls[0] and db.scalar(select(HealthClassScheme.id).where(HealthClassScheme.code == "model_v4_5")),
        {"sehat": 0.5},
    )
    assert over[1].lo == 0.5 and over[0].lo == 0.6 and over[2].hi == 0.5 and over[0].hi == 1.0 and over[-1].lo == -1.0


def test_hotspots_need_georef(db, seeded):
    cls = classes_of(db, "model_v4_5")
    assert hotspots(np.zeros((20, 20), np.int8), cls, None, None) == []


def test_hotspots_cluster(db, seeded):
    cls = classes_of(db, "model_v4_5")
    idx = np.zeros((20, 20), np.int8)
    idx[5:10, 5:10] = [c.code for c in cls].index("rusak")
    out = hotspots(idx, cls, Affine(1e-5, 0, 110.0, 0, -1e-5, -7.0), "EPSG:4326")
    assert len(out) == 1 and out[0]["pixel_count"] == 25 and out[0]["area_ha"] > 0


def test_area_order():
    ras = GeoRaster(
        np.zeros((1, 10, 10)), np.ones((10, 10), bool), Affine(1.0, 0, 500000, 0, -1.0, 9000000), "EPSG:32749"
    )
    profile = SimpleNamespace(sensor_width_mm=6.17, focal_length_mm=3.61)
    image = SimpleNamespace(
        gps_point=object(), width_px=4000, altitude_rel_m=100, gimbal_pitch_deg=-90, focal_length_mm=3.61
    )
    field = SimpleNamespace(boundary=object(), area_ha_polygon=3.0)
    manual = SimpleNamespace(area_source="manual", total_area_ha=5)
    plain = SimpleNamespace(area_source=None, total_area_ha=None)
    assert choose_area(manual, image, ras, field, profile, 100) == (5.0, "manual")
    area, src = choose_area(plain, None, ras, field, profile, 10000)
    assert src == "geotiff_crs" and area == pytest.approx(1.0, rel=1e-3)  # 10000 px x 1 m2
    area, src = choose_area(plain, image, None, field, profile, 10000)
    gsd = 6.17 * 100 / (3.61 * 4000)
    assert src == "exif_estimated" and area == pytest.approx(10000 * gsd**2 / 10000)
    tilted = SimpleNamespace(**{**image.__dict__, "gimbal_pitch_deg": -45})
    assert choose_area(plain, tilted, None, field, profile, 10) == (3.0, "field_polygon")
    assert choose_area(plain, None, None, None, None, 10) == (None, "none")
