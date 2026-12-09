"""M3.8: orthomosaic upload stores and describes only; analyses are queued and run by the pipeline."""

import hashlib
import io
from pathlib import Path

import numpy as np
import pytest
import rasterio
from geoalchemy2.shape import from_shape
from PIL import Image as PILImage
from pyproj import Transformer
from rasterio.transform import from_origin
from shapely.geometry import box
from sqlalchemy import func, select

from app.models import AuditLog, Field, NdviAnalysis, OrthoMosaic, User
from app.processing.pipeline import run_analysis
from tests.test_images import admin, auth, other  # noqa: F401  (fixtures)

LNG, LAT = 110.40, -7.25
UTM = Transformer.from_crs("EPSG:4326", "EPSG:32749", always_xy=True)
WGS = Transformer.from_crs("EPSG:32749", "EPSG:4326", always_xy=True)


def make_tif(
    tmp_path: Path, name="m.tif", *, kind="rgb", size=200, px=10.0, crs="EPSG:32749", nodata=None, valid=None
) -> bytes:
    """Synthetic GeoTIFF centred on LNG/LAT. `valid` = (r0, r1, c0, c1); outside it pixels are 0 (rgb) or NaN (ndvi)."""
    x, y = UTM.transform(LNG, LAT)
    h = size * px / 2
    count, dtype = (3, "uint8") if kind == "rgb" else (1, "float32")
    if kind == "rgb":
        data = np.random.default_rng(1).integers(60, 200, (3, size, size)).astype("uint8")
    else:
        data = np.tile(np.linspace(0.9, -0.9, size, dtype="float32"), (1, size, 1))
    if valid:
        r0, r1, c0, c1 = valid
        mask = np.ones((size, size), bool)
        mask[r0:r1, c0:c1] = False
        data[:, mask] = 0 if kind == "rgb" else np.nan
    kw = {"crs": crs, "transform": from_origin(x - h, y + h, px, px)} if crs else {}
    path = tmp_path / name
    with rasterio.open(
        path, "w", driver="GTiff", height=size, width=size, count=count, dtype=dtype, nodata=nodata, **kw
    ) as ds:
        ds.write(data)
    return path.read_bytes()


def upload(client, headers, data: bytes, kind="rgb", name="m.tif", **form):
    return client.post(
        "/api/orthomosaic/upload",
        headers=headers,
        data={"kind": kind, **form},
        files={"file": (name, data, "image/tiff")},
    )


def run(db, analysis_id):
    db.commit()
    run_analysis(db, analysis_id, heartbeat=lambda: None)
    db.expire_all()
    return db.get(NdviAnalysis, analysis_id)


def analyse(client, db, headers, mosaic_id, **body):
    r = client.post("/api/analyses", headers=headers, json={"orthomosaic_id": mosaic_id, **body})
    assert r.status_code == 202, r.text
    return run(db, r.json()["id"])


def test_geotiff_stored_unchanged(client, auth, db, tmp_path):
    data = make_tif(tmp_path)
    r = upload(client, auth, data)
    assert r.status_code == 201, r.text
    body = r.json()
    row = db.get(OrthoMosaic, body["id"])
    assert hashlib.sha256((tmp_path / row.storage_path).read_bytes()).hexdigest() == hashlib.sha256(data).hexdigest()
    assert row.sha256 == hashlib.sha256(data).hexdigest() and row.size_bytes == len(data)
    assert row.kind == "rgb" and row.crs_epsg == 32749 and (row.width_px, row.height_px) == (200, 200)
    assert float(row.pixel_size_m) == 10.0
    b = body["bounds"]  # EPSG:4326, around the raster's true location
    assert b["west"] < LNG < b["east"] and b["south"] < LAT < b["north"] and b["east"] - b["west"] < 0.05
    assert body["crs_epsg"] == 32749 and body["mosaic_type"] == "rgb"
    assert row.nodata_value is None


@pytest.mark.filterwarnings("ignore::rasterio.errors.NotGeoreferencedWarning")  # a CRS-less TIFF is the point
def test_geotiff_without_crs_rejected(client, auth, db, tmp_path):
    r = upload(client, auth, make_tif(tmp_path, crs=None))
    assert r.status_code == 422 and r.json()["code"] == "no_crs"
    assert not list((tmp_path / "ortho").glob("*"))
    assert db.scalar(select(func.count()).select_from(OrthoMosaic)) == 0


