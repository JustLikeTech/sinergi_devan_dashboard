"""M4.11: dashboard overview, map, alerts and group summary."""

from datetime import UTC, datetime

from sqlalchemy import select

from app.models import AppSetting, AuditLog, Field, HealthClassScheme, Image, ModelVersion, NdviAnalysis
from tests.test_fields import _mk
from tests.test_images import _square, admin, auth, other  # noqa: F401

SEHAT, RUSAK = "#91cf60", "#d73027"


def _rows(sehat, rusak, ha):
    return [
        {"class": "sehat", "label": "Sehat", "color": SEHAT, "pct": sehat, "ha": round(ha * sehat / 100, 4)},
        {"class": "rusak", "label": "Rusak", "color": RUSAK, "pct": rusak, "ha": round(ha * rusak / 100, 4)},
    ]


def _an(db, field_id, day, damaged, rows=None, source="synthetic_pix2pix", latest=True, overlay=False):
    f = db.get(Field, field_id)
    s = db.scalar(select(HealthClassScheme).where(HealthClassScheme.code == "thesis_4"))
    img = Image(
        uploader_id=f.owner_id,
        field_id=f.id,
        storage_path="u/1.jpg",
        original_filename="1.jpg",
        mime_type="image/jpeg",
        size_bytes=10,
        sha256=f"{f.id:032x}{day:032x}{source[:3]}".ljust(64, "0")[:64],
        metadata_status="complete",
        captured_at=datetime(2026, 1, day, tzinfo=UTC),
    )
    db.add(img)
    db.flush()
    mv = db.scalar(select(ModelVersion).where(ModelVersion.family == source.removeprefix("synthetic_")))
    a = NdviAnalysis(
        model_version_id=mv.id if source.startswith("synth") else None,
        requested_by=f.owner_id,
        field_id=f.id,
        image_id=img.id,
        ndvi_source=source,
        scheme_id=s.id,
        status="completed",
        queued_at=datetime(2026, 2, day, tzinfo=UTC),
        finished_at=datetime.now(UTC),
        ndvi_mean=0.5,
        damaged_pct=damaged,
        damaged_ha=0.1,
        class_breakdown=rows or _rows(100 - damaged, damaged, 1.0),
        overlay_png_path=f"analyses/{day}/overlay-v1.png" if overlay else None,
    )
    db.add(a)
    db.flush()
    if latest and source != "synthetic_cyclegan":
        f.latest_analysis_id = a.id
        db.flush()
    return a


def test_overview_totals(client, auth, db):
    a = _mk(client, auth, "Petak A", manual_area_ha=1.0)["id"]
    b = _mk(client, auth, "Petak B", -8.31, manual_area_ha=0.5)["id"]
    db.get(Field, a).yield_t_per_ha = 6
    db.get(Field, b).yield_t_per_ha = None
    _an(db, a, 1, 0, _rows(100, 0, 1.0))
    _an(db, b, 1, 40, _rows(60, 40, 0.5))
    r = client.get("/api/dashboard/overview", headers=auth)
    assert r.status_code == 200, r.text
    j = r.json()
    assert (j["field_count"], j["lahan_count"], j["total_ha"], j["estimated_harvest_t"]) == (2, 2, 1.5, 6.0)
    cl = {c["class"]: c for c in j["classes"]}
    assert (cl["sehat"]["ha"], cl["sehat"]["pct"], cl["rusak"]["ha"], cl["rusak"]["pct"]) == (1.3, 86.67, 0.2, 13.33)


