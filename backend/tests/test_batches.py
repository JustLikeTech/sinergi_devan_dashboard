"""M3.6: upload batches; files are collected first, analyses start only on POST /start."""

import io
from datetime import UTC, datetime, timedelta

import pytest
from PIL import Image as PILImage
from sqlalchemy import func, select

from app.models import AppSetting, AuditLog, Field, Image, ModelVersion, NdviAnalysis, UploadBatch, User
from tests.test_images import SAMPLE, needs_sample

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


def _jpeg(n=0) -> bytes:
    buf = io.BytesIO()
    PILImage.new("RGB", (8, 8), (n * 5 % 256, 120, n // 50)).save(buf, "JPEG")
    return buf.getvalue()


def _batch(client, headers, **body):
    r = client.post("/api/batches", headers=headers, json=body)
    assert r.status_code == 201, r.text
    return r.json()


def _add(client, headers, batch_id, data=None, name="foto.jpg"):
    return client.post(
        f"/api/batches/{batch_id}/files", headers=headers, files={"file": (name, data or _jpeg(), "image/jpeg")}
    )


def test_settings_defaults_filled(client, auth, db):
    b = _batch(client, auth)
    default = db.scalar(select(ModelVersion).where(ModelVersion.family == "pix2pix", ModelVersion.is_default))
    assert b["status"] == "uploading" and b["settings"] == {
        "model_version_id": default.id,
        "user_thresholds": None,
        "tile_size_px": 256,
        "skip_without_gps": False,
        "save_geotiff": False,
        "mosaic": False,
    }
    assert db.get(UploadBatch, b["id"]).settings == b["settings"]


def test_batch_code_per_day(client, auth, other):
    wib = (datetime.now(UTC) + timedelta(hours=7)).strftime("%Y-%m-%d")
    assert [_batch(client, auth)["code"] for _ in range(2)] == [f"Batch #{wib}-01", f"Batch #{wib}-02"]
    assert _batch(client, other)["code"] == f"Batch #{wib}-01"


@pytest.mark.parametrize(
    "settings,code",
    [
        ({"tile_size_px": 100}, "invalid_tile_size"),
        ({"mosaic": True}, "mosaic_unavailable"),
        ({"model_version_id": 999999}, "invalid_model"),
        ({"bogus": 1}, "invalid_settings"),
        ({"skip_without_gps": "ya"}, "invalid_settings"),
        ({"user_thresholds": {"zzz": 0.5}}, "invalid_thresholds"),
    ],
)
def test_invalid_settings(client, auth, settings, code):
    r = client.post("/api/batches", headers=auth, json={"settings": settings})
    assert r.status_code == 422 and r.json()["code"] == code, r.text


def test_invalid_tile_size(client, auth):
    r = client.post("/api/batches", headers=auth, json={"settings": {"tile_size_px": 512}})
    assert r.status_code == 422 and r.json()["code"] == "invalid_tile_size"


def test_other_field_forbidden(client, auth, other):
    fid = client.post(
        "/api/fields", headers=other, json={"name": "X", "coords": [[0, 0], [0, 1], [1, 1], [1, 0]]}
    ).json()["id"]
    assert client.post("/api/batches", headers=auth, json={"field_id": fid}).status_code in (403, 404)


def test_add_get_and_delete_file(client, auth, db):
    b = _batch(client, auth)
    r = _add(client, auth, b["id"])
    assert r.status_code == 201, r.text
    row = r.json()
    assert row["flags"] == ["no_gps"] and row["analysis_status"] is None and row["metadata_status"] == "stripped"
    got = client.get(f"/api/batches/{b['id']}", headers=auth).json()
    assert got["file_count"] == 1 and got["stage"] == "unggah" and len(got["files"]) == 1
    assert got["summary"]["files"] == 1 and got["summary"]["estimated_seconds"] == 40
    assert got["summary"]["coverage_ha"] == 0
    assert {
        "file",
        "format",
        "size",
        "camera",
        "captured_at",
        "lat",
        "lng",
        "altitude_rel_m",
        "gimbal_pitch_deg",
        "gsd_cm",
        "missing",
        "analysis_id",
    } <= set(got["files"][0])
    d = client.delete(f"/api/batches/{b['id']}/files/{row['id']}", headers=auth)
    assert d.status_code == 204
    again = client.get(f"/api/batches/{b['id']}", headers=auth).json()
    assert again["file_count"] == 0 and again["total_bytes"] == 0 and again["files"] == []
    assert db.get(Image, row["id"]).deleted_at is not None and db.get(Image, row["id"]).batch_id is None


def test_duplicate_file_sets_batch_once(client, auth, db):
    img = client.post("/api/images/upload", headers=auth, files={"file": ("a.jpg", _jpeg(), "image/jpeg")}).json()
    b = _batch(client, auth)
    r = _add(client, auth, b["id"])
    assert r.status_code in (200, 201) and r.json()["id"] == img["id"]
    assert db.get(Image, img["id"]).batch_id == b["id"]
    _add(client, auth, b["id"])
    got = client.get(f"/api/batches/{b['id']}", headers=auth).json()
    assert got["file_count"] == 1 and got["total_bytes"] == len(_jpeg())


def test_batch_full(client, auth, db):
    db.get(AppSetting, "max_batch_files").value = 2
    db.flush()
    b = _batch(client, auth)
    assert _add(client, auth, b["id"], _jpeg(1)).status_code == 201
    assert _add(client, auth, b["id"], _jpeg(2)).status_code == 201
    r = _add(client, auth, b["id"], _jpeg(3))
    assert r.status_code == 422 and r.json()["code"] == "batch_full"


def test_start_empty_is_422(client, auth):
    b = _batch(client, auth)
    r = client.post(f"/api/batches/{b['id']}/start", headers=auth)
    assert r.status_code == 422 and r.json()["code"] == "batch_empty"


def test_start_twice_conflict(client, auth, db):
    b = _batch(client, auth, settings={"tile_size_px": 256})
    for i in range(2):
        assert _add(client, auth, b["id"], _jpeg(i)).status_code == 201
    r = client.post(f"/api/batches/{b['id']}/start", headers=auth)
    assert r.status_code == 202 and r.json() == {"id": b["id"], "status": "queued", "queued": 2}
    rows = db.scalars(select(NdviAnalysis).where(NdviAnalysis.batch_id == b["id"])).all()
    assert len(rows) == 2 and {a.status for a in rows} == {"queued"} and {a.tile_size_px for a in rows} == {256}
    r2 = client.post(f"/api/batches/{b['id']}/start", headers=auth)
    assert r2.status_code == 409 and r2.json()["code"] == "batch_started"
    assert _add(client, auth, b["id"], _jpeg(9)).json()["code"] == "batch_started"
    fid = client.get(f"/api/batches/{b['id']}", headers=auth).json()["files"][0]["id"]
    d = client.delete(f"/api/batches/{b['id']}/files/{fid}", headers=auth)
    assert d.status_code == 409 and d.json()["code"] == "batch_started"
    got = client.get(f"/api/batches/{b['id']}", headers=auth).json()
    assert got["stage"] == "inferensi" and got["files"][0]["analysis_status"] == "queued"


@needs_sample
def test_skip_without_gps(client, auth, db):
    b = _batch(client, auth, settings={"skip_without_gps": True})
    assert _add(client, auth, b["id"], SAMPLE.read_bytes(), SAMPLE.name).json()["flags"] == []
    _add(client, auth, b["id"], _jpeg())
    r = client.post(f"/api/batches/{b['id']}/start", headers=auth)
    assert r.status_code == 202 and r.json()["queued"] == 1


def test_skip_without_gps_all_skipped_is_empty(client, auth):
    b = _batch(client, auth, settings={"skip_without_gps": True})
    _add(client, auth, b["id"])
    r = client.post(f"/api/batches/{b['id']}/start", headers=auth)
    assert r.status_code == 422 and r.json()["code"] == "batch_empty"


def test_other_user_batch_forbidden(client, auth, other, admin, db):
    b = _batch(client, auth)
    fid = _add(client, auth, b["id"]).json()["id"]
    assert client.get(f"/api/batches/{b['id']}", headers=other).status_code == 403
    assert _add(client, other, b["id"], _jpeg(7)).status_code == 403
    assert client.post(f"/api/batches/{b['id']}/start", headers=other).status_code == 403
    assert client.delete(f"/api/batches/{b['id']}/files/{fid}", headers=other).status_code == 403
    assert client.get("/api/batches/999999", headers=auth).status_code == 404
    assert client.get(f"/api/batches/{b['id']}", headers=admin).status_code == 200
    assert (
        db.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.action == "admin_view", AuditLog.entity == "upload_batch")
        )
        == 1
    )
    assert _add(client, admin, b["id"], _jpeg(8)).status_code == 403
    assert client.post(f"/api/batches/{b['id']}/start", headers=admin).status_code == 403


