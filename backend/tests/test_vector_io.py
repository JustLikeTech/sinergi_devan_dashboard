"""M4.4: GeoJSON / KML / zipped SHP parsing (inputs built in memory)."""

import io
import json
import struct
import zipfile

import pytest
from pyproj import Transformer

from app.errors import ApiError
from app.processing.vector_io import parse_features

SQ = [(113.6, -8.3), (113.601, -8.3), (113.601, -8.301), (113.6, -8.301), (113.6, -8.3)]


def _gj(*geoms, names=None, **extra):
    feats = [
        {"type": "Feature", "properties": {"name": names[i]} if names else {}, "geometry": g}
        for i, g in enumerate(geoms)
    ]
    return json.dumps({"type": "FeatureCollection", "features": feats, **extra}).encode()


def _poly(ring):
    return {"type": "Polygon", "coordinates": [[list(p) for p in ring]]}


def _only(feats):
    assert len(feats) == 1
    return feats[0]


def test_geojson_feature_collection():
    moved = [(x + 0.01, y) for x, y in SQ]
    src, feats = parse_features("a.geojson", _gj(_poly(SQ), _poly(moved), names=["A", "B"]))
    assert src == "geojson" and [f.name for f in feats] == ["A", "B"]
    assert all(f.geom is not None and f.error_code is None for f in feats)


def test_geojson_legacy_crs_member():
    t = Transformer.from_crs(4326, 32749, always_xy=True)
    utm = [t.transform(x, y) for x, y in SQ]
    data = _gj(_poly(utm), crs={"type": "name", "properties": {"name": "urn:ogc:def:crs:EPSG::32749"}})
    f = _only(parse_features("a.json", data)[1])
    got = list(f.geom.exterior.coords)
    assert all(abs(a - c) < 1e-6 and abs(b - d) < 1e-6 for (a, b), (c, d) in zip(got, SQ))


def test_import_rejects_out_of_range():
    swapped = [(y, x) for x, y in SQ]
    f = _only(parse_features("a.geojson", _gj(_poly(swapped)))[1])
    assert f.geom is None and f.error_code == "out_of_range"


def test_invalid_ring_repaired_or_rejected():
    spike = [
        (113.6, -8.3),
        (113.601, -8.3),
        (113.601, -8.301),
        (113.6, -8.301),
        (113.6, -8.3),
        (113.6, -8.3),
        (113.6, -8.2995),
        (113.6, -8.3),
    ]
    bow = [(113.6, -8.3), (113.601, -8.301), (113.601, -8.3), (113.6, -8.301), (113.6, -8.3)]
    a, b = parse_features("a.geojson", _gj(_poly(spike), _poly(bow)))[1]
    assert a.error_code is None and a.geom.geom_type == "Polygon" and a.geom.is_valid
    assert b.geom is None and b.error_code == "invalid_geometry"


def test_multipart_rejected():
    far = [(x + 0.01, y) for x, y in SQ]
    two = {"type": "MultiPolygon", "coordinates": [[[list(p) for p in SQ]], [[list(p) for p in far]]]}
    one = {"type": "MultiPolygon", "coordinates": [[[list(p) for p in SQ]]]}
    a, b = parse_features("a.geojson", _gj(two, one))[1]
    assert a.error_code == "multipart" and b.geom.geom_type == "Polygon"


def test_geojson_point_unsupported_and_garbage():
    f = _only(parse_features("a.geojson", _gj({"type": "Point", "coordinates": [113.6, -8.3]}))[1])
    assert f.error_code == "unsupported_shape"
    for bad in (b"not json", b"[1,2]", b'{"type": "FeatureCollection", "features": []}'):
        with pytest.raises(ApiError) as e:
            parse_features("a.geojson", bad)
        assert e.value.status_code == 422 and e.value.code == "import_invalid"


KML = """<?xml version="1.0" encoding="UTF-8"?>
<kml xmlns="http://www.opengis.net/kml/2.2"><Document>
<Placemark><name>Satu</name><Polygon><outerBoundaryIs><LinearRing><coordinates>
113.6,-8.3,0 113.601,-8.3,0 113.601,-8.301,0 113.6,-8.301,0 113.6,-8.3,0
</coordinates></LinearRing></outerBoundaryIs>
<innerBoundaryIs><LinearRing><coordinates>
113.6002,-8.3002 113.6004,-8.3002 113.6004,-8.3004 113.6002,-8.3004 113.6002,-8.3002
</coordinates></LinearRing></innerBoundaryIs></Polygon></Placemark>
<Placemark><name>Dua</name><Polygon><outerBoundaryIs><LinearRing><coordinates>
113.61,-8.3 113.611,-8.3 113.611,-8.301 113.61,-8.301 113.61,-8.3
</coordinates></LinearRing></outerBoundaryIs></Polygon></Placemark>
</Document></kml>"""