def test_alert_rules(client, auth, db):
    b, c = _mk(client, auth, "Petak B")["id"], _mk(client, auth, "Petak C", -8.31)["id"]
    _an(db, b, 1, 30)
    _an(db, c, 1, 5)
    _an(db, c, 2, 50, source="synthetic_cyclegan", latest=False)  # ignored as "previous"
    _an(db, c, 3, 18)
    items = client.get("/api/dashboard/alerts", headers=auth).json()["items"]
    assert [(i["kind"], i["field_id"], i["message"]) for i in items] == [
        ("damaged_high", b, "Rusak 30,0% dari luas tanam: periksa petak Petak B"),
        ("damaged_increase", c, "Rusak naik lebih dari 10% sejak foto terakhir: periksa petak Petak C"),
    ]
    assert items[0]["link"] == {"field_id": b, "analysis_id": items[0]["analysis_id"]}
    db.get(AppSetting, "dashboard_alert_rules").value = {"damaged_pct_above": 40, "damaged_pct_increase": 50}
    db.flush()
    assert client.get("/api/dashboard/alerts", headers=auth).json()["items"] == []


def test_overview_attention_matches_alerts(client, auth, db):
    ids = [_mk(client, auth, f"P{i}", -8.3 - i * 0.01)["id"] for i in range(3)]
    _an(db, ids[0], 1, 5)
    _an(db, ids[0], 2, 45)  # high and increase: one field
    _an(db, ids[1], 1, 25)
    _an(db, ids[2], 1, 3)
    items = client.get("/api/dashboard/alerts", headers=auth).json()["items"]
    j = client.get("/api/dashboard/overview", headers=auth).json()
    assert len(items) == 3 and j["fields_needing_attention"] == len({i["field_id"] for i in items}) == 2
    assert j["alerts"] == items


def test_map_geojson(client, auth, db):
    a, b = _mk(client, auth, "A")["id"], _mk(client, auth, "B", -8.31)["id"]
    client.post("/api/fields", json={"name": "NoGeom"}, headers=auth)
    _an(db, a, 1, 10, source="real_multispectral", overlay=True)
    r = client.get("/api/dashboard/map", headers=auth)
    assert r.status_code == 200, r.text
    fc = r.json()
    assert fc["type"] == "FeatureCollection" and [f["properties"]["id"] for f in fc["features"]] == [a, b]
    pa, pb = (f["properties"] for f in fc["features"])
    assert (pa["color"], pa["dominant_class"], pa["label"]) == (SEHAT, "sehat", "Sehat")
    assert pa["overlay"]["url"] and pa["real_overlay"] == pa["overlay"]
    assert (pb["color"], pb["label"], pb["overlay"], pb["real_overlay"]) == (None, "Belum dianalisis", None, None)
    assert fc["features"][0]["geometry"]["type"] == "Polygon"


def test_dashboard_only_own(client, auth, other, admin, db):
    mine = _mk(client, other, "Milik lain")["id"]
    ad = _mk(client, admin, "Milik admin", -8.4)["id"]
    _an(db, mine, 1, 60)
    for h, want in ((auth, []), (admin, [ad])):
        assert [f["properties"]["id"] for f in client.get("/api/dashboard/map", headers=h).json()["features"]] == want
        assert client.get("/api/dashboard/alerts", headers=h).json()["items"] == []
    assert client.get("/api/dashboard/overview", headers=admin).json()["field_count"] == 1


def test_group_summary_members_only(client, auth, other, admin, db):
    g = client.post("/api/groups", json={"name": "Tani"}, headers=auth).json()["id"]
    assert client.post(f"/api/groups/{g}/members", json={"username": "petani2"}, headers=auth).status_code == 201
    shared = _mk(client, auth, "Bersama", farmer_group_id=g)["id"]
    _mk(client, auth, "Pribadi", -8.31)
    _an(db, shared, 1, 10)
    r = client.get(f"/api/dashboard/group/{g}", headers=other)
    assert r.status_code == 200, r.text
    j = r.json()
    assert [f["name"] for f in j["fields"]] == ["Bersama"] and j["fields"][0]["owner_username"] == "petani1"
    assert j["fields"][0]["pct_sehat"] == 90.0 and len(j["members"]) == 2
    text = r.text
    assert not any(k in text for k in ('"coords"', '"geometry"', '"email"', '"phone"'))
    assert client.get(f"/api/dashboard/group/{g}", headers=admin).status_code == 200
    n = db.scalar(select(AuditLog).where(AuditLog.action == "admin_view", AuditLog.entity == "farmer_group"))
    assert n is not None
    from tests.test_images import _login

    stranger = _login(client, "petani3")
    r = client.get(f"/api/dashboard/group/{g}", headers=stranger)
    assert r.status_code == 404 and r.json()["code"] == "not_found"


