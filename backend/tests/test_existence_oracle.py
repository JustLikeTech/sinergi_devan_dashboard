"""M6.3: a non-owner gets the same 404 as a missing row; admins read (audited) but never write; batch file_count."""

import io
from datetime import UTC, datetime

import pytest
from PIL import Image as PILImage
from sqlalchemy import select

from app.models import AuditLog, User
from app.services.sessions import create_session_token
from tests.test_orthomosaic import make_tif, upload
from tests.test_pipeline import georef_cols, make_image

MISSING = 999999


def _headers(u):
    return {"Authorization": "Bearer " + create_session_token(u)}


def _user(db, name, **kw):
    u = User(
        username=name, full_name=name, password_hash="x", status="active", age_confirmed_at=datetime.now(UTC), **kw
    )
    db.add(u)
    db.flush()
    return u


def _jpeg() -> bytes:
    buf = io.BytesIO()
    PILImage.new("RGB", (8, 8), (10, 120, 0)).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture
def world(client, db, user, tmp_path):
    """Rows owned by budi (the `user` fixture), plus sari and an admin."""
    budi = _headers(user)
    sari = _headers(_user(db, "sari", user_type="petani"))
    admin = _headers(_user(db, "admin1", role="admin"))
    img = make_image(db, user, tmp_path, **georef_cols(db))
    analysis = client.post("/api/analyses", headers=budi, json={"image_id": img.id})
    assert analysis.status_code == 202, analysis.text
    batch = client.post("/api/batches", headers=budi, json={})
    assert batch.status_code == 201, batch.text
    mosaic = upload(client, budi, make_tif(tmp_path))
    assert mosaic.status_code == 201, mosaic.text
    return dict(
        budi=budi,
        sari=sari,
        admin=admin,
        image=img.id,
        analysis=analysis.json()["id"],
        batch=batch.json()["id"],
        mosaic=mosaic.json()["id"],
    )


def _file():
    return {"files": {"file": ("foto.jpg", _jpeg(), "image/jpeg")}}


# (method, url template with {id}, id key in `world`, request kwargs factory)
CASES = {
    "analysis": ("GET", "/api/analyses/{id}", "analysis", dict),
    "analysis_thresholds": (
        "PATCH",
        "/api/analyses/{id}/thresholds",
        "analysis",
        lambda: {"json": {"lower_bounds": None}},
    ),
    "batch": ("GET", "/api/batches/{id}", "batch", dict),
    "batch_patch": ("PATCH", "/api/batches/{id}", "batch", lambda: {"json": {"settings": {}}}),
    "batch_files": ("POST", "/api/batches/{id}/files", "batch", _file),
    "batch_start": ("POST", "/api/batches/{id}/start", "batch", dict),
    "image": ("GET", "/api/images/{id}", "image", dict),
    "image_file": ("GET", "/api/images/{id}/file", "image", dict),
    "mosaic_file": ("GET", "/api/orthomosaic/{id}/file", "mosaic", dict),
    "mosaic_preview": ("GET", "/api/orthomosaic/{id}/preview", "mosaic", dict),
    "mosaic_delete": ("DELETE", "/api/orthomosaic/{id}", "mosaic", dict),
    "queue_image": ("POST", "/api/analyses", None, lambda: {"json": {"image_id": MISSING}}),
}


def _call(client, name, headers, ident, world):
    method, url, key, kw = CASES[name]
    kwargs = kw()
    if key is None:  # queue route: the id travels in the body
        kwargs = {"json": {"image_id": ident if ident is not None else MISSING}}
    return client.request(method, url.format(id=ident), headers=headers, **kwargs)


@pytest.mark.parametrize("name", CASES)
def test_non_owner_gets_same_404_as_missing(client, world, name):
    key = CASES[name][2]
    owned = world[key] if key else world["image"]
    other = _call(client, name, world["sari"], owned, world)
    missing = _call(client, name, world["sari"], MISSING, world)
    assert other.status_code == missing.status_code == 404, other.text
    assert other.json() == missing.json() and other.json()["code"] == "not_found"


@pytest.mark.parametrize("name", ["analysis_thresholds", "batch_patch", "batch_files", "mosaic_delete", "queue_image"])
def test_admin_write_still_403(client, world, name):
    key = CASES[name][2]
    r = _call(client, name, world["admin"], world[key] if key else world["image"], world)
    assert r.status_code == 403 and r.json()["code"] == "forbidden", r.text


def test_admin_read_audited(client, db, world):
    r = client.get(f"/api/analyses/{world['analysis']}", headers=world["admin"])
    assert r.status_code == 200
    rows = db.scalars(
        select(AuditLog).where(
            AuditLog.action == "admin_view", AuditLog.entity == "ndvi_analysis", AuditLog.entity_id == world["analysis"]
        )
    ).all()
    assert len(rows) == 1


def test_file_count_without_autoflush(client, db, world):
    db.autoflush = False  # app.db.SessionLocal uses autoflush=False
    url = f"/api/batches/{world['batch']}"
    r = client.post(url + "/files", headers=world["budi"], **_file())
    assert r.status_code == 201, r.text
    body = client.get(url, headers=world["budi"]).json()
    assert body["file_count"] == 1 and len(body["files"]) == 1
