"""M4.7: per-field analyses list, timeseries and compare."""

from datetime import UTC, datetime

from sqlalchemy import select

from app.models import AuditLog, Field, HealthClassScheme, Image, ModelVersion, NdviAnalysis
from tests.test_fields import _mk
from tests.test_images import _square, admin, auth, other  # noqa: F401


def _an(db, field_id, day, source="synthetic_pix2pix", status="completed", scheme="thesis_4", rows=None):
    f = db.get(Field, field_id)
    s = db.scalar(select(HealthClassScheme).where(HealthClassScheme.code == scheme))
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
        model_version_id=mv.id if mv else None,
        requested_by=f.owner_id,
        field_id=f.id,
        image_id=img.id,
        ndvi_source=source,
        scheme_id=s.id,
        status=status,
        queued_at=datetime(2026, 2, day, tzinfo=UTC),
        finished_at=datetime.now(UTC) if status == "completed" else None,
        ndvi_mean=0.5,
        damaged_pct=10,
        damaged_ha=0.1,
        class_breakdown=rows,
    )
    db.add(a)
    db.flush()
    return a


def _rows(**pcts):
    return [{"class": c, "label": c.title(), "color": "#000000", "pct": p, "ha": 1.0} for c, p in pcts.items()]


def test_timeseries_ordered_and_tagged(client, auth, db):
    f = _mk(client, auth, "A")["id"]
    _an(db, f, 20)
    _an(db, f, 5, source="synthetic_cyclegan")
    _an(db, f, 10)
    _an(db, f, 1, status="failed")
    r = client.get(f"/api/fields/{f}/timeseries", headers=auth)
    assert r.status_code == 200 and r.json()["field_id"] == f
    pts = r.json()["points"]
    assert [p["photo_date"][:10] for p in pts] == ["2026-01-05", "2026-01-10", "2026-01-20"]
    assert pts[0]["ndvi_source"] == "synthetic_cyclegan"
    r = client.get(f"/api/fields/{f}/timeseries?ndvi_source=synthetic_pix2pix", headers=auth)
    assert len(r.json()["points"]) == 2


def test_compare_same_field_only(client, auth, db):
    f, g = _mk(client, auth, "A")["id"], _mk(client, auth, "B", -8.4)["id"]
    a, b, other_f, q = _an(db, f, 1), _an(db, f, 2), _an(db, g, 3), _an(db, f, 4, status="queued")
    assert (
        client.get(f"/api/fields/{f}/compare?a={a.id}&b={other_f.id}", headers=auth).json()["code"] == "not_same_field"
    )
    assert client.get(f"/api/fields/{f}/compare?a={a.id}&b={other_f.id}", headers=auth).status_code == 422
    r = client.get(f"/api/fields/{f}/compare?a={a.id}&b={q.id}", headers=auth)
    assert (r.status_code, r.json()["code"]) == (409, "not_ready")
    assert client.get(f"/api/fields/{f}/compare?a={a.id}&b={b.id}", headers=auth).status_code == 200


def test_compare_v3_vs_v4(client, auth, db):
    f = _mk(client, auth, "A")["id"]
    a = _an(db, f, 1, scheme="thesis_4", rows=_rows(sehat=40.5, non_vegetasi=10, rusak=49.5))
    b = _an(db, f, 2, scheme="model_v4_5", rows=_rows(sehat=55.25, rusak=44.75))
    r = client.get(f"/api/fields/{f}/compare?a={a.id}&b={b.id}", headers=auth)
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["schemes_differ"] is True and j["a"]["id"] == a.id and j["b"]["id"] == b.id
    rows = {c["class"]: c for c in j["diff"]["classes"]}
    assert rows["non_vegetasi"]["pct_b"] is None and rows["non_vegetasi"]["delta"] is None
    assert rows["sehat"]["delta"] == 14.75
    assert [c["class"] for c in j["diff"]["classes"]] == ["sehat", "rusak", "non_vegetasi"]


