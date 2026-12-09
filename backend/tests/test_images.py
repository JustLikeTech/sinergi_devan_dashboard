"""M3.5: images API; upload stores bytes and metadata, never runs inference or creates fields."""

import hashlib
import io
from datetime import UTC, datetime

import pytest
from PIL import Image as PILImage
from sqlalchemy import func, select, update

from app.config import BACKEND_DIR, upload_dir
from app.models import AppSetting, AuditLog, Field, Image, NdviAnalysis, User

SAMPLE = BACKEND_DIR.parent / "citra_database" / "D" / "DJI_20260530085954_0001_D.JPG"
needs_sample = pytest.mark.skipif(not SAMPLE.is_file(), reason=f"sample JPEG missing: {SAMPLE}")
PASSWORD = "Rahasia#123"


def _login(client, username):
    r = client.post(
        "/api/auth/register",
        json={
            "user_type": "petani",
            "username": username,
            "password": PASSWORD,
            "full_name": username,
            "age_confirmed": True,
        },
    )
    assert r.status_code == 201, r.text
    r = client.post("/api/auth/login", json={"username": username, "password": PASSWORD})
    client.cookies.clear()
    return {"Authorization": "Bearer " + r.json()["access_token"]}


@pytest.fixture
def auth(client):
    return _login(client, "petani1")


@pytest.fixture
def other(client):
    return _login(client, "petani2")


@pytest.fixture
def admin(db):
    from app.services.sessions import create_session_token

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
    return {"Authorization": "Bearer " + create_session_token(u)}


def _jpeg(color=(10, 120, 30), size=(8, 8)) -> bytes:
    buf = io.BytesIO()
    PILImage.new("RGB", size, color).save(buf, "JPEG")
    return buf.getvalue()


def _post(client, headers, data: bytes, name="foto.jpg", **form):
    return client.post("/api/images/upload", headers=headers, data=form, files={"file": (name, data, "image/jpeg")})


def _sample_gps():
    from app.processing.metadata import read_photo_meta

    m = read_photo_meta(SAMPLE)
    return m.lat, m.lng


def _square(lat, lng, d=0.001):
    return [[lat - d, lng - d], [lat - d, lng + d], [lat + d, lng + d], [lat + d, lng - d]]


@needs_sample
def test_upload_stores_original_bytes(client, auth, db):
    raw = SAMPLE.read_bytes()
    r = _post(client, auth, raw, SAMPLE.name)
    assert r.status_code == 201, r.text
    body = r.json()
    row = db.get(Image, body["id"])
    stored = (upload_dir() / row.storage_path).read_bytes()
    assert stored == raw and row.sha256 == hashlib.sha256(raw).hexdigest()
    assert row.storage_path.startswith("images/")
    assert body["metadata_status"] == "complete" and body["missing"] == []
    assert body["auto_linked"] in (False, "false") and body["field_id"] is None
    assert row.footprint is not None and row.camera_profile_id is not None
    assert client.get(f"/api/images/{row.id}/file", headers=auth).content == raw


def test_duplicate_upload_returns_existing(client, auth, other, db):
    data = _jpeg()
    first = _post(client, auth, data)
    assert first.status_code == 201, first.text
    second = _post(client, auth, data)
    assert second.status_code == 200 and second.json()["id"] == first.json()["id"]
    assert len(list((upload_dir() / "images").iterdir())) == 1  # the second copy was removed
    assert client.delete(f"/api/images/{first.json()['id']}", headers=auth).status_code == 204
    third = _post(client, auth, data)  # soft-deleted: restored
    assert third.status_code == 200 and third.json()["id"] == first.json()["id"]
    theirs = _post(client, other, data)
    assert theirs.status_code == 201 and theirs.json()["id"] != first.json()["id"]


@needs_sample
def test_upload_auto_links_by_gps(client, auth, db):
    lat, lng = _sample_gps()
    near = client.post("/api/fields", json={"name": "Petak GPS", "coords": _square(lat, lng)}, headers=auth).json()
    r = _post(client, auth, SAMPLE.read_bytes(), SAMPLE.name)
    assert r.status_code == 201, r.text
    assert r.json()["field_id"] == near["id"] and r.json()["auto_linked"] in (True, "true")

    client.delete(f"/api/fields/{near['id']}", headers=auth)
    client.post("/api/fields", json={"name": "Jauh", "coords": _square(lat + 1, lng)}, headers=auth)
    fields_before = db.scalar(select(func.count()).select_from(Field))
    other_photo = SAMPLE.read_bytes() + b"\x00"  # new sha256, same EXIF
    r = _post(client, auth, other_photo, SAMPLE.name)
    assert r.status_code == 201 and r.json()["field_id"] is None
    assert db.scalar(select(func.count()).select_from(Field)) == fields_before