def test_not_a_geotiff_and_wrong_bands(client, auth, tmp_path):
    r = upload(client, auth, b"hello world")
    assert r.status_code == 415 and r.json()["code"] == "unsupported_file"
    r = upload(client, auth, make_tif(tmp_path, kind="ndvi"), kind="rgb")  # one band cannot be RGB
    assert r.status_code == 422 and r.json()["code"] == "invalid_bands"
    assert upload(client, auth, make_tif(tmp_path), kind="foo").status_code == 422
    assert not list((tmp_path / "ortho").glob("*"))


def test_geotiff_nodata_not_counted(client, auth, db, tmp_path, fake_generator):
    data = make_tif(tmp_path, nodata=0, valid=(50, 150, 50, 150))
    mosaic = upload(client, auth, data).json()
    assert mosaic["nodata_value"] == 0
    a = analyse(client, db, auth, mosaic["id"])
    assert a.status == "completed" and a.valid_pixels == 100 * 100 and a.nodata_pixels == 30000
    assert sum(r["pixels"] for r in a.class_breakdown) == 10000


def test_geotiff_area_in_utm(client, auth, db, tmp_path, fake_generator):
    mosaic = upload(client, auth, make_tif(tmp_path, px=0.1, nodata=0, valid=(50, 150, 50, 150))).json()
    a = analyse(client, db, auth, mosaic["id"])
    assert a.area_source == "geotiff_crs" and float(a.total_area_ha) == 0.0100
    assert a.valid_pixels == 10000


def test_ndvi_real_ortho_uses_band(client, auth, db, tmp_path, fake_generator):
    mosaic = upload(client, auth, make_tif(tmp_path, kind="ndvi"), kind="ndvi_real").json()
    assert mosaic["mosaic_type"] == "ndvi"
    a = analyse(client, db, auth, mosaic["id"], ndvi_source="real_multispectral")
    assert fake_generator.calls == 0 and a.ndvi_source == "real_multispectral" and a.model_version_id is None
    assert a.status == "completed" and float(a.ndvi_max) == pytest.approx(0.9, abs=0.01)


def test_clip_masks_outside_field(client, auth, db, tmp_path):
    mosaic = upload(client, auth, make_tif(tmp_path, kind="ndvi"), kind="ndvi_real").json()
    x, y = UTM.transform(LNG, LAT)
    (w, s), (e, n) = WGS.transform(x - 200, y - 200), WGS.transform(x + 200, y + 200)  # 40x40 of 200x200 px
    owner = db.get(OrthoMosaic, mosaic["id"]).owner_id
    f = Field(owner_id=owner, name="Petak", boundary=from_shape(box(w, s, e, n), srid=4326))
    db.add(f)
    db.flush()
    r = client.post(f"/api/orthomosaic/{mosaic['id']}/clip/{f.id}", headers=auth)
    assert r.status_code == 202 and r.json()["status"] == "queued", r.text
    a = run(db, r.json()["id"])
    assert a.field_id == f.id and a.ndvi_source == "real_multispectral" and a.orthomosaic_id == mosaic["id"]
    assert 0 < a.valid_pixels <= 41 * 41 and a.valid_pixels < 40000
    assert db.get(Field, f.id).latest_analysis_id == a.id


def test_clip_rgb_uses_pix2pix_and_rules(client, auth, other, db, tmp_path):
    mosaic = upload(client, auth, make_tif(tmp_path)).json()
    owner = db.get(OrthoMosaic, mosaic["id"]).owner_id
    f = Field(owner_id=owner, name="Petak")
    db.add(f)
    db.flush()
    r = client.post(f"/api/orthomosaic/{mosaic['id']}/clip/{f.id}", headers=auth)
    assert r.status_code == 202
    assert db.get(NdviAnalysis, r.json()["id"]).ndvi_source == "synthetic_pix2pix"
    assert client.post(f"/api/orthomosaic/{mosaic['id']}/clip/{f.id}", headers=other).status_code == 404
    assert client.post(f"/api/orthomosaic/{mosaic['id']}/clip/999999", headers=auth).status_code == 404
    assert client.post(f"/api/orthomosaic/999999/clip/{f.id}", headers=auth).status_code == 404