def test_kml_placemarks():
    src, feats = parse_features("a.kml", KML.encode())
    assert src == "kml" and [f.name for f in feats] == ["Satu", "Dua"]
    assert len(feats[0].geom.interiors) == 1 and len(feats[1].geom.interiors) == 0


def test_kml_multigeometry_multipart():
    inner = KML.split("<Placemark>")[2].split("</Placemark>")[0].split("</name>")[1]
    kml = KML.replace("</Placemark>\n<Placemark><name>Dua", f"{inner}</Placemark>\n<Placemark><name>Dua", 1)
    kml = kml.replace("<Polygon>", "<MultiGeometry><Polygon>", 1).replace("</Polygon>", "</Polygon></MultiGeometry>", 1)
    assert parse_features("a.kml", kml.encode())[1][0].error_code == "multipart"


@pytest.mark.parametrize("head", ['<!DOCTYPE kml [<!ENTITY x "y">]>', "<!doctype kml>"])
def test_kml_doctype_rejected(head):
    with pytest.raises(ApiError) as e:
        parse_features("a.kml", (head + KML).encode())
    assert e.value.status_code == 422 and e.value.code == "import_invalid"


def test_kml_doctype_in_utf16_rejected():
    with pytest.raises(ApiError):
        parse_features("a.kml", ('<!DOCTYPE kml [<!ENTITY x "y">]>' + KML).encode("utf-16"))


def _shp(polys, shape_type=5):
    """polys: list of records, each a list of rings (list of (x, y)). Returns (shp, shx) bytes."""
    recs = []
    for i, rings in enumerate(polys, 1):
        pts = [p for r in rings for p in r]
        starts, n = [], 0
        for r in rings:
            starts.append(n)
            n += len(r)
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        body = struct.pack("<i4d2i", shape_type, min(xs), min(ys), max(xs), max(ys), len(rings), len(pts))
        body += struct.pack(f"<{len(starts)}i", *starts) + b"".join(struct.pack("<2d", *p) for p in pts)
        recs.append(struct.pack(">2i", i, len(body) // 2) + body)
    total = 100 + sum(len(r) for r in recs)
    head = struct.pack(">7i", 9994, 0, 0, 0, 0, 0, total // 2) + struct.pack("<2i8d", 1000, shape_type, *([0.0] * 8))
    return head + b"".join(recs)


def _dbf(names):
    desc = b"NAMA".ljust(11, b"\0") + b"C" + b"\0" * 4 + bytes([30]) + b"\0" * 15
    head = struct.pack("<4BIHH20x", 3, 26, 1, 1, len(names), 32 + 32 + 1, 31) + desc + b"\r"
    return head + b"".join(b" " + n.encode().ljust(30) for n in names)


def _shp_zip(polys, prj_wkt=None, names=None, shape_type=5, stem="lahan"):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr(f"{stem}.shp", _shp(polys, shape_type))
        if names:
            z.writestr(f"{stem}.dbf", _dbf(names))
        if prj_wkt:
            z.writestr(f"{stem}.prj", prj_wkt)
    return buf.getvalue()


def _cw(ring):  # clockwise in x/y
    area = sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:]))
    return ring if area < 0 else ring[::-1]


def test_shp_polygon_with_hole():
    outer = _cw([(113.6, -8.3), (113.601, -8.3), (113.601, -8.301), (113.6, -8.301), (113.6, -8.3)])
    hole = _cw(
        [(113.6002, -8.3002), (113.6004, -8.3002), (113.6004, -8.3004), (113.6002, -8.3004), (113.6002, -8.3002)]
    )[::-1]
    src, feats = parse_features("a.zip", _shp_zip([[outer, hole]], names=["Sawah A"]))
    f = _only(feats)
    assert src == "shp" and f.name == "Sawah A" and len(f.geom.interiors) == 1


def test_shp_two_shells_multipart():
    a = _cw(SQ)
    b = _cw([(x + 0.01, y) for x, y in SQ])
    assert _only(parse_features("a.zip", _shp_zip([[a, b]]))[1]).error_code == "multipart"


def test_shp_utm_reprojected():
    from pyproj import CRS

    t = Transformer.from_crs(4326, 32749, always_xy=True)
    utm = _cw([t.transform(x, y) for x, y in SQ])
    wkt = CRS.from_epsg(32749).to_wkt()
    f = _only(parse_features("a.zip", _shp_zip([[utm]], prj_wkt=wkt))[1])
    want = sorted(SQ[:-1])
    got = sorted(f.geom.exterior.coords[:-1])
    assert all(abs(a - c) < 1e-6 and abs(b - d) < 1e-6 for (a, b), (c, d) in zip(got, want))