def test_upload_stripped_reports_missing(client, auth):
    r = _post(client, auth, _jpeg())
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["metadata_status"] == "stripped"
    assert "Lokasi GPS" in body["missing"] and "Ketinggian terbang" in body["missing"]
    assert client.get(f"/api/images/{body['id']}", headers=auth).json()["missing"] == body["missing"]


def test_upload_rejects_png(client, auth):
    buf = io.BytesIO()
    PILImage.new("RGB", (4, 4)).save(buf, "PNG")
    r = _post(client, auth, buf.getvalue(), "x.jpg")
    assert r.status_code == 415 and r.json()["code"] == "unsupported_file"


def test_upload_too_large(client, auth, db):
    db.execute(update(AppSetting).where(AppSetting.key == "max_upload_mb").values(value=1))
    r = _post(client, auth, b"\xff\xd8\xff" + b"\0" * (2 * 1024 * 1024))
    assert r.status_code == 413 and r.json()["code"] == "file_too_large"
    assert not list((upload_dir() / "images").iterdir())


def test_patch_field_other_user_forbidden(client, auth, other):
    img = _post(client, auth, _jpeg()).json()
    theirs = client.post("/api/fields", json={"name": "Milik B", "coords": _square(-7.0, 110.0)}, headers=other).json()
    mine = client.post("/api/fields", json={"name": "Milik A", "coords": _square(-7.5, 110.0)}, headers=auth).json()
    r = client.patch(f"/api/images/{img['id']}", json={"field_id": theirs["id"]}, headers=auth)
    assert r.status_code in (403, 404)
    r = client.patch(f"/api/images/{img['id']}", json={"field_id": mine["id"]}, headers=auth)
    assert r.status_code == 200 and r.json()["field_id"] == mine["id"] and r.json()["auto_linked"] in (False, "false")
    assert client.patch(f"/api/images/{img['id']}", json={"field_id": None}, headers=auth).json()["field_id"] is None
    assert client.patch(f"/api/images/{img['id']}", json={"field_id": mine["id"]}, headers=other).status_code == 403


def test_image_file_owner_only(client, auth, other, admin, db):
    img = _post(client, auth, _jpeg()).json()
    url = f"/api/images/{img['id']}/file"
    assert client.get(url, headers=other).status_code == 403
    assert client.get(url, headers=auth).status_code == 200
    r = client.get(url, headers=admin)
    assert r.status_code == 200
    assert (
        db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.action == "admin_view", AuditLog.entity == "image", AuditLog.entity_id == img["id"])
        )
        == 1
    )
    assert client.patch(f"/api/images/{img['id']}", json={"field_id": None}, headers=admin).status_code == 403
    assert client.get("/api/images/999999/file", headers=auth).status_code == 404


def test_list_paginates_newest_first_own_only(client, auth, other):
    ids = [_post(client, auth, _jpeg((i * 80, 0, 0))).json()["id"] for i in range(3)]
    _post(client, other, _jpeg((0, 0, 9)))
    r = client.get("/api/images?page=1&limit=2", headers=auth)
    assert [i["id"] for i in r.json()] == ids[::-1][:2]
    assert [i["id"] for i in client.get("/api/images?page=2&limit=2", headers=auth).json()] == [ids[0]]
    assert client.get("/api/images?limit=101", headers=auth).status_code == 422
    assert client.get("/api/images?page=0", headers=auth).status_code == 422


def test_upload_rate_limit(client, auth, other, rate_limit_on):
    for i in range(30):
        assert _post(client, auth, _jpeg((i * 8, i * 5 % 256, 1))).status_code == 201
    r = _post(client, auth, _jpeg((200, 1, 1)))
    assert r.status_code == 429 and r.json()["code"] == "rate_limited"
    assert _post(client, other, _jpeg((1, 2, 3))).status_code == 201  # key is the user, not the shared test IP


def test_upload_never_queues_analysis(client, auth, db):
    assert _post(client, auth, _jpeg()).status_code == 201
    assert db.scalar(select(func.count()).select_from(NdviAnalysis)) == 0
