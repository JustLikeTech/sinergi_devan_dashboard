import pytest
from geoalchemy2.shape import from_shape
from shapely.geometry import box
from sqlalchemy import func, select

from app.models import AuditLog, Field, NdviAnalysis, OrthoMosaic, SubPlot, User
from app.services.analyses import queue_analysis
from tests.test_images import admin, auth, other  # noqa: F401  (fixtures)
from tests.test_orthomosaic import UTM, WGS, make_tif, run, upload
from tests.test_pipeline import make_image


def _owner(db):
    return db.scalar(select(User).where(User.username == "petani1"))


def _ndvi_field(client, db, auth, tmp_path):
    """Field = 80x80 px (of 200x200) around the raster centre; its latest analysis is the clipped NDVI ortho."""
    mosaic = upload(client, auth, make_tif(tmp_path, kind="ndvi"), kind="ndvi_real").json()
    x, y = UTM.transform(110.40, -7.25)
    (w, s), (e, n) = WGS.transform(x - 400, y - 400), WGS.transform(x + 400, y + 400)
    f = Field(owner_id=_owner(db).id, name="Petak", boundary=from_shape(box(w, s, e, n), srid=4326))
    db.add(f)
    db.flush()
    f._box = (w, s, e, n)
    return f, mosaic["id"]


def _clip(client, db, auth, mosaic_id, field):
    r = client.post(f"/api/orthomosaic/{mosaic_id}/clip/{field.id}", headers=auth)
    assert r.status_code == 202, r.text
    run(db, r.json()["id"])
    db.refresh(field)
    return field.latest_analysis_id


def _coords(w, s, e, n):  # [lat, lng] ring
    return [[s, w], [s, e], [n, e], [n, w]]


def _west_half(f):
    w, s, e, n = f._box
    return _coords(w, s, (w + e) / 2, n)


def post(client, auth, field, coords, **body):
    return client.post(f"/api/fields/{field.id}/subplots", headers=auth, json={"coords": coords, **body})


def test_placed_ndvi_ortho_and_plain(client, auth, db, tmp_path, fake_generator):
    from app.processing.pipeline import placed_ndvi

    f, mid = _ndvi_field(client, db, auth, tmp_path)
    a = db.get(NdviAnalysis, _clip(client, db, auth, mid, f))
    arr, transform, crs = placed_ndvi(db, a)
    assert transform is not None and crs.to_epsg() == 32749 and arr.shape == (200, 200)

    img = make_image(db, _owner(db), tmp_path)
    plain = queue_analysis(db, _owner(db), image=img)
    db.commit()
    from app.processing.pipeline import run_analysis

    run_analysis(db, plain.id, heartbeat=lambda: None)
    db.expire_all()
    plain = db.get(NdviAnalysis, plain.id)
    arr, transform, crs = placed_ndvi(db, plain)
    assert arr.ndim == 2 and transform is None and crs is None

    (tmp_path / a.ndvi_raster_path).unlink()
    with pytest.raises(Exception) as err:
        placed_ndvi(db, a)
    assert err.value.code == "raster_missing" and err.value.status_code == 409


def test_zone_stats_from_latest(client, auth, db, tmp_path):
    f, mid = _ndvi_field(client, db, auth, tmp_path)
    latest = _clip(client, db, auth, mid, f)
    r = post(client, auth, f, _west_half(f))
    assert r.status_code == 201, r.text
    z = r.json()
    assert z["stats_analysis_id"] == latest == f.latest_analysis_id
    rows = z["class_breakdown"]
    assert sum(c["pct"] for c in rows) == pytest.approx(100, abs=0.01)
    assert sum(c["ha"] for c in rows) == pytest.approx(z["area_ha"], abs=0.0001)
    assert z["avg_ndvi"] is not None and z["damage_percent"] is not None
    assert set(z["ndvi_classification"]) <= {"non_veg", "sparse", "moderate", "dense"} and z["ndvi_classification"]
    assert 0.1 < z["avg_ndvi"] < 0.3  # field spans ramp 0.36 .. -0.36; west half averages 0.18


