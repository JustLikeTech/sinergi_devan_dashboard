from datetime import UTC, datetime

import numpy as np
import pytest
from PIL import Image as PILImage
from sqlalchemy import select
from test_pipeline import georef_cols, make_image

from app.models import AuditLog, ModelVersion, NdviAnalysis, User
from app.processing import inference
from app.processing.pipeline import run_analysis
from app.services.sessions import create_session_token


def headers(u):
    return {"Authorization": "Bearer " + create_session_token(u)}


@pytest.fixture
def me(user):
    return headers(user)


@pytest.fixture
def admin(db):
    u = User(
        username="admin1",
        full_name="Admin",
        password_hash="x",
        role="admin",
        status="active",
        age_confirmed_at=datetime.now(UTC),
    )
    db.add(u)
    db.flush()
    return headers(u)


def post(client, me, image, **body):
    return client.post("/api/analyses", headers=me, json={"image_id": image.id, **body})


def finish(db, analysis_id):
    db.commit()
    run_analysis(db, analysis_id, heartbeat=lambda: None)
    db.expire_all()
    return db.get(NdviAnalysis, analysis_id)


def completed(client, db, user, me, tmp_path, **cols):
    img = make_image(db, user, tmp_path, **cols)
    r = post(client, me, img)
    assert r.status_code == 202 and r.json()["status"] == "queued", r.text
    return finish(db, r.json()["id"])


class Boom:
    def predict_tile(self, batch):
        raise AssertionError("generator must not run")


def test_post_rules(client, db, user, me, tmp_path):
    img = make_image(db, user, tmp_path)
    cg = db.scalar(select(ModelVersion.id).where(ModelVersion.family == "cyclegan"))

    def err(status, code, body, image_id=img.id):
        r = client.post("/api/analyses", headers=me, json=body if image_id is None else {"image_id": image_id, **body})
        assert (r.status_code, r.json()["code"]) == (status, code), r.text

    err(422, "one_source", {}, image_id=None)
    err(404, "not_found", {}, image_id=10**9)
    err(422, "invalid_model", {"model_version_id": cg})
    err(422, "bands_missing", {"ndvi_source": "real_multispectral"})
    err(422, "invalid_area", {"manual_area_ha": 0})
    err(422, "invalid_thresholds", {"user_thresholds": {"sehat": 0.9}})
    r = post(client, me, img, manual_area_ha=2, save_geotiff=True)  # save_geotiff is not a request field
    assert r.status_code == 202
    assert client.post("/api/analyses", json={"image_id": img.id}).status_code == 401


def test_cyclegan_allowed_for_comparison(client, db, user, me, tmp_path):
    r = post(client, me, make_image(db, user, tmp_path), ndvi_source="synthetic_cyclegan")
    assert r.status_code == 202
    a = db.get(NdviAnalysis, r.json()["id"])
    assert db.get(ModelVersion, a.model_version_id).family == "cyclegan"


def test_get_body_pct_only_and_georef(client, db, user, me, tmp_path, fake_generator):
    a = completed(client, db, user, me, tmp_path)
    b = client.get(f"/api/analyses/{a.id}", headers=me).json()
    assert b["status"] == "completed_pct_only" and b["warning"].startswith("Luas tidak dapat dihitung")
    assert b["synthetic"] and b["disclaimer"].startswith("NDVI sintetis") and b["can_retry"] is False
    assert b["model"]["name"] == "pix2pix_v4" and b["scheme"]["differs_from_active"] is False
    assert b["overlay"] == {"url": f"/api/analyses/{a.id}/overlay?v=overlay", "bounds": None}
    assert b["total_area_ha"] is None and set(b["thresholds"]) >= {"sehat"} and b["class_breakdown"]
    g = completed(client, db, user, me, tmp_path, **georef_cols(db))
    (s, w), (n, e) = client.get(f"/api/analyses/{g.id}", headers=me).json()["overlay"]["bounds"]
    assert s < n and w < e and -7.3 < s < -7.2