def _undated(db, field_id, sha, queued_day, finished, damaged, image=None):
    """An analysis whose photo has no capture time: ordered by queued_at (pipeline.recency)."""
    f = db.get(Field, field_id)
    s = db.scalar(select(HealthClassScheme).where(HealthClassScheme.code == "thesis_4"))
    if image is None:
        image = Image(
            uploader_id=f.owner_id,
            field_id=f.id,
            storage_path="u/1.jpg",
            original_filename="1.jpg",
            mime_type="image/jpeg",
            size_bytes=10,
            sha256=sha.ljust(64, "0"),
            metadata_status="complete",
        )
        db.add(image)
        db.flush()
    mv = db.scalar(select(ModelVersion).where(ModelVersion.family == "pix2pix"))
    a = NdviAnalysis(
        model_version_id=mv.id,
        requested_by=f.owner_id,
        field_id=f.id,
        image_id=image.id,
        ndvi_source="synthetic_pix2pix",
        scheme_id=s.id,
        status="completed",
        ndvi_mean=0.5,
        queued_at=datetime(2026, 2, queued_day, tzinfo=UTC),
        finished_at=finished,
        damaged_pct=damaged,
        damaged_ha=0.1,
        class_breakdown=_rows(100 - damaged, damaged, 1.0),
    )
    db.add(a)
    db.flush()
    return a


def test_alert_previous_follows_recency_order(client, auth, db):
    f = _mk(client, auth, "A")["id"]
    _undated(db, f, "a1", 1, datetime(2026, 3, 1, tzinfo=UTC), 5)  # older photo, finished last
    new = _undated(db, f, "a2", 5, datetime(2026, 2, 6, tzinfo=UTC), 18)
    db.get(Field, f).latest_analysis_id = new.id
    db.flush()
    items = client.get("/api/dashboard/alerts", headers=auth).json()["items"]
    assert [i["kind"] for i in items] == ["damaged_increase"]


def test_reanalysis_of_same_photo_is_not_previous(client, auth, db):
    f = _mk(client, auth, "A")["id"]
    first = _undated(db, f, "b1", 1, datetime(2026, 2, 2, tzinfo=UTC), 5)
    again = _undated(db, f, "b1", 2, datetime(2026, 2, 3, tzinfo=UTC), 18, image=db.get(Image, first.image_id))
    db.get(Field, f).latest_analysis_id = again.id
    db.flush()
    assert client.get("/api/dashboard/alerts", headers=auth).json()["items"] == []


def test_real_overlay_follows_recency(client, auth, db):
    f = _mk(client, auth, "A")["id"]
    newer_photo = _an(db, f, 10, 10, source="real_multispectral", overlay=True)
    _an(db, f, 5, 10, source="real_multispectral", overlay=True, latest=False)  # higher id, older photo
    feat = client.get("/api/dashboard/map", headers=auth).json()["features"][0]["properties"]
    assert f"/api/analyses/{newer_photo.id}/overlay" in feat["real_overlay"]["url"]


def test_group_flagged_matches_alerts(client, auth, other, db):
    g = client.post("/api/groups", json={"name": "Tani"}, headers=auth).json()["id"]
    f = _mk(client, auth, "Bersama", farmer_group_id=g)["id"]
    _an(db, f, 1, 5)
    _an(db, f, 2, 18)  # rise only: the view's damaged_high count says 0
    assert client.get(f"/api/dashboard/group/{g}", headers=auth).json()["fields_flagged"] == 1
