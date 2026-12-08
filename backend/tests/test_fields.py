"""M4.2: Lahan/Petak CRUD, hierarchy, filters and plot-table columns."""
from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.models import AuditLog, Image, Field, FarmerGroup, FarmerGroupMember, HealthClassScheme, NdviAnalysis, User
from tests.test_images import _login, _square, admin, auth, other  # noqa: F401

WIB = timezone(timedelta(hours=7))


def _mk(client, h, name, lat=-8.3, **kw):
    r = client.post("/api/fields", json={"name": name, "coords": _square(lat, 113.6), **kw}, headers=h)
    assert r.status_code == 201, r.text
    return r.json()


def _analyse(db, field_id, rows, std=0.1):
    f = db.get(Field, field_id)
    scheme = db.scalar(select(HealthClassScheme).where(HealthClassScheme.code == "thesis_4"))
    img = Image(uploader_id=f.owner_id, field_id=f.id, storage_path="u/1.jpg", original_filename="1.jpg",
                mime_type="image/jpeg", size_bytes=10, sha256=f"{f.id:064x}", metadata_status="complete")
    db.add(img)
    db.flush()
    a = NdviAnalysis(requested_by=f.owner_id, field_id=f.id, image_id=img.id, ndvi_source="real_multispectral",
                     scheme_id=scheme.id, status="completed", finished_at=datetime.now(timezone.utc),
                     ndvi_mean=0.5, ndvi_std=std, class_breakdown=rows, damaged_pct=30, damaged_ha=0.1)
    db.add(a)
    db.flush()
    f.latest_analysis_id = a.id
    db.flush()


def _rows(sehat, rusak):
    return [{"class": "sehat", "label": "Sehat", "color": "#0a0", "pct": sehat, "ha": 1.0},
            {"class": "rusak", "label": "Rusak", "color": "#c00", "pct": rusak, "ha": 0.5}]


def _ids(r):
    assert r.status_code == 200, r.text
    return sorted(x["id"] for x in r.json())


def test_list_paginated_with_total_header(client, auth):
    for i in range(3):
        _mk(client, auth, f"P{i}", -8.3 - i * 0.01)
    r = client.get("/api/fields?page=2&limit=2", headers=auth)
    assert r.status_code == 200 and isinstance(r.json(), list) and len(r.json()) == 1
    assert r.headers["X-Total-Count"] == "3"
    assert client.get("/api/fields?limit=101", headers=auth).status_code == 422


def test_list_filters(client, auth, db):
    lahan = _mk(client, auth, "Lahan Utara", crop_type="rice")
    petak = _mk(client, auth, "Petak 1", -8.31, parent_field_id=lahan["id"], crop_type="edamame",
                growth_phase="ripening", variety="Sabrang")
    solo = _mk(client, auth, "Solo", -8.32, location="Desa X")
    _analyse(db, petak["id"], _rows(30, 70))
    _analyse(db, solo["id"], _rows(70, 30))
    get = lambda q: _ids(client.get("/api/fields?" + q, headers=auth))  # noqa: E731
    assert get("crop_type=edamame") == [petak["id"]]
    assert get("growth_phase=ripening") == [petak["id"]]
    assert get(f"parent_field_id={lahan['id']}") == [petak["id"]]
    assert get("parent_field_id=0") == sorted([lahan["id"], solo["id"]])
    assert get("q=sabrang") == [petak["id"]]
    assert get("q=desa%20x") == [solo["id"]]
    assert get("health_class=rusak") == [petak["id"]]
    assert get("health_class=sehat") == [solo["id"]]


def test_plot_table_columns(client, auth, db):
    planted = (datetime.now(WIB).date() - timedelta(days=10)).strftime("%d %b %Y").lstrip("0")
    f = _mk(client, auth, "Petak", planted=planted)
    empty = _mk(client, auth, "Kosong", -8.4)
    _analyse(db, f["id"], _rows(70, 30), std=0.1)
    out = client.get(f"/api/fields/{f['id']}", headers=auth).json()
    assert out["latest"]["ndvi_std"] == 0.1 and out["latest"]["pct_sehat"] == 70.0
    assert out["latest"]["dominant_class"] == "sehat" and out["latest"]["dominant_label"] == "Sehat"
    assert out["days_after_planting"] == 10 and out["is_lahan"] is True and out["summary"] is None
    e = client.get(f"/api/fields/{empty['id']}", headers=auth).json()
    assert e["latest"] is None and e["health_category"] == "no_data" and e["days_after_planting"] is None


def test_lahan_summary_from_petak(client, auth, db):
    lahan = _mk(client, auth, "Lahan")
    p1 = _mk(client, auth, "P1", -8.31, parent_field_id=lahan["id"])
    p2 = _mk(client, auth, "P2", -8.32, parent_field_id=lahan["id"])
    out = client.get(f"/api/fields/{lahan['id']}", headers=auth).json()
    assert out["summary"]["field_count"] == 2
    assert abs(out["summary"]["total_ha"] - (p1["area_ha"] + p2["area_ha"])) < 0.0001
    p = client.get(f"/api/fields/{p1['id']}", headers=auth).json()
    assert p["summary"] is None and p["is_lahan"] is False and p["parent_field_id"] == lahan["id"]


