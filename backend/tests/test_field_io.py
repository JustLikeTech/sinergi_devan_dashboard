"""M4.4: POST /api/fields/import."""
import json
import logging

from sqlalchemy import select

from app.models import Field
from tests.test_images import _login, _square, admin, auth, other  # noqa: F401
from tests.test_vector_io import _gj, _poly, SQ


def _post(client, h, data, name="a.geojson", **form):
    return client.post("/api/fields/import", headers=h, data=form, files={"file": (name, data)})


def _sq(i):
    return _poly([(x + i * 0.01, y) for x, y in SQ])


def test_import_partial_success(client, auth, db):
    bad = _poly([(y, x) for x, y in SQ])
    r = _post(client, auth, _gj(_sq(0), bad, _sq(2), names=["A", None, "C"]))
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["import_source"] == "geojson"
    assert [(c["index"], c["name"]) for c in body["created"]] == [(0, "A"), (2, "C")]
    assert all(c["area_ha"] > 0 for c in body["created"])
    [e] = body["errors"]
    assert e["index"] == 1 and e["code"] == "out_of_range" and e["name"] == "Petak 2"
    assert e["detail"].startswith("Koordinat di luar wilayah Indonesia")
    uid = client.get("/api/me", headers=auth).json()["id"]
    rows = db.scalars(select(Field).where(Field.id.in_([c["id"] for c in body["created"]]))).all()
    assert len(rows) == 2 and all(f.import_source == "geojson" and f.owner_id == uid for f in rows)


def test_import_under_parent(client, auth, other):
    mine = client.post("/api/fields", json={"name": "Lahan", "coords": _square(-8.3, 113.6)}, headers=auth).json()
    theirs = client.post("/api/fields", json={"name": "L2", "coords": _square(-8.3, 113.6)}, headers=other).json()
    r = _post(client, auth, _gj(_sq(0)), parent_field_id=str(mine["id"]))
    assert r.status_code == 201
    got = client.get(f"/api/fields/{r.json()['created'][0]['id']}", headers=auth).json()
    assert got["parent_field_id"] == mine["id"]
    assert _post(client, auth, _gj(_sq(0)), parent_field_id=str(theirs["id"])).status_code == 403


def test_import_limits(client, auth, monkeypatch):
    import app.api.field_io as fio
    monkeypatch.setattr(fio, "MAX_FILE", 1000)
    r = _post(client, auth, b" " * 1001)
    assert r.status_code == 413 and r.json()["code"] == "file_too_large"
    monkeypatch.setattr(fio, "MAX_FILE", 10 * 1024 * 1024)
    r = _post(client, auth, _gj(*[_sq(0)] * 501))
    assert r.status_code == 422 and r.json()["code"] == "import_invalid"
    assert r.json()["detail"].startswith("File tidak dapat dibaca")


def test_import_requires_login_and_valid_file(client, auth):
    assert client.post("/api/fields/import", files={"file": ("a.geojson", b"{}")}).status_code == 401
    assert _post(client, auth, b"nope").status_code == 422


def test_import_rate_limited(client, auth, rate_limit_on):
    codes = [_post(client, auth, _gj(_sq(0))).status_code for _ in range(11)]
    assert codes[:10] == [201] * 10 and codes[10] == 429


def test_import_logs_no_coordinates(client, auth, caplog):
    caplog.set_level(logging.INFO)
    assert _post(client, auth, _gj(_poly([(y, x) for x, y in SQ]))).status_code == 201
    assert "113.6" not in caplog.text


def test_import_nul_in_name_reaches_db(client, auth):
    r = _post(client, auth, _gj(_sq(0), names=["a\u0000b"]))
    assert r.status_code == 201 and r.json()["created"][0]["name"] == "ab"