def test_zone_without_georef_is_geometry_only(client, auth, db, tmp_path, fake_generator):
    from app.processing.pipeline import run_analysis

    f, _ = _ndvi_field(client, db, auth, tmp_path)
    a = queue_analysis(db, _owner(db), image=make_image(db, _owner(db), tmp_path, field_id=f.id))
    db.commit()
    run_analysis(db, a.id, heartbeat=lambda: None)
    db.refresh(f)
    assert f.latest_analysis_id == a.id
    r = post(client, auth, f, _west_half(f))
    assert r.status_code == 201, r.text
    assert r.json()["class_breakdown"] is None and r.json()["area_ha"] > 0
    assert r.json()["stats_analysis_id"] == a.id


def test_zone_outside_field(client, auth, db, tmp_path):
    f, mid = _ndvi_field(client, db, auth, tmp_path)
    _clip(client, db, auth, mid, f)
    w, s, e, n = f._box
    r = post(client, auth, f, _coords(w + 1, s + 1, e + 1, n + 1))
    assert r.status_code == 422 and r.json()["code"] == "outside_field"


def test_zone_stats_refresh_on_new_latest(client, auth, admin, db, tmp_path):
    f, mid = _ndvi_field(client, db, auth, tmp_path)
    first = _clip(client, db, auth, mid, f)
    assert post(client, auth, f, _west_half(f)).json()["stats_analysis_id"] == first
    second = _clip(client, db, auth, mid, f)
    assert second != first
    rows = client.get(f"/api/fields/{f.id}/subplots", headers=auth).json()
    assert [r["stats_analysis_id"] for r in rows] == [second] and rows[0]["class_breakdown"]

    third = _clip(client, db, auth, mid, f)
    views = lambda: db.scalar(select(func.count()).select_from(AuditLog).where(AuditLog.action == "admin_view"))  # noqa: E731
    before = views()
    rows = client.get(f"/api/fields/{f.id}/subplots", headers=admin).json()
    assert rows[0]["stats_analysis_id"] == second != third and views() == before + 1
    db.expire_all()
    assert db.scalar(select(SubPlot.stats_analysis_id)) == second


def test_create_petak_from_zone(client, auth, db, tmp_path):
    f, mid = _ndvi_field(client, db, auth, tmp_path)
    _clip(client, db, auth, mid, f)

    def counts():
        return (
            db.scalar(select(func.count()).select_from(OrthoMosaic)),
            db.scalar(select(func.count()).select_from(NdviAnalysis)),
        )

    before = counts()
    z = post(client, auth, f, _west_half(f), create_petak=True, plot_id="Barat").json()
    child = db.get(Field, z["derived_field_id"])
    assert child.parent_field_id == f.id and child.name == "Barat"
    assert to_wkt(child.boundary) == to_wkt(db.get(SubPlot, z["id"]).geom)
    assert counts() == before and child.latest_analysis_id is None


def to_wkt(g):
    from geoalchemy2.shape import to_shape

    return to_shape(g).wkt


def test_delete_subplot_owner_only(client, auth, other, db, tmp_path):
    f, mid = _ndvi_field(client, db, auth, tmp_path)
    _clip(client, db, auth, mid, f)
    z = post(client, auth, f, _west_half(f), create_petak=True).json()
    assert client.delete(f"/api/subplots/{z['id']}", headers=other).status_code == 404
    assert client.delete(f"/api/subplots/{z['id']}", headers=auth).status_code == 204
    assert db.get(Field, z["derived_field_id"]).deleted_at is None


def test_no_legacy_crop_code():
    import app.api.orthomosaic as o

    assert not hasattr(o, "crop_tif_to_polygon") and not hasattr(o, "_new_mosaic")


def test_zone_rejects_bad_points(client, auth):
    from tests.test_fields import _mk

    f = _mk(client, auth, "A")["id"]
    r = client.post(f"/api/fields/{f}/subplots", headers=auth, json={"coords": [[1], [2], [3]]})
    assert r.status_code == 422