def test_parent_must_be_own_live_field(client, auth, other):
    theirs = _mk(client, other, "Milik B")
    r = client.post("/api/fields", json={"name": "X", "coords": _square(-8.5, 113.6),
                                         "parent_field_id": theirs["id"]}, headers=auth)
    assert r.status_code == 403 and r.json()["code"] == "forbidden"
    gone = _mk(client, auth, "Gone", -8.6)
    client.delete(f"/api/fields/{gone['id']}", headers=auth)
    r = client.post("/api/fields", json={"name": "X", "coords": _square(-8.5, 113.6),
                                         "parent_field_id": gone["id"]}, headers=auth)
    assert r.status_code == 404
    a = _mk(client, auth, "A", -8.7)
    b = _mk(client, auth, "B", -8.8, parent_field_id=a["id"])
    r = client.put(f"/api/fields/{a['id']}", json={"parent_field_id": b["id"]}, headers=auth)
    assert r.status_code == 422 and r.json()["code"] == "parent_cycle"
    r = client.put(f"/api/fields/{a['id']}", json={"parent_field_id": a["id"]}, headers=auth)
    assert r.status_code == 422 and r.json()["code"] == "parent_cycle"


def test_group_requires_membership(client, auth, db):
    u = db.scalar(select(User).where(User.username == "petani1"))
    g = FarmerGroup(name="Poktan", created_by=u.id)
    db.add(g)
    db.flush()
    r = client.post("/api/fields", json={"name": "X", "coords": _square(-8.5, 113.6),
                                         "farmer_group_id": g.id}, headers=auth)
    assert r.status_code == 403 and r.json()["code"] == "not_group_member"
    db.add(FarmerGroupMember(group_id=g.id, user_id=u.id))
    db.flush()
    r = client.post("/api/fields", json={"name": "X", "coords": _square(-8.5, 113.6),
                                         "farmer_group_id": g.id}, headers=auth)
    assert r.status_code == 201 and r.json()["farmer_group_id"] == g.id


def test_admin_reads_audited_cannot_write(client, auth, admin, db):
    f = _mk(client, auth, "Petani")
    assert client.get(f"/api/fields/{f['id']}", headers=admin).status_code == 200
    rows = list(db.scalars(select(AuditLog).where(AuditLog.action == "admin_view")))
    assert len(rows) == 1 and rows[0].entity == "field" and rows[0].entity_id == f["id"]
    assert client.put(f"/api/fields/{f['id']}", json={"name": "Z"}, headers=admin).status_code == 403
    assert client.delete(f"/api/fields/{f['id']}", headers=admin).status_code == 403
    assert client.get("/api/fields", headers=admin).json() == []


def test_delete_audited_and_cascades(client, auth, db):
    lahan = _mk(client, auth, "Lahan")
    petak = _mk(client, auth, "P", -8.31, parent_field_id=lahan["id"])
    assert client.delete(f"/api/fields/{lahan['id']}", headers=auth).status_code == 204
    db.expire_all()
    assert db.get(Field, lahan["id"]).deleted_at and db.get(Field, petak["id"]).deleted_at
    rows = list(db.scalars(select(AuditLog).where(AuditLog.action == "field_delete")))
    assert len(rows) == 1 and rows[0].details == {"children": 1}


def test_errors_are_api_errors(client, auth):
    r = client.get("/api/fields/999999", headers=auth)
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    r = client.post("/api/fields", json={"name": "X", "coords": _square(-8.5, 113.6), "planted": "kemarin"},
                    headers=auth)
    assert r.status_code == 422 and r.json()["code"] == "invalid_date"


def test_list_default_limit_100(client, auth, db):
    u = db.scalar(select(User).where(User.username == "petani1"))
    db.add_all([Field(owner_id=u.id, name=f"F{i}") for i in range(101)])
    db.flush()
    r = client.get("/api/fields", headers=auth)
    assert len(r.json()) == 100 and r.headers["X-Total-Count"] == "101"


def test_legacy_breakdown_gets_label_and_color(client, auth, db):
    f = _mk(client, auth, "Lama")
    _analyse(db, f["id"], {"sehat": {"pct": 80, "ha": 1.0}, "rusak": {"pct": 20, "ha": 0.2}})
    latest = client.get(f"/api/fields/{f['id']}", headers=auth).json()["latest"]
    assert latest["dominant_class"] == "sehat" and latest["dominant_label"] and latest["dominant_color"]


def test_admin_own_list_not_audited(client, admin, db):
    assert client.get("/api/fields", headers=admin).status_code == 200
    assert not list(db.scalars(select(AuditLog).where(AuditLog.action == "admin_view")))