def test_field_analyses_paginated(client, auth, other, db):
    f = _mk(client, auth, "A")["id"]
    for d in (1, 2, 3):
        _an(db, f, d)
    r = client.get(f"/api/fields/{f}/analyses?limit=1", headers=auth)
    assert r.status_code == 200 and len(r.json()["items"]) == 1 and r.json()["total"] == 3
    assert r.json()["items"][0]["queued_at"].startswith("2026-02-03")
    assert client.get(f"/api/fields/{f}/analyses?status=failed", headers=auth).json()["total"] == 0
    assert client.get(f"/api/fields/{f}/analyses", headers=other).status_code == 404


def test_admin_insight_audited(client, auth, admin, db):
    f = _mk(client, auth, "A")["id"]
    a, b = _an(db, f, 1), _an(db, f, 2)
    for path in ("analyses", "timeseries", f"compare?a={a.id}&b={b.id}"):
        assert client.get(f"/api/fields/{f}/{path}", headers=admin).status_code == 200
    rows = list(db.scalars(select(AuditLog).where(AuditLog.action == "admin_view")))
    assert len(rows) == 3 and {r.entity for r in rows} == {"field"}


def test_compare_no_cross_user_oracle(client, auth, other, db):
    f = _mk(client, auth, "A")["id"]
    g = _mk(client, other, "Z", -8.5)["id"]
    a, theirs = _an(db, f, 1), _an(db, g, 2)
    r1 = client.get(f"/api/fields/{f}/compare?a={a.id}&b={theirs.id}", headers=auth)
    r2 = client.get(f"/api/fields/{f}/compare?a={a.id}&b=999999", headers=auth)
    assert (r1.status_code, r1.json()) == (404, r2.json()) and r2.status_code == 404
    assert r1.json()["code"] == "not_found"


def test_insight_non_owner_not_found(client, auth, other, db):
    f = _mk(client, auth, "A")["id"]
    a, b = _an(db, f, 1), _an(db, f, 2)
    assert client.get(f"/api/fields/{f}/timeseries", headers=other).status_code == 404
    assert client.get(f"/api/fields/{f}/compare?a={a.id}&b={b.id}", headers=other).status_code == 404


def test_compare_cyclegan_allowed(client, auth, db):
    f = _mk(client, auth, "A")["id"]
    a, b = _an(db, f, 1), _an(db, f, 2, source="synthetic_cyclegan")
    r = client.get(f"/api/fields/{f}/compare?a={a.id}&b={b.id}", headers=auth)
    assert r.status_code == 200 and r.json()["b"]["ndvi_source"] == "synthetic_cyclegan"


# ---- M4.9 bulk re-analyse -------------------------------------------------------------------------------


def _bulk(client, h, ids):
    return client.post("/api/fields/bulk/reanalyze", json={"field_ids": ids}, headers=h)


def _ortho(db, f, kind="rgb", day=1):
    from app.models import OrthoMosaic

    o = OrthoMosaic(
        owner_id=f.owner_id,
        field_id=f.id,
        kind=kind,
        storage_path="u/o.tif",
        original_filename="o.tif",
        size_bytes=10,
        sha256=f"{f.id:030x}{day:034x}",
        captured_at=datetime(2026, 1, day, tzinfo=UTC),
    )
    db.add(o)
    db.flush()
    return o


def test_bulk_requeues_latest_source(client, auth, db):
    f = _mk(client, auth, "A")["id"]
    old = _an(db, f, 1)
    db.get(Field, f).latest_analysis_id = old.id
    db.flush()
    r = _bulk(client, auth, [f])
    assert r.status_code == 202, r.text
    assert r.json()["skipped"] == [] and r.json()["queued"][0]["field_id"] == f
    new = db.get(NdviAnalysis, r.json()["queued"][0]["analysis_id"])
    default = db.scalar(select(ModelVersion).where(ModelVersion.family == "pix2pix", ModelVersion.is_default))
    assert (new.status, new.image_id, new.ndvi_source, new.model_version_id, new.field_id) == (
        "queued",
        old.image_id,
        "synthetic_pix2pix",
        default.id,
        f,
    )