def test_ortho_upload_not_queued(client, auth, db, tmp_path):
    assert upload(client, auth, make_tif(tmp_path)).status_code == 201
    assert upload(client, auth, make_tif(tmp_path, kind="ndvi", name="n.tif"), kind="ndvi_real").status_code == 201
    assert db.scalar(select(func.count()).select_from(NdviAnalysis)) == 0


def test_duplicate_returns_existing_and_restores(client, auth, other, db, tmp_path):
    data = make_tif(tmp_path)
    first = upload(client, auth, data).json()
    again = upload(client, auth, data)
    assert again.status_code == 200 and again.json()["id"] == first["id"]
    assert len(list((tmp_path / "ortho").glob("*.tif"))) == 1  # the second copy was removed
    assert client.delete(f"/api/orthomosaic/{first['id']}", headers=auth).status_code == 204
    restored = upload(client, auth, data)
    assert restored.status_code == 200 and restored.json()["id"] == first["id"]
    assert db.get(OrthoMosaic, first["id"]).deleted_at is None
    assert upload(client, other, data).status_code == 201  # another user: a new mosaic


def test_list_and_preview_served(client, auth, other, tmp_path):
    mosaic = upload(client, auth, make_tif(tmp_path)).json()
    rows = client.get("/api/orthomosaic/", headers=auth).json()
    mine = next(m for m in rows if m["id"] == mosaic["id"])
    assert mine["preview_url"] and mine["mosaic_type"] == "rgb"
    r = client.get(mine["preview_url"], headers=auth)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    img = PILImage.open(io.BytesIO(r.content))
    assert max(img.size) <= 2048 and img.size == (200, 200)
    assert client.get("/api/orthomosaic/", headers=other).json() == []


def test_preview_owner_only(client, auth, other, admin, db, tmp_path):
    m = upload(client, auth, make_tif(tmp_path)).json()
    url = f"/api/orthomosaic/{m['id']}/preview"
    assert m["preview_url"] == url
    r = client.get(url, headers=auth)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert client.get(url, headers=other).status_code == 404
    assert client.get(url, headers=admin).status_code == 200
    assert (
        db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.action == "admin_view", AuditLog.entity == "orthomosaic", AuditLog.entity_id == m["id"])
        )
        == 1
    )


def test_preview_404_without_path_or_file(client, auth, db, tmp_path):
    m = upload(client, auth, make_tif(tmp_path)).json()
    url = f"/api/orthomosaic/{m['id']}/preview"
    row = db.get(OrthoMosaic, m["id"])
    stored = row.preview_path
    row.preview_path = None
    db.commit()
    assert client.get(url, headers=auth).status_code == 404
    row.preview_path = stored
    db.commit()
    from app.services import storage

    storage.resolve(stored).unlink()
    assert client.get(url, headers=auth).status_code == 404


def test_preview_is_decimated(client, auth, tmp_path, monkeypatch):
    from app.api import orthomosaic

    monkeypatch.setattr(orthomosaic, "PREVIEW_SIDE", 64)
    mosaic = upload(client, auth, make_tif(tmp_path)).json()
    r = client.get(mosaic["preview_url"], headers=auth)
    assert PILImage.open(io.BytesIO(r.content)).size == (64, 64)


def test_file_ownership_admin_audit_and_delete(client, auth, other, admin, db, tmp_path):
    data = make_tif(tmp_path)
    m = upload(client, auth, data).json()
    url = f"/api/orthomosaic/{m['id']}/file"
    r = client.get(url, headers=auth)
    assert r.status_code == 200 and r.content == data
    assert client.get(url, headers=other).status_code == 404
    assert client.get(url, headers=admin).status_code == 200
    assert (
        db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.action == "admin_view", AuditLog.entity == "orthomosaic", AuditLog.entity_id == m["id"])
        )
        == 1
    )
    assert client.delete(f"/api/orthomosaic/{m['id']}", headers=admin).status_code == 403
    assert client.delete(f"/api/orthomosaic/{m['id']}", headers=other).status_code == 404
    assert client.delete(f"/api/orthomosaic/{m['id']}", headers=auth).status_code == 204
    assert client.get(url, headers=auth).status_code == 404
    assert client.delete(f"/api/orthomosaic/{m['id']}", headers=auth).status_code == 404
    assert client.get("/api/orthomosaic/999999/file", headers=auth).status_code == 404
    assert db.get(OrthoMosaic, m["id"]).deleted_at is not None
    assert (tmp_path / db.get(OrthoMosaic, m["id"]).storage_path).is_file()  # analyses may still need it


