import numpy as np
from PIL import Image

from app.processing.classify import ClassDef
from app.processing.raster import find_band_files, ndvi_from_bands


def test_overlay_long_side_capped(tmp_path):
    from app.processing.overlay import write_overlay

    cls = [
        ClassDef("sangat_sehat", "Sangat Sehat", "#1a9850", 0.6, 1.0, False, 1),
        ClassDef("sehat", "Sehat", "#91cf60", 0.4, 0.6, False, 2),
    ]
    idx = np.ones((3000, 5000), np.int8)
    idx[:10] = -1
    out = tmp_path / "o.png"
    write_overlay(idx, cls, out)
    img = Image.open(out)
    assert img.mode == "RGBA" and img.size == (2048, 1229)
    px = np.asarray(img)
    assert px[0, 0, 3] == 0 and tuple(px[600, 1000]) == (0x91, 0xCF, 0x60, 255)


def test_north_up_rotated_footprint():
    from shapely.geometry import Polygon

    from app.processing.overlay import north_up

    fp = Polygon([(0, 0), (1, 0.5), (0.5, 1.5), (-0.5, 1.0)])  # BL, BR, TR, TL, rotated
    arr, tr = north_up(np.zeros((10, 20), np.int8), fp, 30)
    assert tr.b == 0 and tr.d == 0 and (arr == -1).any() and (arr == 0).any()


def test_ndvi_from_bands_and_band_path_guard():
    out = ndvi_from_bands(np.array([[0.0, 3.0]]), np.array([[0.0, 1.0]]))
    assert np.isnan(out[0, 0]) and out[0, 1] == 0.5
    assert find_band_files("../../etc/passwd") is None