def test_batch_counts_once_for_rate_limit(client, auth, rate_limit_on):
    b = _batch(client, auth)
    for i in range(50):
        assert _add(client, auth, b["id"], _jpeg(i)).status_code == 201
    assert _batch(client, auth)["status"] == "uploading"  # 2 of 30 used


def test_batch_and_single_uploads_share_one_limit(client, auth, rate_limit_on):
    for i in range(15):
        _batch(client, auth)
        assert (
            client.post(
                "/api/images/upload", headers=auth, files={"file": ("a.jpg", _jpeg(i), "image/jpeg")}
            ).status_code
            == 201
        )
    r = client.post("/api/batches", headers=auth, json={})
    assert r.status_code == 429 and r.json()["code"] == "rate_limited"


def test_stage_mapping():
    from app.api.batches import stage_for

    assert stage_for("uploading", []) == "unggah"
    assert stage_for("validating", []) == "validasi"
    assert stage_for("queued", ["queued"]) == "inferensi"
    assert stage_for("processing", ["completed", "running"]) == "inferensi"
    assert stage_for("processing", ["completed", "failed"]) == "klasifikasi"
    for s in ("completed", "partly_failed", "failed"):
        assert stage_for(s, ["completed"]) == "selesai"


def test_cap_rechecked_after_lock(client, auth, db, monkeypatch):
    """Parallel adds pass the unlocked check; the locked re-check must still enforce the cap."""
    from app.api import batches

    db.get(AppSetting, "max_batch_files").value = 2
    b = _batch(client, auth)
    assert _add(client, auth, b["id"], _jpeg(1)).status_code == 201
    real = batches.store_jpeg

    async def racing(db_, user, file):
        out = await real(db_, user, file)
        db_.get(AppSetting, "max_batch_files").value = 1  # another add "filled" the batch meanwhile
        return out

    monkeypatch.setattr(batches, "store_jpeg", racing)
    r = _add(client, auth, b["id"], _jpeg(2))
    assert r.status_code == 422 and r.json()["code"] == "batch_full"
    got = client.get(f"/api/batches/{b['id']}", headers=auth).json()
    assert got["file_count"] == 1 and len(got["files"]) == 1
    assert db.scalar(select(func.count()).select_from(Image).where(Image.sha256 == _sha(_jpeg(2)))) == 0