def test_upload_field_must_be_own(client, auth, other, db, tmp_path):
    f = Field(owner_id=db.scalar(select(User.id).where(User.username == "petani2")), name="Petak lain")
    db.add(f)
    db.flush()
    assert upload(client, auth, make_tif(tmp_path), field_id=f.id).status_code == 404
    assert upload(client, other, make_tif(tmp_path), field_id=f.id).status_code == 201


def test_ortho_upload_shares_the_hourly_limit(client, auth, rate_limit_on, tmp_path):
    data = make_tif(tmp_path)
    for _ in range(15):
        assert client.post("/api/batches", headers=auth, json={}).status_code == 201
        assert upload(client, auth, data).status_code in (200, 201)
    r = upload(client, auth, data)
    assert r.status_code == 429 and r.json()["code"] == "rate_limited"


def test_upload_plot_queues_instead_of_computing(client, auth, db, tmp_path, monkeypatch):
    from app.api import orthomosaic

    monkeypatch.setattr(
        orthomosaic,
        "reverse_geocode",
        lambda lat, lng: {"location": "Desa X", "provinsi": "Jawa Tengah", "kabupaten": "Semarang", "kecamatan": "Y"},
    )
    r = client.post(
        "/api/orthomosaic/upload-plot",
        headers=auth,
        data={"name": "Petak A", "farmer": "Pak Tani"},
        files={
            "rgb_file": ("rgb.tif", make_tif(tmp_path), "image/tiff"),
            "ndvi_file": ("ndvi.tif", make_tif(tmp_path, kind="ndvi", name="n.tif"), "image/tiff"),
        },
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["name"] == "Petak A" and len(body["coords"]) == 4 and body["location"] == "Desa X"
    a = db.get(NdviAnalysis, body["analysis_id"])
    assert a.status == "queued" and a.field_id == body["id"] and a.ndvi_source == "real_multispectral"
    assert db.scalar(select(func.count()).select_from(OrthoMosaic).where(OrthoMosaic.field_id == body["id"])) == 2
    assert body["avg_ndvi"] is None  # nothing computed inline
    done = run(db, a.id)
    assert done.status == "completed" and db.get(Field, body["id"]).latest_analysis_id == a.id


@pytest.mark.filterwarnings("ignore::rasterio.errors.NotGeoreferencedWarning")  # a CRS-less TIFF is the point
def test_upload_plot_rgb_only_and_failure_cleanup(client, auth, db, tmp_path, monkeypatch):
    from app.api import orthomosaic

    monkeypatch.setattr(orthomosaic, "reverse_geocode", lambda lat, lng: {})
    r = client.post(
        "/api/orthomosaic/upload-plot",
        headers=auth,
        data={"name": "Petak B"},
        files={"rgb_file": ("rgb.tif", make_tif(tmp_path), "image/tiff")},
    )
    assert r.status_code == 201 and r.json()["analysis_id"] is None
    assert db.scalar(select(func.count()).select_from(NdviAnalysis)) == 0
    before = len(list((tmp_path / "ortho").glob("*")))
    r = client.post(
        "/api/orthomosaic/upload-plot",
        headers=auth,
        data={"name": "Petak C"},
        files={
            "rgb_file": ("rgb.tif", make_tif(tmp_path, name="b.tif", size=100), "image/tiff"),
            "ndvi_file": ("n.tif", make_tif(tmp_path, kind="ndvi", crs=None, name="c.tif"), "image/tiff"),
        },
    )
    assert r.status_code == 422 and r.json()["code"] == "no_crs"
    assert len(list((tmp_path / "ortho").glob("*"))) == before  # the stored RGB of the failed call is gone
    assert db.scalar(select(func.count()).select_from(Field).where(Field.name == "Petak C")) == 0


def _plot(client, headers, rgb: bytes, ndvi: bytes | None = None, name="Petak"):
    files = {"rgb_file": ("rgb.tif", rgb, "image/tiff")}
    if ndvi is not None:
        files["ndvi_file"] = ("ndvi.tif", ndvi, "image/tiff")
    return client.post("/api/orthomosaic/upload-plot", headers=headers, data={"name": name}, files=files)


def test_upload_plot_shares_the_hourly_limit(client, auth, rate_limit_on, tmp_path, monkeypatch):
    from app.api import orthomosaic

    monkeypatch.setattr(orthomosaic, "reverse_geocode", lambda lat, lng: {})
    data = make_tif(tmp_path)
    for _ in range(29):
        assert client.post("/api/batches", headers=auth, json={}).status_code == 201
    assert _plot(client, auth, data).status_code == 201  # 30th
    r = upload(client, auth, data)
    assert r.status_code == 429 and r.json()["code"] == "rate_limited"
    assert _plot(client, auth, data).status_code == 429


def test_kind_mismatch_on_duplicate(client, auth, db, tmp_path):
    data = make_tif(tmp_path)
    first = upload(client, auth, data).json()
    r = upload(client, auth, data, kind="ndvi_real")
    assert r.status_code == 409 and r.json()["code"] == "kind_mismatch"
    assert len(list((tmp_path / "ortho").glob("*.tif"))) == 1  # the new copy was removed
    assert db.get(OrthoMosaic, first["id"]).kind == "rgb"


def test_upload_plot_duplicates_keep_their_field(client, auth, db, tmp_path, monkeypatch):
    from app.api import orthomosaic

    monkeypatch.setattr(orthomosaic, "reverse_geocode", lambda lat, lng: {})
    rgb, ndvi = make_tif(tmp_path), make_tif(tmp_path, kind="ndvi", name="n.tif")
    old = _plot(client, auth, rgb, ndvi, name="Lama").json()
    again = _plot(client, auth, rgb, ndvi, name="Baru")
    assert again.status_code == 201, again.text
    new_id = again.json()["id"]
    assert new_id != old["id"]
    rows = db.scalars(select(OrthoMosaic)).all()
    assert len(rows) == 2 and {m.field_id for m in rows} == {old["id"]}  # no mosaic was re-pointed
    a = db.get(NdviAnalysis, again.json()["analysis_id"])
    assert a.field_id == new_id and a.orthomosaic_id == next(m.id for m in rows if m.kind == "ndvi_real")
    # a kind clash inside upload-plot rolls the whole call back
    r = _plot(client, auth, ndvi, name="Salah")
    assert r.status_code == 409 and r.json()["code"] == "kind_mismatch"
    assert db.scalar(select(func.count()).select_from(Field).where(Field.name == "Salah")) == 0


def test_commit_failure_removes_files(client, auth, db, tmp_path, monkeypatch):
    data = make_tif(tmp_path)

    def boom():
        raise RuntimeError("commit gagal")

    monkeypatch.setattr(db, "commit", boom)
    assert upload(client, auth, data).status_code == 500  # the 500 catch answers instead of re-raising
    assert not list((tmp_path / "ortho").glob("*"))


def test_non_rasterio_describe_failure_is_422(client, auth, db, tmp_path, monkeypatch):
    from app.api import orthomosaic

    def bad(*args, **kwargs):
        raise ValueError("proj gagal")

    monkeypatch.setattr(orthomosaic, "transform_bounds", bad)
    r = upload(client, auth, make_tif(tmp_path))
    assert r.status_code == 422 and r.json()["code"] == "invalid_geotiff"
    assert not list((tmp_path / "ortho").glob("*"))
    assert db.scalar(select(func.count()).select_from(OrthoMosaic)) == 0


def test_raster_and_geocode_work_runs_in_threadpool(client, auth, tmp_path, monkeypatch):
    import asyncio

    from app.api import orthomosaic

    on_loop = {}

    def probe(name, fn):
        def wrapped(*args):
            try:
                asyncio.get_running_loop()
                on_loop[name] = True
            except RuntimeError:  # no running loop here: a worker thread
                on_loop[name] = False
            return fn(*args)

        return wrapped

    monkeypatch.setattr(orthomosaic, "_describe", probe("describe", orthomosaic._describe))
    monkeypatch.setattr(orthomosaic, "reverse_geocode", probe("geocode", lambda lat, lng: {}))
    assert _plot(client, auth, make_tif(tmp_path)).status_code == 201
    assert on_loop == {"describe": False, "geocode": False}