def test_bulk_falls_back_to_newest_source(client, auth, db):
    a, b = _mk(client, auth, "A")["id"], _mk(client, auth, "B", lat=-8.4)["id"]
    img = _an(db, a, 1)
    db.delete(img)  # keep only the photo: drop the analysis row
    db.flush()
    r = _bulk(client, auth, [a, b]).json()
    assert [q["field_id"] for q in r["queued"]] == [a]
    assert r["skipped"] == [{"field_id": b, "code": "no_source", "detail": "Belum ada foto untuk lahan ini."}]


def test_bulk_skips_real_ndvi_ortho(client, auth, db):
    f = _mk(client, auth, "A")["id"]
    _ortho(db, db.get(Field, f), kind="ndvi_real")
    r = _bulk(client, auth, [f]).json()
    assert r["queued"] == [] and r["skipped"][0]["code"] == "no_source"


def test_bulk_skips_already_queued(client, auth, db):
    f = _mk(client, auth, "A")["id"]
    _an(db, f, 1, status="queued")
    r = _bulk(client, auth, [f]).json()
    assert r["queued"] == []
    assert r["skipped"] == [{"field_id": f, "code": "already_queued", "detail": "Analisis lahan ini sedang diproses."}]


def test_bulk_ownership(client, auth, other, admin, db):
    f = _mk(client, auth, "A")["id"]
    _an(db, f, 1)
    for h in (other, admin):
        r = _bulk(client, h, [f, 999999])
        assert r.status_code == 202
        assert r.json()["queued"] == [] and [s["code"] for s in r.json()["skipped"]] == ["forbidden"] * 2
    assert db.scalar(select(NdviAnalysis).where(NdviAnalysis.status == "queued")) is None


def test_bulk_limits(client, auth, rate_limit_on):
    f = _mk(client, auth, "A")["id"]
    assert _bulk(client, auth, list(range(1, 102))).status_code == 422
    assert _bulk(client, auth, [f, f]).status_code == 422
    codes = [_bulk(client, auth, [f]).status_code for _ in range(11)]
    assert codes[10] == 429 and 429 not in codes[:10]


def test_bulk_skips_real_multispectral_latest(client, auth, db):
    f = _mk(client, auth, "A")["id"]
    real = _an(db, f, 1, source="real_multispectral")
    db.get(Field, f).latest_analysis_id = real.id
    db.flush()
    r = _bulk(client, auth, [f]).json()
    assert r["queued"] == [] and [s["code"] for s in r["skipped"]] == ["real_ndvi"]


def test_legacy_dict_breakdown_in_timeseries_and_compare(client, auth, db):
    f = _mk(client, auth, "A")["id"]
    legacy = {"sehat": {"pct": 60.0, "ha": 0.6}, "rusak": {"pct": 40.0, "ha": 0.4}}
    a, b = _an(db, f, 1, rows=legacy), _an(db, f, 2, rows=_rows(sehat=50, rusak=50))
    pts = client.get(f"/api/fields/{f}/timeseries", headers=auth)
    assert pts.status_code == 200
    got = sorted(pts.json()["points"][0]["classes"], key=lambda c: c["class"])  # jsonb reorders dict keys
    assert got == [{"class": "rusak", "pct": 40.0, "ha": 0.4}, {"class": "sehat", "pct": 60.0, "ha": 0.6}]
    r = client.get(f"/api/fields/{f}/compare?a={a.id}&b={b.id}", headers=auth)
    assert r.status_code == 200
    assert {c["class"]: c["delta"] for c in r.json()["diff"]["classes"]} == {"sehat": -10.0, "rusak": 10.0}