def _sha(data):
    import hashlib

    return hashlib.sha256(data).hexdigest()


def test_duplicate_in_other_batch_conflicts(client, auth, db):
    b1, b2 = _batch(client, auth), _batch(client, auth)
    iid = _add(client, auth, b1["id"]).json()["id"]
    r = _add(client, auth, b2["id"])
    assert r.status_code == 409 and r.json()["code"] == "file_in_other_batch"
    assert db.get(Image, iid).batch_id == b1["id"]
    # a soft-deleted photo is restored into the new batch instead
    assert client.delete(f"/api/images/{iid}", headers=auth).status_code == 204
    r = _add(client, auth, b2["id"])
    assert r.status_code == 200 and db.get(Image, iid).batch_id == b2["id"]
    assert client.get(f"/api/batches/{b1['id']}", headers=auth).json()["file_count"] == 0
    assert client.get(f"/api/batches/{b2['id']}", headers=auth).json()["file_count"] == 1


def test_reupload_in_full_batch_is_ok(client, auth, db):
    db.get(AppSetting, "max_batch_files").value = 1
    b = _batch(client, auth)
    assert _add(client, auth, b["id"]).status_code == 201
    assert _add(client, auth, b["id"]).status_code == 200
    assert _add(client, auth, b["id"], _jpeg(4)).json()["code"] == "batch_full"


