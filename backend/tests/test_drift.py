"""M4.8: drift per field on aligned rasters."""

from datetime import UTC, datetime, timedelta

import numpy as np
import rasterio
from rasterio.transform import from_origin
from sqlalchemy import select
from test_analyses import admin, finish, me, post  # noqa: F401
from test_pipeline import _utm_ndvi_tif, env, make_image  # noqa: F401

from app.models import AuditLog, Field, HealthClassScheme, NdviAnalysis
from app.processing.classify import scheme_classes
from app.processing.drift import align_to, compute_ndvi_drift
from app.services.analyses import queue_analysis

T0 = datetime(2026, 1, 1, tzinfo=UTC)
UNALIGNED = "Foto tidak bergeoreferensi; perbandingan per piksel hanya perkiraan."


def _field(db, user):
    f = Field(owner_id=user.id, name="Petak")
    db.add(f)
    db.flush()
    return f


def _photos(client, db, user, me, tmp_path, field, days):
    out = []
    for d in days:
        img = make_image(db, user, tmp_path, field_id=field.id, captured_at=T0 + timedelta(days=d))
        out.append(finish(db, post(client, me, img).json()["id"]).id)
    return out


def _geo_tif(path, lng, lat, n=200, px=0.0001):
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=n,
        width=n,
        count=1,
        dtype="float32",
        crs="EPSG:4326",
        transform=from_origin(lng, lat, px, px),
    ) as ds:
        ds.write(np.tile(np.linspace(0.9, -0.9, n, dtype=np.float32), (n, 1)), 1)


def _orthos(client, db, user, me, tmp_path, field, patch=False, lng1=110.4, wgs=False):
    from app.models import OrthoMosaic

    ids = []
    for i in range(2):
        lng = lng1 if i else 110.4
        if wgs and i:
            _geo_tif(tmp_path / f"o{i}.tif", lng, -7.25)
        else:
            _utm_ndvi_tif(tmp_path / f"o{i}.tif", lng=lng, lat=-7.25)
        if patch and i == 1:  # a damaged patch in the later flight
            with rasterio.open(tmp_path / "o1.tif", "r+") as ds:
                arr = ds.read(1)
                arr[20:30, 20:30] = -0.8
                ds.write(arr, 1)
        o = OrthoMosaic(
            owner_id=user.id,
            kind="ndvi_real",
            storage_path=f"o{i}.tif",
            original_filename="n.tif",
            size_bytes=1,
            sha256=str(i) * 64,
            captured_at=T0 + timedelta(days=i),
        )
        db.add(o)
        db.flush()
        a = queue_analysis(db, user, ortho=o, ndvi_source="real_multispectral", field_id=field.id)
        ids.append(finish(db, a.id).id)
    return ids


def _drift(client, h, fid, a=None, b=None):
    q = "" if a is None else f"?from={a}&to={b}"
    return client.get(f"/api/fields/{fid}/drift{q}", headers=h)


def test_drift_classes_follow_scheme(db, env):
    sid = db.scalar(select(HealthClassScheme.id).where(HealthClassScheme.code == "model_v4_5"))
    d = compute_ndvi_drift(np.full((10, 10), 0.5), np.full((10, 10), 0.1), scheme_classes(db, sid))
    assert {c["class"]: c["pct"] for c in d["class_before"]}["sehat"] == 100.0
    assert {c["class"]: c["pct"] for c in d["class_after"]}["rusak"] == 100.0
    assert d["degraded_pct"] == 100.0 and d["summary"].startswith("Penurunan kesehatan terdeteksi")


def test_align_to_shifts_grid():
    src = np.arange(100, dtype=np.float32).reshape(10, 10)
    out = align_to(src, from_origin(1, 10, 1, 1), "EPSG:32749", (10, 10), from_origin(0, 10, 1, 1), "EPSG:32749")
    assert np.isnan(out[:, 0]).all() and np.array_equal(out[:, 1], src[:, 0])


def test_drift_aligned_when_georeferenced(client, db, user, me, tmp_path):
    f = _field(db, user)
    a, b = _orthos(client, db, user, me, tmp_path, f)
    r = _drift(client, me, f.id, a, b)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["aligned"] is True and j["warning"] is None and (j["from_analysis_id"], j["to_analysis_id"]) == (a, b)
    assert j["drift_score"] == 0.0 and j["field_id"] == f.id


def test_drift_partial_overlap_warns(client, db, user, me, tmp_path):
    f = _field(db, user)
    a, b = _orthos(client, db, user, me, tmp_path, f, lng1=110.4135)  # ~1.5 km east of a 2 km raster
    j = _drift(client, me, f.id, a, b).json()
    assert 15 < j["overlap_pct"] < 35 and j["overlap_ha"] > 0
    assert j["warning"] and "tumpang tindih" in j["warning"]
    full = _drift(client, me, f.id, a, a).status_code  # same id twice is rejected
    assert full == 422


