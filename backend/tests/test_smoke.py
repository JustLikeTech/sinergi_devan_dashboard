"""M1.5 smoke tests: the old API, now on PostgreSQL/PostGIS, through app.main."""

import numpy as np
import pytest
from sqlalchemy import func, select

from app.config import BACKEND_DIR
from app.models import Field, Image, ModelVersion, NdviAnalysis

SAMPLE = BACKEND_DIR.parent / "citra_database" / "D" / "DJI_20260530085954_0001_D.JPG"
needs_sample = pytest.mark.skipif(not SAMPLE.is_file(), reason=f"sample JPEG missing: {SAMPLE}")
PASSWORD = "Rahasia#123"


@pytest.fixture
def auth(client):
    r = client.post("/api/auth/register", json={
        "user_type": "petani", "username": "petani1", "password": PASSWORD,
        "full_name": "Petani Satu", "age_confirmed": True})
    assert r.status_code == 201, r.text
    r = client.post("/api/auth/login", json={"username": "petani1", "password": PASSWORD})
    assert r.status_code == 200, r.text
    client.cookies.clear()  # tests pick the user by Bearer; the cookie would win
    return {"Authorization": "Bearer " + r.json()["access_token"]}


@pytest.fixture(autouse=True)
def no_geocode(monkeypatch):
    """Upload starts a Nominatim lookup in a thread on the dev DB; keep tests offline."""
    from app.api import images
    monkeypatch.setattr(images, "_geocode_and_update", lambda *a, **k: None)


def _square(lat, lng, d=0.001):
    return [[lat - d, lng - d], [lat - d, lng + d], [lat + d, lng + d], [lat + d, lng - d]]


def _upload(client, auth, path=SAMPLE):
    with open(path, "rb") as f:
        return client.post("/api/images/upload", headers=auth,
                           files={"file": (path.name, f, "image/jpeg")})


