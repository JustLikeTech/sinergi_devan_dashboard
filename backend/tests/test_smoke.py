"""M1.5 smoke tests: the old API, now on PostgreSQL/PostGIS, through app.main."""

import numpy as np
import pytest
from sqlalchemy import func, select

from app.config import BACKEND_DIR
from app.models import Field, NdviAnalysis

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
    with PILImage.open(SAMPLE) as im:
        crop = im.convert("RGB").crop((0, 0, 300, 300))
    ndvi = model.predict_full_res(crop)
    assert ndvi.shape == (300, 300) and np.isfinite(ndvi).all()
    assert -1.0 <= float(ndvi.min()) and float(ndvi.max()) <= 1.0


# ---- Fix round 1: file endpoints and admin writes ----

BAD_NAMES = ["D:foo", "C:%5CWindows%5Cwin.ini", "..%2F..%2Fx", "%2e%2e", "D:download_kaggle_output.sh"]


def test_file_endpoint_rejects_drive_relative_name(client, auth):
    for name in BAD_NAMES:
        assert client.get(f"/api/images/file/{name}").status_code == 404, name
        assert client.get(f"/api/orthomosaic/file/{name}", headers=auth).status_code == 404, name


def test_legacy_image_file_endpoint_serves_stored_files(client, tmp_path):
    name = "0123456789abcdef0123456789abcdef.jpg"  # pre-M3 rows keep bare filenames at the upload root
    (tmp_path / name).write_bytes(b"\xff\xd8\xff")
    assert client.get(f"/api/images/file/{name}").status_code == 200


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
    """Farmer's photo linked to a field they drew (upload no longer creates one), inference faked."""
    from app.api import cyclegan_ndvi, synthetic_ndvi

    monkeypatch.setattr(synthetic_ndvi, "_get_model", lambda: _FakeModel())
    monkeypatch.setattr(cyclegan_ndvi, "_get_model", lambda: _FakeModel())
    if not SAMPLE.is_file():
        pytest.skip(f"sample JPEG missing: {SAMPLE}")
    field = client.post("/api/fields", json={"name": "Petak", "coords": _square(-7.0, 110.0)}, headers=auth).json()
    img = _upload(client, auth).json()
    return client.patch(f"/api/images/{img['id']}", json={"field_id": field["id"]}, headers=auth).json()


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
