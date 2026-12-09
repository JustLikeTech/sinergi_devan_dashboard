"""Baca batas petak dari GeoJSON, KML, atau SHP dalam ZIP (tanpa dependensi baru).

Semua masukan tidak tepercaya: ZIP tidak pernah diekstrak ke disk dan ukuran terurai dibatasi saat
membaca, XML ditolak bila memuat DOCTYPE/ENTITY, jumlah fitur dan koordinat dibatasi.
"""

from __future__ import annotations

import io
import json
import math
import re
import struct
import xml.etree.ElementTree as ET
import zipfile
import zlib
from dataclasses import dataclass

import numpy as np
import shapely
from pyproj import CRS, Transformer
from pyproj.exceptions import CRSError
from shapely import make_valid
from shapely.errors import ShapelyError
from shapely.geometry import MultiPolygon, Polygon, shape

from app.errors import ApiError

MAX_FEATURES = 500
MAX_UNZIPPED = 50 * 1024 * 1024
MAX_ZIP_MEMBERS = 1000
LON, LAT = (90.0, 145.0), (-12.0, 7.0)  # Indonesia
NAME_KEYS = ("name", "nama", "id")

DETAIL = {
    "invalid_geometry": "Bentuk petak tidak valid.",
    "multipart": "Fitur terdiri dari beberapa bagian; pisahkan menjadi petak terpisah.",
    "out_of_range": "Koordinat di luar wilayah Indonesia; periksa sistem koordinat.",
    "no_crs": "Sistem koordinat tidak diketahui (file .prj tidak ada).",
    "unsupported_shape": "Jenis geometri tidak didukung; gunakan poligon.",
}


def _bad() -> ApiError:
    return ApiError(422, "File tidak dapat dibaca. Gunakan GeoJSON, KML, atau SHP dalam ZIP.", "import_invalid")


@dataclass
class ImportedFeature:
    index: int
    name: str | None
    geom: Polygon | None  # EPSG:4326, valid
    error_code: str | None = None
    error_detail: str | None = None


def _err(index: int, name: str | None, code: str) -> ImportedFeature:
    return ImportedFeature(index, name, None, code, DETAIL[code])


def _name(candidates: dict) -> str | None:
    """First non-empty of name / nama / id (case-insensitive)."""
    low = {str(k).lower(): v for k, v in candidates.items()}
    for key in NAME_KEYS:
        v = low.get(key)
        v = str(v).replace(chr(0), "").strip() if v is not None else ""  # Postgres rejects NUL
        if v:
            return v
    return None


def _finish(index: int, name: str | None, geom, src_crs: CRS | None) -> ImportedFeature:
    try:
        return _finish_one(index, name, geom, src_crs)
    except Exception:  # one bad feature (pyproj, shapely, ...) must not reject the file
        return _err(index, name, "invalid_geometry")


def _finish_one(index: int, name: str | None, geom, src_crs: CRS | None) -> ImportedFeature:
    """One raw shapely geometry -> reprojected, range-checked, valid single Polygon (or a feature error)."""
    if isinstance(geom, MultiPolygon):
        if len(geom.geoms) != 1:
            return _err(index, name, "multipart")
        geom = geom.geoms[0]
    if not isinstance(geom, Polygon) or geom.is_empty:
        return _err(index, name, "unsupported_shape" if not isinstance(geom, Polygon) else "invalid_geometry")
    if src_crs is not None and not src_crs.equals(CRS.from_epsg(4326)):
        t = Transformer.from_crs(src_crs, 4326, always_xy=True)
        geom = shapely.transform(geom, lambda c: np.column_stack(t.transform(c[:, 0], c[:, 1])))
    pts = list(geom.exterior.coords) + [p for r in geom.interiors for p in r.coords]
    if not all(
        math.isfinite(x) and math.isfinite(y) and LON[0] <= x <= LON[1] and LAT[0] <= y <= LAT[1] for x, y, *_ in pts
    ):
        return _err(index, name, "out_of_range")
    fixed = make_valid(
        Polygon([p[:2] for p in geom.exterior.coords], [[p[:2] for p in r.coords] for r in geom.interiors])
    )
    polys = [g for g in getattr(fixed, "geoms", [fixed]) if isinstance(g, Polygon) and g.area > 0]
    if len(polys) != 1:
        return _err(index, name, "invalid_geometry")
    return ImportedFeature(index, name, polys[0])


# ---------------- GeoJSON ----------------