def test_list_own_only_with_filters(client, db, user, me, admin, tmp_path):
    img = make_image(db, user, tmp_path)
    ids = [post(client, me, img).json()["id"] for _ in range(3)]
    rows = client.get("/api/analyses", headers=me).json()
    assert [r["id"] for r in rows] == ids[::-1] and rows[0]["status"] == "queued"
    assert len(client.get("/api/analyses?limit=2", headers=me).json()) == 2
    assert len(client.get(f"/api/analyses?image_id={img.id}&status=queued", headers=me).json()) == 3
    assert client.get("/api/analyses?status=failed", headers=me).json() == []
    assert client.get("/api/analyses", headers=admin).json() == []


def test_overlay_not_ready(client, db, user, me, tmp_path, fake_generator):
    r = post(client, me, make_image(db, user, tmp_path))
    assert client.get(f"/api/analyses/{r.json()['id']}/overlay", headers=me).json()["code"] == "not_ready"
    assert client.get(f"/api/analyses/{r.json()['id']}/overlay", headers=me).status_code == 409
    a = finish(db, r.json()["id"])
    ok = client.get(f"/api/analyses/{a.id}/overlay", headers=me)
    assert ok.status_code == 200 and ok.headers["content-type"] == "image/png"
    assert ok.headers["cache-control"] == "private, max-age=60"
    (tmp_path / a.overlay_png_path).unlink()
    gone = client.get(f"/api/analyses/{a.id}/overlay", headers=me)
    assert (gone.status_code, gone.json()["code"]) == (404, "not_found")