def test_health(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok" and r.json()["db"] == "ok"


def test_frontend_served_same_origin(client):
    r = client.get("/")
    assert r.status_code == 200 and "<html" in r.text.lower()


def test_register_login_me(client, auth):
    r = client.get("/api/auth/me", headers=auth)
    assert r.status_code == 200
    me = r.json()
    assert me["username"] == "petani1" and me["role"] == "user"


def test_login_wrong_password(client, auth):
    r = client.post("/api/auth/login", json={"username": "petani1", "password": "salah"})
    assert r.status_code == 401


def test_create_and_list_field(client, auth):
    body = {"name": "Petak A", "farmer": "Budi", "status": "growing", "planted": "10 Jan 2026",
            "coords": _square(-7.0, 110.0), "damage_causes": ["flood"], "special_note": "x"}
    r = client.post("/api/fields", json=body, headers=auth)
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["coords"] == body["coords"]
    assert 4.5 < f["area_ha"] < 5.0          # ~222 m x 220 m, from PostGIS ST_Area
    assert f["planted"] == "10 Jan 2026" and f["damage_causes"] == ["flood"]
    assert f["avg_ndvi"] is None and f["health_category"] == "no_data"

    r = client.put(f"/api/fields/{f['id']}", json={"farmer": "Siti"}, headers=auth)
    assert r.status_code == 200 and r.json()["farmer"] == "Siti"

    r = client.get("/api/fields", headers=auth)
    assert r.status_code == 200 and [x["id"] for x in r.json()] == [f["id"]]

    assert client.delete(f"/api/fields/{f['id']}", headers=auth).status_code == 204
    assert client.get("/api/fields", headers=auth).json() == []


def test_field_owner_only(client, auth, db):
    f = client.post("/api/fields", json={"name": "Petak A", "coords": _square(-7.0, 110.0)},
                    headers=auth).json()
    client.post("/api/auth/register", json={"user_type": "petani", "username": "petani2",
                                            "password": PASSWORD, "full_name": "Petani Dua",
                                            "age_confirmed": True})
    tok = client.post("/api/auth/login", json={"username": "petani2", "password": PASSWORD}).json()
    client.cookies.clear()
    other = {"Authorization": "Bearer " + tok["access_token"]}
    assert client.get(f"/api/fields/{f['id']}", headers=other).status_code == 403
    assert client.get("/api/fields", headers=other).json() == []


@needs_sample
def test_upload_creates_field_and_analysis(client, auth, db):
    r = _upload(client, auth)
    assert r.status_code == 201, r.text
    img = r.json()
    assert img["latitude"] is not None and img["auto_linked"] == "true" and img["field_id"]
    assert img["image_url"].startswith("/api/images/file/")
    assert client.get(img["image_url"]).status_code == 200

    row = db.get(Image, img["id"])
    assert row.mime_type == "image/jpeg" and len(row.sha256) == 64
    assert row.size_bytes == SAMPLE.stat().st_size and row.metadata_status == "complete"

    field = db.get(Field, img["field_id"])
    analysis = db.get(NdviAnalysis, field.latest_analysis_id)
    assert analysis.status == "completed" and analysis.image_id == row.id
    assert analysis.ndvi_source == "real_multispectral"  # MS_NIR/MS_R bands sit in citra_database

    images = client.get("/api/images", headers=auth).json()
    assert [i["id"] for i in images] == [img["id"]]
    fields = client.get("/api/fields", headers=auth).json()
    assert len(fields) == 1 and fields[0]["avg_ndvi"] is not None
    assert set(fields[0]["ndvi_classification"]) == {"non_veg", "sparse", "moderate", "dense"}
    mosaics = client.get("/api/orthomosaic/", headers=auth).json()
    assert [m["mosaic_type"] for m in mosaics] == ["ndvi"] and mosaics[0]["field_id"] == field.id
    assert client.get(mosaics[0]["preview_url"], headers=auth).status_code == 200


@needs_sample
def test_duplicate_upload_returns_existing(client, auth, db):
    first = _upload(client, auth)
    assert first.status_code == 201, first.text
    second = _upload(client, auth)
    assert second.status_code == 200, second.text
    assert second.json()["id"] == first.json()["id"]
    assert db.scalar(select(func.count()).select_from(Image)) == 1


@needs_sample
def test_upload_links_existing_field_by_gps(client, auth):
    from app.api.images import extract_exif

    exif = extract_exif(str(SAMPLE))
    f = client.post("/api/fields", json={"name": "Petak GPS",
                                         "coords": _square(exif["latitude"], exif["longitude"])},
                    headers=auth).json()
    r = _upload(client, auth)
    assert r.status_code == 201, r.text
    assert r.json()["field_id"] == f["id"] and r.json()["field_name"] == "Petak GPS"


@needs_sample
def test_upload_synthetic_path_records_pix2pix_analysis(client, auth, db, monkeypatch):
    from app.api import images

    monkeypatch.setattr(images, "DISABLE_CITRA_DB", True)
    fake = np.full((64, 48), 0.5, dtype=np.float32)  # real inference covered by test_pix2pix_v4_tiled
    monkeypatch.setattr(images, "_ndvi_array_from_synthetic", lambda content: (fake, np.isfinite(fake)))
    r = _upload(client, auth)
    assert r.status_code == 201, r.text
    field = db.get(Field, r.json()["field_id"])
    a = db.get(NdviAnalysis, field.latest_analysis_id)
    assert a.ndvi_source == "synthetic_pix2pix"
    assert a.model_version_id == db.scalar(select(ModelVersion.id).where(ModelVersion.name == "pix2pix_v4"))
    assert float(a.ndvi_mean) == pytest.approx(0.5)
    assert a.class_breakdown["sehat"]["pct"] == pytest.approx(100)


def test_pix2pix_v4_tiled_on_small_crop():
    """Real V4 checkpoint, tiled path, on a 300x300 crop (4 tiles) so it stays fast on CPU."""
    from PIL import Image as PILImage

    from app.api.synthetic_ndvi import _get_model

    if not SAMPLE.is_file():
        pytest.skip(f"sample JPEG missing: {SAMPLE}")
    try:
        model = _get_model()
    except Exception as exc:  # checkpoint is git-ignored
        pytest.skip(f"Pix2Pix V4 checkpoint unavailable: {exc}")
    crop = PILImage.open(SAMPLE).convert("RGB").crop((0, 0, 300, 300))
    ndvi = model.predict_full_res(crop)
    assert ndvi.shape == (300, 300) and np.isfinite(ndvi).all()
    assert -1.0 <= float(ndvi.min()) and float(ndvi.max()) <= 1.0


# ---- Fix round 1: file endpoints and admin writes ----

BAD_NAMES = ["D:foo", "C:%5CWindows%5Cwin.ini", "..%2F..%2Fx", "%2e%2e", "D:download_kaggle_output.sh"]


def test_file_endpoint_rejects_drive_relative_name(client, auth):
    for name in BAD_NAMES:
        assert client.get(f"/api/images/file/{name}").status_code == 404, name
        assert client.get(f"/api/orthomosaic/file/{name}", headers=auth).status_code == 404, name


@needs_sample
def test_file_endpoints_still_serve_stored_files(client, auth):
    img = _upload(client, auth).json()
    assert client.get(img["image_url"]).status_code == 200
    preview = client.get("/api/orthomosaic/", headers=auth).json()[0]["preview_url"]
    r = client.get(preview, headers=auth)
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"


@pytest.fixture
def admin(db):
    from datetime import datetime, timezone

    from app.models import User
    from app.services.sessions import create_session_token

    u = User(username="admin1", full_name="Admin", password_hash="x", role="admin",
             status="active", age_confirmed_at=datetime.now(timezone.utc))
    db.add(u)
    db.flush()
    return {"Authorization": "Bearer " + create_session_token(u)}


class _FakeModel:
    def predict_full_res(self, img, *a, **k):
        return np.full((img.size[1], img.size[0]), 0.5, dtype=np.float32)

    predict = predict_full_res


@pytest.fixture
def farmer_photo(client, auth, monkeypatch):
    """Farmer's photo on an auto-created field, with inference faked everywhere."""
    from app.api import cyclegan_ndvi, images, synthetic_ndvi

    monkeypatch.setattr(synthetic_ndvi, "_get_model", lambda: _FakeModel())
    monkeypatch.setattr(cyclegan_ndvi, "_get_model", lambda: _FakeModel())
    monkeypatch.setattr(images, "DISABLE_CITRA_DB", True)
    fake = np.full((64, 48), 0.5, dtype=np.float32)
    monkeypatch.setattr(images, "_ndvi_array_from_synthetic", lambda content: (fake, np.isfinite(fake)))
    if not SAMPLE.is_file():
        pytest.skip(f"sample JPEG missing: {SAMPLE}")
    return _upload(client, auth).json()


def _count(db):
    return db.scalar(select(func.count()).select_from(NdviAnalysis))


@pytest.mark.parametrize("route", ["synthetic-ndvi", "cyclegan-ndvi"])
def test_admin_cannot_analyze_farmer_field(client, admin, farmer_photo, db, route):
    before = _count(db)
    latest = db.get(Field, farmer_photo["field_id"]).latest_analysis_id
    for data in ({"source_image_id": farmer_photo["id"]},
                 {"source_image_id": farmer_photo["id"], "field_id": farmer_photo["field_id"]}):
        r = client.post(f"/api/{route}/analyze", headers=admin, data=data)
        assert r.status_code in (403, 404), r.text
    assert _count(db) == before
    assert db.get(Field, farmer_photo["field_id"]).latest_analysis_id == latest


def _two_rasters(client, auth, photo):
    for _ in range(2):
        r = client.post("/api/synthetic-ndvi/analyze", headers=auth, data={
            "source_image_id": photo["id"], "field_id": photo["field_id"], "full_res": "true"})
        assert r.status_code == 200, r.text


def test_admin_cannot_delete_farmer_snapshots(client, auth, admin, farmer_photo, db):
    _two_rasters(client, auth, farmer_photo)
    fid = farmer_photo["field_id"]
    assert client.delete(f"/api/synthetic-ndvi/snapshots/{fid}", headers=admin).status_code == 403
    kept = db.scalar(select(func.count()).select_from(NdviAnalysis)
                     .where(NdviAnalysis.field_id == fid, NdviAnalysis.ndvi_raster_path.is_not(None)))
    assert kept == 2


def test_admin_can_read_drift(client, auth, admin, farmer_photo):
    _two_rasters(client, auth, farmer_photo)
    r = client.get(f"/api/synthetic-ndvi/drift/{farmer_photo['field_id']}", headers=admin)
    assert r.status_code == 200, r.text
    assert r.json()["field_id"] == farmer_photo["field_id"]
