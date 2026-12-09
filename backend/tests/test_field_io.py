"""M4.4: POST /api/fields/import."""

import logging

from sqlalchemy import select

from app.models import Field
from tests.test_images import _login, _square, admin, auth, other  # noqa: F401
from tests.test_vector_io import SQ, _gj, _poly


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
    assert _post(client, auth, _gj(_sq(0)), parent_field_id=str(theirs["id"])).status_code == 404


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


# ---- M4.5: GET /api/fields/export ----
import csv  # noqa: E402
import io  # noqa: E402
from datetime import datetime, timedelta, timezone  # noqa: E402

from tests.test_fields import _analyse, _mk, _rows  # noqa: E402

HEADER = (
    "ID;Petak;Lahan induk;Luas (ha);Varietas;Tanam;Fase;HST;NDVI rata-rata;Simpangan baku;"
    "% Sehat;Kelas dominan;Analisis terakhir"
)


def _csv(client, h, qs=""):
    r = client.get("/api/fields/export?format=csv" + qs, headers=h)
    assert r.status_code == 200, r.text
    return r, list(csv.reader(io.StringIO(r.content.decode("utf-8-sig")), delimiter=";"))


def test_export_csv_columns(client, auth, db):
    f = _mk(client, auth, "Petak A", variety="Inpari", manual_area_ha=1.25, growth_phase="vegetative")
    _analyse(db, f["id"], _rows(80, 20))
    r, rows = _csv(client, auth)
    assert r.headers["content-type"] == "text/csv; charset=utf-8"
    today = datetime.now(timezone(timedelta(hours=7))).strftime("%Y%m%d")
    assert r.headers["content-disposition"] == f'attachment; filename="sawahku-petak-{today}.csv"'
    assert r.content.startswith("\ufeff".encode())
    assert r.content.decode("utf-8-sig").split("\r\n")[0] == HEADER
    row = dict(zip(rows[0], rows[1]))
    assert row["Luas (ha)"] == "1,2500" and row["Petak"] == "Petak A" and row["Varietas"] == "Inpari"
    assert row["NDVI rata-rata"] == "0,5000" and row["% Sehat"] == "80,00" and row["Kelas dominan"] == "Sehat"
    assert row["Analisis terakhir"].endswith(" WIB")


def test_csv_escapes_formula(client, auth):
    names = ['=HYPERLINK("http://x")', "+1", "-1", "@SUM(A1)"]
    for n in names:
        _mk(client, auth, n)
    _, rows = _csv(client, auth)
    assert [r[1] for r in rows[1:]] == ["'" + n for n in names]


def test_export_geojson(client, auth, db):
    f = _mk(client, auth, "Petak A")
    db.add(Field(owner_id=db.get(Field, f["id"]).owner_id, name="Tanpa batas"))
    db.flush()
    _analyse(db, f["id"], _rows(80, 20))
    r = client.get("/api/fields/export?format=geojson", headers=auth)
    assert r.status_code == 200 and r.headers["content-type"].startswith("application/geo+json")
    body = r.json()
    assert body["type"] == "FeatureCollection" and len(body["features"]) == 2
    a, b = body["features"]
    assert a["type"] == "Feature" and set(a["properties"]) == {
        "id",
        "name",
        "parent_field_id",
        "area_ha",
        "variety",
        "planting_date",
        "growth_phase",
        "ndvi_mean",
        "dominant_class",
        "photo_date",
    }
    ring = a["geometry"]["coordinates"][0]
    assert ring[0] == ring[-1] and ring[0][0] > 100 and ring[0][1] < 0  # [lng, lat]
    assert a["properties"]["dominant_class"] == "sehat" and b["geometry"] is None


def test_export_only_own(client, auth, other, admin):
    _mk(client, auth, "Milik A")
    _mk(client, other, "Milik B")
    _mk(client, admin, "Milik Admin")
    for h, mine in ((auth, "Milik A"), (admin, "Milik Admin")):
        _, rows = _csv(client, h)
        assert [r[1] for r in rows[1:]] == [mine]
        feats = client.get("/api/fields/export?format=geojson", headers=h).json()["features"]
        assert [x["properties"]["name"] for x in feats] == [mine]


def test_export_filters_and_bad_format(client, auth):
    _mk(client, auth, "Padi", crop_type="rice")
    _mk(client, auth, "Edamame", crop_type="edamame")
    _, rows = _csv(client, auth, "&crop_type=rice")
    assert [r[1] for r in rows[1:]] == ["Padi"]
    assert client.get("/api/fields/export?format=xml", headers=auth).status_code == 422
    assert client.get("/api/fields/export", headers=auth).status_code == 422
    assert client.get("/api/fields/export?format=csv").status_code == 401


def test_export_csv_escapes_padded_formula(client, auth, db):
    a = _mk(client, auth, "x")
    b = _mk(client, auth, "y")
    for f, name in ((a, " =1+1"), (b, "\n=HYPERLINK(1)")):
        db.get(Field, f["id"]).name = name
    db.flush()
    _, rows = _csv(client, auth)
    assert sorted(r[1] for r in rows[1:]) == sorted(["' =1+1", "'\n=HYPERLINK(1)"])


def test_cell_escapes_leading_tab_and_cr():
    from app.api.field_io import _cell

    assert _cell("\tfoo") == "'\tfoo" and _cell("\rfoo") == "'\rfoo"
    assert _cell(" =1") == "' =1" and _cell("plain") == "plain" and _cell(None) == ""