def test_delete_image_updates_uploading_batch(client, auth, db):
    b = _batch(client, auth)
    iid = _add(client, auth, b["id"]).json()["id"]
    assert client.delete(f"/api/images/{iid}", headers=auth).status_code == 204
    assert db.get(Image, iid).batch_id is None
    assert client.get(f"/api/batches/{b['id']}", headers=auth).json()["file_count"] == 0
    # started batch keeps its record
    b2 = _batch(client, auth)
    jid = _add(client, auth, b2["id"], _jpeg(3)).json()["id"]
    client.post(f"/api/batches/{b2['id']}/start", headers=auth)
    assert client.delete(f"/api/images/{jid}", headers=auth).status_code == 204
    assert db.get(Image, jid).batch_id == b2["id"]


def test_remove_preexisting_photo_only_detaches(client, auth, db):
    iid = client.post("/api/images/upload", headers=auth, files={"file": ("a.jpg", _jpeg(), "image/jpeg")}).json()["id"]
    db.get(Image, iid).created_at = datetime.now(UTC) - timedelta(days=1)  # test clock is frozen per transaction
    db.flush()
    b = _batch(client, auth)
    assert _add(client, auth, b["id"]).status_code == 200
    assert client.delete(f"/api/batches/{b['id']}/files/{iid}", headers=auth).status_code == 204
    row = db.get(Image, iid)
    assert row.batch_id is None and row.deleted_at is None


def test_start_falls_back_when_image_field_deleted(client, auth, db):
    sq = [[0, 0], [0, 0.001], [0.001, 0.001], [0.001, 0]]
    f_img = client.post("/api/fields", headers=auth, json={"name": "A", "coords": sq}).json()["id"]
    f_batch = client.post("/api/fields", headers=auth, json={"name": "B", "coords": sq}).json()["id"]
    b = _batch(client, auth, field_id=f_batch)
    iid = _add(client, auth, b["id"]).json()["id"]
    assert client.patch(f"/api/images/{iid}", headers=auth, json={"field_id": f_img}).status_code == 200
    db.get(Field, f_img).deleted_at = datetime.now(UTC)  # the API cascade would also delete the photo
    db.flush()
    r = client.post(f"/api/batches/{b['id']}/start", headers=auth)
    assert r.status_code == 202, r.text
    assert db.scalar(select(NdviAnalysis.field_id).where(NdviAnalysis.batch_id == b["id"])) == f_batch


def test_patch_batch_settings(client, auth, other, db):
    b = _batch(client, auth)
    url = f"/api/batches/{b['id']}"
    r = client.patch(url, headers=auth, json={"settings": {"tile_size_px": 256, "skip_without_gps": True}})
    assert r.status_code == 200, r.text
    default = db.scalar(select(ModelVersion).where(ModelVersion.family == "pix2pix", ModelVersion.is_default))
    assert r.json()["settings"]["skip_without_gps"] is True
    assert r.json()["settings"]["model_version_id"] == default.id
    assert db.get(UploadBatch, b["id"]).settings["skip_without_gps"] is True
    r = client.patch(url, headers=auth, json={"settings": {"bogus": 1}})
    assert r.status_code == 422 and r.json()["code"] == "invalid_settings"
    r = client.patch(url, headers=auth, json={"settings": {"mosaic": True}})
    assert r.status_code == 422 and r.json()["code"] == "mosaic_unavailable"
    assert client.patch(url, headers=other, json={"settings": {}}).status_code == 403
    assert client.patch(url, headers=auth, json={"settings": {}}).json()["settings"]["skip_without_gps"] is False
    assert _add(client, auth, b["id"]).status_code == 201
    assert client.post(f"{url}/start", headers=auth).status_code == 202
    r = client.patch(url, headers=auth, json={"settings": {}})
    assert r.status_code == 409 and r.json()["code"] == "batch_started"