def _crs_from_geojson(doc: dict) -> CRS | None:
    crs = doc.get("crs")
    if not isinstance(crs, dict):
        return None
    ident = str((crs.get("properties") or {}).get("name", ""))
    m = re.search(r"EPSG\D*(\d{4,6})\s*$", ident)
    try:
        return CRS.from_epsg(int(m.group(1))) if m else None  # CRS84 and anything else -> lon/lat
    except CRSError:
        raise _bad() from None


def _parse_geojson(data: bytes) -> list[ImportedFeature]:
    try:
        doc = json.loads(data)
        crs = _crs_from_geojson(doc)
        if doc["type"] == "FeatureCollection":
            feats = doc["features"]
        elif doc["type"] == "Feature":
            feats = [doc]
        elif doc["type"] in ("Polygon", "MultiPolygon", "Point", "MultiPoint", "LineString", "MultiLineString"):
            feats = [{"properties": {}, "geometry": doc}]
        else:
            raise _bad()
        if not isinstance(feats, list) or not feats or len(feats) > MAX_FEATURES:
            raise _bad()
    except (ValueError, KeyError, TypeError, AttributeError, RecursionError, ShapelyError):
        raise _bad() from None
    out = []
    for i, f in enumerate(feats):
        props = f.get("properties") if isinstance(f, dict) else None
        name = _name(props) if isinstance(props, dict) else None
        try:
            g = shape(f["geometry"])
        except (ValueError, KeyError, TypeError, AttributeError, IndexError, ShapelyError):
            out.append(_err(i, name, "invalid_geometry"))
            continue
        out.append(_finish(i, name, g, crs))
    return out


# ---------------- KML ----------------


def _local(tag) -> str:
    return tag.rsplit("}", 1)[-1] if isinstance(tag, str) else ""


def _ring(el) -> list[tuple[float, float]]:
    text = next((c.text for c in el.iter() if _local(c.tag) == "coordinates"), "") or ""
    return [(float(p[0]), float(p[1])) for t in text.split() if len(p := t.split(",")) >= 2]


def _parse_kml(data: bytes) -> list[ImportedFeature]:
    try:
        text = data.decode("utf-8-sig")  # UTF-16 and friends could hide a DOCTYPE from the check below
    except UnicodeDecodeError:
        raise _bad() from None
    if "<!DOCTYPE" in text.upper() or "<!ENTITY" in text.upper():
        raise _bad()
    try:
        root = ET.fromstring(text.encode("utf-8"))
    except (ET.ParseError, ValueError, LookupError):
        raise _bad() from None
    marks = [e for e in root.iter() if _local(e.tag) == "Placemark"]
    if not marks or len(marks) > MAX_FEATURES:
        raise _bad()
    out = []
    for i, pm in enumerate(marks):
        name = next((_name({"name": c.text}) for c in pm if _local(c.tag) == "name"), None)
        polys = [e for e in pm.iter() if _local(e.tag) == "Polygon"]
        if not polys:
            out.append(_err(i, name, "unsupported_shape"))
        elif len(polys) > 1:
            out.append(_err(i, name, "multipart"))
        else:
            try:
                shell = next(e for e in polys[0] if _local(e.tag) == "outerBoundaryIs")
                holes = [_ring(e) for e in polys[0] if _local(e.tag) == "innerBoundaryIs"]
                out.append(_finish(i, name, Polygon(_ring(shell), holes), None))
            except (StopIteration, ValueError):
                out.append(_err(i, name, "invalid_geometry"))
    return out


# ---------------- SHP (stdlib reader) ----------------


def _signed_area(ring) -> float:
    return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:] + ring[:1])) / 2


def _shp_records(shp: bytes):
    """Yield (shape_type, rings) per record; rings = list of point lists. Raises struct.error if truncated."""
    if len(shp) < 100 or struct.unpack(">i", shp[:4])[0] != 9994:
        raise _bad()
    pos = 100
    while pos + 8 <= len(shp):
        _num, words = struct.unpack(">2i", shp[pos : pos + 8])
        body = shp[pos + 8 : pos + 8 + words * 2]
        pos += 8 + words * 2
        if len(body) != words * 2 or words < 2:
            raise _bad()
        stype = struct.unpack("<i", body[:4])[0]
        if stype not in (5, 15, 25):
            yield stype, None
            continue
        nparts, npts = struct.unpack("<2i", body[36:44])
        if nparts < 0 or npts < 0 or 44 + 4 * nparts + 16 * npts > len(body):
            raise _bad()
        starts = list(struct.unpack(f"<{nparts}i", body[44 : 44 + 4 * nparts])) + [npts]
        flat = struct.unpack(f"<{2 * npts}d", body[44 + 4 * nparts : 44 + 4 * nparts + 16 * npts])
        pts = list(zip(flat[::2], flat[1::2]))
        if any(not 0 <= a <= b <= npts for a, b in zip(starts, starts[1:])):
            raise _bad()
        yield stype, [pts[a:b] for a, b in zip(starts, starts[1:])]