def test_drift_mixed_crs(client, db, user, me, tmp_path):
    f = _field(db, user)
    a, b = _orthos(client, db, user, me, tmp_path, f, wgs=True)  # UTM 49S vs EPSG:4326, same place
    j = _drift(client, me, f.id, a, b).json()
    assert j["aligned"] is True and 60 < j["overlap_pct"] <= 100
    assert j["overlap_ha"] > 0


def test_drift_no_overlap_409(client, db, user, me, tmp_path):
    f = _field(db, user)
    a, b = _orthos(client, db, user, me, tmp_path, f, lng1=111.0)
    r = _drift(client, me, f.id, a, b)
    assert (r.status_code, r.json()["code"]) == (409, "no_overlap")
    assert r.json()["detail"] == "Kedua foto tidak bertumpang tindih"


def test_drift_classes_on_common_pixels(db, env):
    sid = db.scalar(select(HealthClassScheme.id).where(HealthClassScheme.code == "model_v4_5"))
    before = np.full((10, 10), 0.5)
    after = np.full((10, 10), 0.5)
    after[:, 5:] = np.nan  # half of the after-grid is outside
    before[:, 5:] = 0.1  # before differs only where after is missing
    d = compute_ndvi_drift(before, after, scheme_classes(db, sid))
    assert {c["class"]: c["pct"] for c in d["class_before"]}["sehat"] == 100.0


def test_drift_pair_rules(client, db, user, me, tmp_path, fake_generator):
    f = _field(db, user)
    a, b = _photos(client, db, user, me, tmp_path, f, [0, 1])
    r = client.get(f"/api/fields/{f.id}/drift?from={a}", headers=me)
    assert (r.status_code, r.json()["code"]) == (422, "drift_pair_incomplete")
    r = _drift(client, me, f.id, a, a)
    assert (r.status_code, r.json()["code"]) == (422, "drift_same")


def test_recency_without_source(db, user, env):
    from app.processing.pipeline import recency

    a = NdviAnalysis(requested_by=user.id, ndvi_source="synthetic_pix2pix", queued_at=T0, status="queued")
    assert recency(db, a) == T0


def test_drift_hotspot_bounds(client, db, user, me, tmp_path):
    f = _field(db, user)
    a, b = _orthos(client, db, user, me, tmp_path, f, patch=True)
    j = _drift(client, me, f.id, a, b).json()
    assert j["hotspots"] and all(h["bounds"] for h in j["hotspots"])
    (s, w), (n, e) = j["hotspots"][0]["bounds"]
    assert -7.3 < s < n < -7.2 and 110.4 < w < e < 110.5


def test_drift_unaligned_warns(client, db, user, me, tmp_path, fake_generator):
    f = _field(db, user)
    a, b = _photos(client, db, user, me, tmp_path, f, [0, 1])
    j = _drift(client, me, f.id, a, b).json()
    assert j["aligned"] is False and j["warning"] == UNALIGNED
    assert all(h["bounds"] is None for h in j["hotspots"])


def test_drift_defaults_two_newest(client, db, user, me, tmp_path, fake_generator):
    f = _field(db, user)
    only = _photos(client, db, user, me, tmp_path, f, [5])
    r = _drift(client, me, f.id)
    assert (r.status_code, r.json()["code"]) == (409, "drift_needs_two")
    assert r.json()["detail"] == "Butuh minimal dua analisis selesai untuk lahan ini."
    a, b = _photos(client, db, user, me, tmp_path, f, [1, 9])  # capture order, not creation order
    j = _drift(client, me, f.id).json()
    assert (j["from_analysis_id"], j["to_analysis_id"]) == (only[0], b) and a not in (
        j["from_analysis_id"],
        j["to_analysis_id"],
    )


def test_drift_admin_audited(client, db, user, me, admin, tmp_path, fake_generator):  # noqa: F811
    f = _field(db, user)
    a, b = _photos(client, db, user, me, tmp_path, f, [0, 1])
    assert _drift(client, admin, f.id, a, b).status_code == 200
    assert len(list(db.scalars(select(AuditLog).where(AuditLog.action == "admin_view")))) == 1


def test_drift_no_existence_oracle(client, db, user, me, tmp_path, fake_generator):
    f, g = _field(db, user), _field(db, user)
    (a,) = _photos(client, db, user, me, tmp_path, f, [0])
    (c,) = _photos(client, db, user, me, tmp_path, g, [1])
    assert _drift(client, me, f.id, a, c).json()["code"] == "not_same_field"
    assert _drift(client, me, f.id, a, 999999).json()["code"] == "not_found"


def test_drift_corrupt_raster_is_409(client, db, user, me, tmp_path, fake_generator):
    f = _field(db, user)
    a, b = _photos(client, db, user, me, tmp_path, f, [0, 1])
    (tmp_path / db.get(NdviAnalysis, b).ndvi_raster_path).write_bytes(b"garbage")
    r = _drift(client, me, f.id, a, b)
    assert (r.status_code, r.json()["code"]) == (409, "raster_missing")


def test_old_drift_route_gone(client, me):
    assert client.get("/api/synthetic-ndvi/drift/1", headers=me).status_code == 404