def test_shp_without_prj_lonlat_ok():
    f = _only(parse_features("a.zip", _shp_zip([[_cw(SQ)]]))[1])
    assert f.error_code is None and f.name is None


def test_shp_without_prj_projected_rejected():
    t = Transformer.from_crs(4326, 32749, always_xy=True)
    f = _only(parse_features("a.zip", _shp_zip([[_cw([t.transform(x, y) for x, y in SQ])]]))[1])
    assert f.geom is None and f.error_code == "no_crs"


def test_shp_unsupported_shape():
    f = _only(parse_features("a.zip", _shp_zip([[_cw(SQ)]], shape_type=3))[1])
    assert f.error_code == "unsupported_shape"


def test_shp_truncated_is_import_invalid():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("x.shp", _shp([[_cw(SQ)]])[:130])
    with pytest.raises(ApiError) as e:
        parse_features("a.zip", buf.getvalue())
    assert e.value.code == "import_invalid"


def _zip(members):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for n, d in members.items():
            z.writestr(n, d)
    return buf.getvalue()


@pytest.mark.parametrize(
    "name,data",
    [
        ("a.zip", _zip({"readme.txt": b"hi"})),
        ("a.zip", _zip({"a.shp": b"x", "b.shp": b"y"})),
        ("a.zip", b"not a zip"),
        ("a.kmz", b"PK"),
        ("a.txt", b"{}"),
    ],
)
def test_import_invalid_files(name, data):
    with pytest.raises(ApiError) as e:
        parse_features(name, data)
    assert e.value.status_code == 422 and e.value.code == "import_invalid"


def test_import_zip_too_big_uncompressed():
    # 51 MiB of zeros compresses to ~50 KB: the declared size alone exceeds the cap.
    with pytest.raises(ApiError) as e:
        parse_features("a.zip", _zip({"a.shp": bytes(51 * 1024 * 1024)}))
    assert e.value.status_code == 422 and e.value.code == "import_invalid"


def test_zip_lying_header_capped_while_reading(monkeypatch):
    import app.processing.vector_io as v

    monkeypatch.setattr(v, "MAX_UNZIPPED", 1000)
    data = _zip({"a.shp": bytes(5000)})
    # forge declared sizes to 10 bytes (central directory and local header)
    forged = data.replace(struct.pack("<I", 5000), struct.pack("<I", 10))
    with pytest.raises(ApiError) as e:
        parse_features("a.zip", forged)
    assert e.value.code == "import_invalid"


def test_too_many_features():
    sq = _poly(SQ)
    with pytest.raises(ApiError) as e:
        parse_features("a.geojson", _gj(*[sq] * 501))
    assert e.value.code == "import_invalid"


def test_geojson_unknown_types_do_not_500():
    f = _only(parse_features("a.geojson", _gj({"type": "Foo", "coordinates": []}))[1])
    assert f.geom is None and f.error_code == "invalid_geometry"
    with pytest.raises(ApiError) as e:
        parse_features("a.geojson", b'{"type": "FeatureColection", "features": []}')
    assert e.value.code == "import_invalid"


def test_kml_bogus_encoding_is_422():
    with pytest.raises(ApiError) as e:
        parse_features("a.kml", b'<?xml version="1.0" encoding="bogus"?><kml/>')
    assert e.value.status_code == 422 and e.value.code == "import_invalid"


def test_nul_stripped_from_names():
    f = _only(parse_features("a.geojson", _gj(_poly(SQ), names=["a\u0000b"]))[1])
    assert f.name == "ab"
    ring = [(113.6, -8.3), (113.601, -8.3), (113.601, -8.301), (113.6, -8.301), (113.6, -8.3)]
    f = _only(parse_features("a.zip", _shp_zip([[_cw(ring)]], names=["Sawah\u0000\u0000"]))[1])
    assert f.name == "Sawah"


def test_finish_failure_is_per_feature(monkeypatch):
    import app.processing.vector_io as v

    real = v.make_valid
    calls = []

    def boom(g):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("x")
        return real(g)

    monkeypatch.setattr(v, "make_valid", boom)
    a, b = parse_features("a.zip", _shp_zip([[_cw(SQ)], [_cw([(x + 0.01, y) for x, y in SQ])]]))[1]
    assert a.error_code == "invalid_geometry" and b.error_code is None