def test_thresholds_recompute_without_inference(client, db, user, me, tmp_path, fake_generator):
    a = completed(client, db, user, me, tmp_path, **georef_cols(db))
    calls, old_overlay = fake_generator.calls, a.overlay_png_path
    before = client.get(f"/api/analyses/{a.id}", headers=me).json()
    size = PILImage.open(tmp_path / old_overlay).size
    inference.set_generator_override(Boom())  # a recompute that touched the generator would fail
    r = client.patch(f"/api/analyses/{a.id}/thresholds", headers=me, json={"lower_bounds": {"sehat": 0.5}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["thresholds"]["sehat"] == 0.5 and body["class_breakdown"] != before["class_breakdown"]
    assert sum(c["pct"] for c in body["class_breakdown"]) == pytest.approx(100, abs=0.1)
    assert body["overlay"]["bounds"] == before["overlay"]["bounds"]  # still matches the footprint
    db.expire_all()
    a = db.get(NdviAnalysis, a.id)
    assert a.user_thresholds == {"sehat": 0.5} and a.overlay_png_path != old_overlay
    assert not (tmp_path / old_overlay).exists() and PILImage.open(tmp_path / a.overlay_png_path).size == size
    reset = client.patch(f"/api/analyses/{a.id}/thresholds", headers=me, json={"lower_bounds": None}).json()
    assert reset["class_breakdown"] == before["class_breakdown"] and reset["thresholds"] == before["thresholds"]
    assert fake_generator.calls == calls and db.get(NdviAnalysis, a.id).user_thresholds is None


def test_thresholds_rules(client, db, user, me, tmp_path, fake_generator):
    queued = post(client, me, make_image(db, user, tmp_path)).json()["id"]
    url = lambda i: f"/api/analyses/{i}/thresholds"  # noqa: E731
    assert client.patch(url(queued), headers=me, json={"lower_bounds": None}).json()["code"] == "not_ready"
    a = completed(client, db, user, me, tmp_path)
    bad = client.patch(url(a.id), headers=me, json={"lower_bounds": {"sehat": 5}})
    assert (bad.status_code, bad.json()["code"]) == (422, "invalid_thresholds")
    assert client.patch(url(10**9), headers=me, json={"lower_bounds": None}).status_code == 404


def test_retry_only_failed(client, db, user, me, tmp_path, fake_generator):
    a = completed(client, db, user, me, tmp_path)
    r = client.post(f"/api/analyses/{a.id}/retry", headers=me)
    assert (r.status_code, r.json()["code"]) == (409, "not_failed")
    a.status, a.error_message, a.worker_id, a.attempts = "failed", "Gagal", "w1", 1
    a.started_at = a.finished_at = datetime.now(UTC)
    a.duration_ms = 5
    db.flush()
    assert client.get(f"/api/analyses/{a.id}", headers=me).json()["can_retry"] is True
    r = client.post(f"/api/analyses/{a.id}/retry", headers=me)
    assert r.status_code == 202 and r.json() == {"id": a.id, "status": "queued"}
    db.expire_all()
    a = db.get(NdviAnalysis, a.id)
    assert (a.error_message, a.worker_id, a.started_at, a.finished_at, a.duration_ms) == (None,) * 5
    assert a.attempts == 1


def test_admin_reads_audited_cannot_write(client, db, user, me, admin, tmp_path, fake_generator):
    a = completed(client, db, user, me, tmp_path)
    a.status = "failed"
    db.flush()
    assert client.get(f"/api/analyses/{a.id}", headers=admin).json()["can_retry"] is False
    a.status = "completed_pct_only"
    db.flush()
    assert client.get(f"/api/analyses/{a.id}/overlay", headers=admin).status_code == 200
    audits = db.scalars(
        select(AuditLog).where(
            AuditLog.action == "admin_view", AuditLog.entity == "ndvi_analysis", AuditLog.entity_id == a.id
        )
    ).all()
    assert len(audits) == 2
    assert (
        client.patch(f"/api/analyses/{a.id}/thresholds", headers=admin, json={"lower_bounds": None}).status_code == 403
    )
    assert client.post(f"/api/analyses/{a.id}/retry", headers=admin).status_code == 403
    assert db.get(NdviAnalysis, a.id).status == "completed_pct_only"


def test_other_user_forbidden(client, db, user, me, tmp_path):
    a = post(client, me, make_image(db, user, tmp_path)).json()["id"]
    siti = User(
        username="siti",
        full_name="Siti",
        password_hash="x",
        user_type="petani",
        status="active",
        age_confirmed_at=datetime.now(UTC),
    )
    db.add(siti)
    db.flush()
    other = headers(siti)
    assert client.get(f"/api/analyses/{a}", headers=other).status_code == 403
    assert client.get(f"/api/analyses/{a}/overlay", headers=other).status_code == 403
    img = make_image(db, user, tmp_path)
    assert post(client, other, img).status_code == 403


def test_v3_uses_its_scheme(client, db, user, me, tmp_path, fake_generator):
    v3 = db.scalar(select(ModelVersion.id).where(ModelVersion.name == "pix2pix_v3"))
    r = post(client, me, make_image(db, user, tmp_path), model_version_id=v3)
    b = client.get(f"/api/analyses/{finish(db, r.json()['id']).id}", headers=me).json()
    assert b["scheme"]["code"] == "thesis_4" and b["scheme"]["differs_from_active"] is True
    assert len(b["class_breakdown"]) == 4 and len(b["thresholds"]) == 4


@pytest.mark.parametrize("route,family", [("synthetic-ndvi", "pix2pix"), ("cyclegan-ndvi", "cyclegan")])
def test_legacy_aliases(client, db, user, me, tmp_path, route, family):
    img = make_image(db, user, tmp_path)
    r = client.post(f"/api/{route}/analyze", headers=me, data={"image_id": img.id})
    assert r.status_code == 202 and r.json()["status"] == "queued"
    assert db.get(ModelVersion, db.get(NdviAnalysis, r.json()["id"]).model_version_id).family == family
    none = client.post(f"/api/{route}/analyze", headers=me, data={})
    assert (none.status_code, none.json()["code"]) == (422, "one_source")


def test_drift_skips_missing_rasters(client, db, user, me, tmp_path, fake_generator):
    from app.models import Field

    f = Field(owner_id=user.id, name="Petak")
    db.add(f)
    db.flush()
    ids = []
    for _ in range(3):
        img = make_image(db, user, tmp_path, field_id=f.id)
        ids.append(finish(db, post(client, me, img).json()["id"]).id)
    url = f"/api/fields/{f.id}/drift"
    assert client.get(url, headers=me).status_code == 200
    (tmp_path / db.get(NdviAnalysis, ids[2]).ndvi_raster_path).unlink()
    r = client.get(url, headers=me)
    assert r.status_code == 200 and r.json()["to_analysis_id"] == ids[1], r.text
    (tmp_path / db.get(NdviAnalysis, ids[1]).ndvi_raster_path).unlink()
    assert client.get(url, headers=me).json()["code"] == "drift_needs_two"


def test_thresholds_on_pct_only_keep_ha_null(client, db, user, me, tmp_path, fake_generator):
    a = completed(client, db, user, me, tmp_path)
    assert a.status == "completed_pct_only"
    before = client.get(f"/api/analyses/{a.id}", headers=me).json()
    b = client.patch(f"/api/analyses/{a.id}/thresholds", headers=me, json={"lower_bounds": {"sehat": 0.5}}).json()
    assert b["class_breakdown"] != before["class_breakdown"] and b["status"] == "completed_pct_only"
    assert all(c["ha"] is None for c in b["class_breakdown"])
    assert b["damaged_ha"] is None and b["area_source"] == "none" and b["total_area_ha"] is None
    assert b["overlay"]["url"] != before["overlay"]["url"]  # cache-busting query changes with the file


def test_thresholds_recompute_ortho_keeps_field_mask(client, db, user, me, tmp_path):
    import rasterio
    from geoalchemy2.shape import from_shape
    from pyproj import Transformer
    from rasterio.transform import from_origin
    from shapely.geometry import box

    from app.models import Field, OrthoMosaic

    x, y = Transformer.from_crs("EPSG:4326", "EPSG:32749", always_xy=True).transform(110.40, -7.25)
    ndvi = np.tile(np.linspace(0.9, -0.9, 40, dtype=np.float32), (40, 1))
    (tmp_path / "orthomosaics").mkdir()
    with rasterio.open(
        tmp_path / "orthomosaics/n.tif",
        "w",
        driver="GTiff",
        height=40,
        width=40,
        count=1,
        dtype="float32",
        crs="EPSG:32749",
        transform=from_origin(x - 200, y + 200, 10, 10),
    ) as ds:
        ds.write(ndvi, 1)
    ortho = OrthoMosaic(
        owner_id=user.id,
        kind="ndvi_real",
        storage_path="orthomosaics/n.tif",
        original_filename="n.tif",
        size_bytes=1,
        sha256="0" * 64,
    )
    to_wgs = Transformer.from_crs("EPSG:32749", "EPSG:4326", always_xy=True)
    (w, s), (e, n) = to_wgs.transform(x - 100, y - 100), to_wgs.transform(x + 100, y + 100)
    f = Field(owner_id=user.id, name="Petak", boundary=from_shape(box(w, s, e, n), srid=4326))
    db.add_all([ortho, f])
    db.flush()
    r = client.post(
        "/api/analyses",
        headers=me,
        json={"orthomosaic_id": ortho.id, "field_id": f.id, "ndvi_source": "real_multispectral"},
    )
    assert r.status_code == 202, r.text
    a = finish(db, r.json()["id"])
    assert a.status == "completed" and 0 < a.valid_pixels < 1600  # pixels outside the field excluded
    before = client.get(f"/api/analyses/{a.id}", headers=me).json()
    r = client.patch(f"/api/analyses/{a.id}/thresholds", headers=me, json={"lower_bounds": {"sehat": 0.3}})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (
        body["class_breakdown"] != before["class_breakdown"]
        and body["overlay"]["bounds"] == before["overlay"]["bounds"]
    )
    assert sum(c["pct"] for c in body["class_breakdown"]) == pytest.approx(100, abs=0.1)
    assert sum(c["pixels"] for c in body["class_breakdown"]) == a.valid_pixels
    assert body["stats"]["valid_pixels"] == a.valid_pixels
    # real_multispectral on an ortho shares the georeferenced path; JPEG-without-footprint is the pct-only test above


def test_thresholds_raster_missing(client, db, user, me, tmp_path, fake_generator):
    a = completed(client, db, user, me, tmp_path)
    old = a.overlay_png_path
    (tmp_path / a.ndvi_raster_path).unlink()
    r = client.patch(f"/api/analyses/{a.id}/thresholds", headers=me, json={"lower_bounds": {"sehat": 0.5}})
    assert (r.status_code, r.json()["code"]) == (409, "raster_missing")
    assert "analisis ulang" in r.json()["detail"]
    db.expire_all()
    assert db.get(NdviAnalysis, a.id).overlay_png_path == old and (tmp_path / old).exists()
    assert not list((tmp_path / "analyses" / str(a.id)).glob("overlay-*"))


def test_legacy_overlay_name_never_deleted(client, db, user, me, tmp_path, fake_generator):
    a = completed(client, db, user, me, tmp_path)
    legacy = tmp_path / "legacy_ndvi.png"
    legacy.write_bytes((tmp_path / a.overlay_png_path).read_bytes())
    a.overlay_png_path = "legacy_ndvi.png"
    db.flush()
    r = client.patch(f"/api/analyses/{a.id}/thresholds", headers=me, json={"lower_bounds": {"sehat": 0.5}})
    assert r.status_code == 200 and legacy.exists()
    assert db.get(NdviAnalysis, a.id).overlay_png_path.startswith(f"analyses/{a.id}/overlay-")


def test_list_status_validated(client, me):
    assert client.get("/api/analyses?status=bogus", headers=me).status_code == 422


def test_layer_overlay_url_resolves(client, db, user, me, tmp_path, fake_generator):
    from geoalchemy2.shape import from_shape
    from shapely.geometry import box

    from app.models import Field

    f = Field(owner_id=user.id, name="Petak L", boundary=from_shape(box(110.4, -7.25, 110.401, -7.249), srid=4326))
    db.add(f)
    db.flush()
    a = completed(client, db, user, me, tmp_path, **georef_cols(db))
    a.field_id = f.id
    db.commit()
    layer = next(m for m in client.get("/api/orthomosaic/", headers=me).json() if m["id"] == a.id)
    assert layer["preview_url"] == f"/api/analyses/{a.id}/overlay"
    r = client.get(layer["preview_url"], headers=me)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"


def test_retry_reopens_finished_batch(client, db, user, me, tmp_path, fake_generator):
    from app.models import UploadBatch

    b = UploadBatch(owner_id=user.id, code="Batch #2026-12-08-09", status="failed", finished_at=datetime.now(UTC))
    db.add(b)
    db.flush()
    a = completed(client, db, user, me, tmp_path)
    a.status, a.batch_id = "failed", b.id
    db.commit()
    assert client.post(f"/api/analyses/{a.id}/retry", headers=me).status_code == 202
    db.expire_all()
    b = db.get(UploadBatch, b.id)
    assert b.status == "processing" and b.finished_at is None


def test_thresholds_after_snapshots_cleared(client, db, user, me, tmp_path, fake_generator):
    a = completed(client, db, user, me, tmp_path)
    a.ndvi_raster_path = None
    db.commit()
    r = client.patch(f"/api/analyses/{a.id}/thresholds", headers=me, json={"lower_bounds": None})
    assert (r.status_code, r.json()["code"]) == (409, "raster_missing")


def test_analysis_body_has_requested_by(client, db, user, me, tmp_path, fake_generator):
    a = completed(client, db, user, me, tmp_path)
    assert client.get(f"/api/analyses/{a.id}", headers=me).json()["requested_by"] == user.id