def _dbf_names(dbf: bytes | None) -> list[str | None]:
    if not dbf or len(dbf) < 33:
        return []
    n, hlen, rlen = struct.unpack("<IHH", dbf[4:12])
    cols, pos = [], 32
    while pos + 32 <= min(hlen, len(dbf)) and dbf[pos] != 0x0D:
        cols.append((dbf[pos : pos + 11].split(b"\0")[0].decode("ascii", "ignore"), dbf[pos + 16]))
        pos += 32
    out = []
    for i in range(min(n, MAX_FEATURES + 1)):
        rec = dbf[hlen + i * rlen : hlen + (i + 1) * rlen]
        if len(rec) < rlen:
            break
        vals, off = {}, 1
        for cname, width in cols:
            raw = rec[off : off + width]
            off += width
            try:
                vals[cname] = raw.decode("utf-8")
            except UnicodeDecodeError:
                vals[cname] = raw.decode("cp1252", "replace")
        out.append(_name(vals) if rec[:1] != b"*" else None)
    return out


def _parse_shp(shp: bytes, dbf: bytes | None, prj: bytes | None) -> list[ImportedFeature]:
    crs = None
    if prj:
        try:
            crs = CRS.from_wkt(prj.decode("utf-8", "ignore"))
        except CRSError:
            raise _bad() from None
    try:
        recs = []
        for rec in _shp_records(shp):
            recs.append(rec)
            if len(recs) > MAX_FEATURES:
                raise _bad()
        names = _dbf_names(dbf)
    except (struct.error, OverflowError):
        raise _bad() from None
    if not recs:
        raise _bad()
    out = []
    for i, (_stype, rings) in enumerate(recs):
        name = names[i] if i < len(names) else None
        if rings is None:
            out.append(_err(i, name, "unsupported_shape"))
            continue
        shells = []  # [shell, [holes]]
        for ring in rings:
            if len(ring) < 4:
                continue
            if _signed_area(ring) < 0 or not shells:
                shells.append((ring, []))
            else:
                shells[-1][1].append(ring)
        if len(shells) > 1:
            out.append(_err(i, name, "multipart"))
        elif not shells:
            out.append(_err(i, name, "invalid_geometry"))
        else:
            if crs is None and not all(abs(x) <= 180 and abs(y) <= 90 for r in rings for x, y in r):
                out.append(_err(i, name, "no_crs"))
            else:
                out.append(_finish(i, name, Polygon(*shells[0]), crs))
    return out


def _parse_zip(data: bytes) -> list[ImportedFeature]:
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
        infos = [i for i in zf.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX/")]
        if len(infos) > MAX_ZIP_MEMBERS or sum(i.file_size for i in infos) > MAX_UNZIPPED:
            raise _bad()
        shps = [i for i in infos if i.filename.lower().endswith(".shp")]
        if len(shps) != 1:
            raise _bad()
        stem = shps[0].filename[:-4].lower()
        budget = MAX_UNZIPPED

        def read(info) -> bytes | None:
            nonlocal budget
            if info is None:
                return None
            with zf.open(info) as fh:  # never extracted; the cap holds even if the header lies
                blob = fh.read(budget + 1)
            budget -= len(blob)
            if budget < 0:
                raise _bad()
            return blob

        side = lambda ext: next((i for i in infos if i.filename.lower() == stem + ext), None)  # noqa: E731
        return _parse_shp(read(shps[0]), read(side(".dbf")), read(side(".prj")))
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError, OSError, ValueError, zlib.error):
        raise _bad() from None


def parse_features(filename: str, data: bytes) -> tuple[str, list[ImportedFeature]]:
    """-> (import_source, features). ApiError 422 import_invalid when the file as a whole is unusable."""
    ext = filename.lower().rsplit(".", 1)[-1] if "." in filename else ""
    if ext in ("geojson", "json"):
        return "geojson", _parse_geojson(data)
    if ext == "kml":
        return "kml", _parse_kml(data)
    if ext == "zip":
        return "shp", _parse_zip(data)
    raise _bad()
