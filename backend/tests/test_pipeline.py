import hashlib
import os
from datetime import UTC, datetime
from types import SimpleNamespace

import numpy as np
import pytest
import rasterio
from geoalchemy2.shape import from_shape
from PIL import Image as PILImage
from shapely.geometry import Point, box
from sqlalchemy import select

from app.config import get_settings
from app.errors import ApiError
from app.models import CameraProfile, Field, HealthClassScheme, Image, ModelVersion, NdviAnalysis, UploadBatch, User
from app.processing import inference, raster
from app.processing.classify import scheme_classes, validate_lower_bounds
from app.processing.metadata import footprint_polygon
from app.processing.pipeline import run_analysis
from app.services.analyses import queue_analysis

LAT, LNG = -7.25, 110.40


@pytest.fixture
def env(db, tmp_path, monkeypatch):
    from app import cli

    monkeypatch.setattr(cli, "_sha256", lambda path: None)
    cli.seed(db)
    monkeypatch.setattr(get_settings(), "upload_dir", tmp_path)
    return tmp_path


def make_image(db, user, tmp_path, *, size=(300, 200), **cols):
    rgb = np.random.default_rng().integers(60, 200, (size[1], size[0], 3), dtype=np.uint8)
    (tmp_path / "images").mkdir(exist_ok=True)
    name = f"images/{os.urandom(8).hex()}.jpg"
    PILImage.fromarray(rgb).save(tmp_path / name, "JPEG")
    data = (tmp_path / name).read_bytes()
    values = dict(
        uploader_id=user.id,
        storage_path=name,
        original_filename="foto.jpg",
        mime_type="image/jpeg",
        size_bytes=len(data),
        sha256=hashlib.sha256(data).hexdigest(),
        width_px=size[0],
        height_px=size[1],
        metadata_status="stripped",
    )
    values.update(cols)
    img = Image(**values)
    db.add(img)
    db.flush()
    return img


def georef_cols(db, size=(300, 200)):
    profile = db.scalar(select(CameraProfile).where(CameraProfile.model == "DJI Phantom 3 Standard"))
    meta = SimpleNamespace(lat=LAT, lng=LNG, altitude_rel_m=50.0, focal_length_mm=3.61, gimbal_yaw_deg=30.0)
    return dict(
        gps_point=from_shape(Point(LNG, LAT), srid=4326),
        altitude_rel_m=50,
        gimbal_pitch_deg=-90,
        gimbal_yaw_deg=30,
        focal_length_mm=3.61,
        camera_model="FC300S",
        camera_profile_id=profile.id,
        metadata_status="complete",
        footprint=from_shape(footprint_polygon(meta, profile), srid=4326),
    )


def run(db, analysis):
    db.commit()  # the pipeline rolls back on failure: setup must survive it
    run_analysis(db, analysis.id, heartbeat=lambda: None)
    db.expire_all()
    return db.get(NdviAnalysis, analysis.id)


def test_stripped_jpeg_gives_pct_only(db, user, env, fake_generator):
    a = run(db, queue_analysis(db, user, image=make_image(db, user, env)))
    assert a.status == "completed_pct_only" and a.area_source == "none" and a.total_area_ha is None
    assert all(r["ha"] is None for r in a.class_breakdown)
    assert abs(sum(r["pct"] for r in a.class_breakdown) - 100) < 0.05
    assert len(a.class_breakdown) == 5 and all(r["pct"] > 0 for r in a.class_breakdown)
    assert (env / a.overlay_png_path).is_file() and a.overlay_bounds is None
    ndvi = np.load(env / a.ndvi_raster_path)
    assert ndvi.shape == (200, 300) and ndvi.dtype == np.float32
    assert a.valid_pixels == 60000 and a.error_message is None and a.duration_ms is not None
    assert fake_generator.calls > 0


def test_exif_area_used(db, user, env, fake_generator):
    a = run(db, queue_analysis(db, user, image=make_image(db, user, env, **georef_cols(db))))
    assert a.status == "completed" and a.area_source == "exif_estimated"
    gsd = 6.17 * 50 / (3.61 * 300)  # full-resolution width, never downscaled
    assert float(a.total_area_ha) == pytest.approx(60000 * gsd**2 / 10000, abs=1e-4)
    assert a.overlay_bounds is not None and all(r["ha"] is not None for r in a.class_breakdown)
    assert a.ndvi_geotiff_path is None  # no batch: GeoTIFF only when batch settings ask for it


def test_field_polygon_area(db, user, env, fake_generator):
    f = Field(owner_id=user.id, name="Petak A", boundary=from_shape(box(LNG, LAT, LNG + 0.001, LAT + 0.001), srid=4326))
    db.add(f)
    db.flush()
    db.refresh(f)
    a = run(db, queue_analysis(db, user, image=make_image(db, user, env), field_id=f.id))
    assert a.area_source == "field_polygon" and a.status == "completed"
    assert a.total_area_ha == f.area_ha_polygon


def test_manual_area_wins(db, user, env, fake_generator):
    a = run(db, queue_analysis(db, user, image=make_image(db, user, env, **georef_cols(db)), manual_area_ha=1.5))
    assert a.area_source == "manual" and str(a.total_area_ha) == "1.5000"
    assert sum(r["ha"] for r in a.class_breakdown) == pytest.approx(1.5, abs=1e-3)


def test_real_multispectral_from_bands(db, user, env, fake_generator):
    name = "DJI_20260530085954_0001_D.JPG"
    if raster.find_band_files(name) is None:
        pytest.skip("sampel band multispektral tidak ada")
    img = make_image(db, user, env, original_filename=name)
    a = run(db, queue_analysis(db, user, image=img, ndvi_source="real_multispectral"))
    assert a.status == "completed_pct_only" and a.model_version_id is None
    assert fake_generator.calls == 0 and a.valid_pixels > 0


def test_latest_analysis_set(db, user, env, fake_generator):
    f = Field(owner_id=user.id, name="Petak B")
    db.add(f)
    db.flush()
    shot = lambda month: make_image(
        db,
        user,
        env,
        field_id=f.id,  # noqa: E731
        captured_at=datetime(2026, month, 1, tzinfo=UTC),
    )
    newer = run(db, queue_analysis(db, user, image=shot(2)))  # field defaults to the image's field
    assert newer.field_id == f.id and db.get(Field, f.id).latest_analysis_id == newer.id
    older = run(db, queue_analysis(db, user, image=shot(1)))  # finishes later, photo is older
    assert older.status == "completed_pct_only"
    assert db.get(Field, f.id).latest_analysis_id == newer.id
    newest = run(db, queue_analysis(db, user, image=shot(3)))
    assert db.get(Field, f.id).latest_analysis_id == newest.id
    undated = run(db, queue_analysis(db, user, image=make_image(db, user, env, field_id=f.id)))
    assert db.get(Field, f.id).latest_analysis_id == undated.id  # no capture time: queued_at (now) is newest


def test_cyclegan_never_latest(db, user, env, fake_generator):
    f = Field(owner_id=user.id, name="Petak C")
    db.add(f)
    db.flush()
    first = run(db, queue_analysis(db, user, image=make_image(db, user, env, field_id=f.id)))
    assert db.get(Field, f.id).latest_analysis_id == first.id
    img = make_image(db, user, env, field_id=f.id, captured_at=datetime(2099, 1, 1, tzinfo=UTC))  # newest photo
    cg = run(db, queue_analysis(db, user, image=img, ndvi_source="synthetic_cyclegan"))
    assert cg.status == "completed_pct_only"
    assert db.get(Field, f.id).latest_analysis_id == first.id


def test_save_geotiff_only_with_georef(db, user, env, fake_generator):
    batch = UploadBatch(owner_id=user.id, code="Batch #2026-12-08-01", settings={"save_geotiff": True})
    db.add(batch)
    db.flush()
    plain = run(db, queue_analysis(db, user, image=make_image(db, user, env), batch_id=batch.id))
    assert plain.status == "completed_pct_only" and plain.ndvi_geotiff_path is None
    geo = run(db, queue_analysis(db, user, image=make_image(db, user, env, **georef_cols(db)), batch_id=batch.id))
    with rasterio.open(env / geo.ndvi_geotiff_path) as ds:
        assert ds.crs.to_epsg() == 4326 and ds.dtypes[0] == "float32"
    batch.settings = {"save_geotiff": False}
    off = run(db, queue_analysis(db, user, image=make_image(db, user, env, **georef_cols(db)), batch_id=batch.id))
    assert off.ndvi_geotiff_path is None


def test_pipeline_error_is_failed_with_message(db, user, env):
    mv = db.scalar(select(ModelVersion).where(ModelVersion.name == "pix2pix_v4"))
    mv.checkpoint_path = "checkpoints/tidak_ada.pth"
    a = run(db, queue_analysis(db, user, image=make_image(db, user, env)))
    assert a.status == "failed" and a.error_message == "Model belum tersedia di server."
    assert "Traceback" not in a.error_message and a.finished_at is not None


def test_unexpected_error_is_generic_failure(db, user, env, monkeypatch, fake_generator):
    def boom(*args, **kwargs):
        raise RuntimeError("kaboom")

    monkeypatch.setattr("app.processing.pipeline.breakdown", boom)
    a = run(db, queue_analysis(db, user, image=make_image(db, user, env)))
    assert a.status == "failed"
    assert a.error_message == "Analisis gagal karena kesalahan sistem. Silakan coba lagi."


def test_flush_error_is_failed_and_cleaned(db, user, env, monkeypatch, fake_generator):
    from app.processing import pipeline

    real = pipeline.breakdown

    def unadaptable(*args, **kwargs):
        bd = real(*args, **kwargs)
        bd.rows = [{"class": object()}]  # not JSON-serialisable: fails at flush, not in Python
        return bd

    monkeypatch.setattr(pipeline, "breakdown", unadaptable)
    a = run(db, queue_analysis(db, user, image=make_image(db, user, env)))
    assert a.status == "failed" and a.error_message == pipeline.SYSTEM_ERROR
    assert not (env / "analyses" / str(a.id)).exists()


def test_missing_source_file(db, user, env, fake_generator):
    img = make_image(db, user, env)
    (env / img.storage_path).unlink()
    a = run(db, queue_analysis(db, user, image=img))
    assert a.status == "failed" and a.error_message == "File foto tidak ditemukan."


# --- queue_analysis validation -------------------------------------------------------------


def other_user(db):
    u = User(
        username="siti",
        full_name="Siti",
        password_hash="x",
        user_type="petani",
        status="active",
        age_confirmed_at=datetime.now(UTC),
    )
    db.add(u)
    db.flush()
    return u


def expect(status, code, fn, **kw):
    with pytest.raises(ApiError) as e:
        fn(**kw)
    assert (e.value.status_code, e.value.code) == (status, code)


def test_queue_defaults(db, user, env):
    a = queue_analysis(db, user, image=make_image(db, user, env))
    mv = db.get(ModelVersion, a.model_version_id)
    assert (mv.name, a.status, a.tile_size_px, a.scheme_id) == ("pix2pix_v4", "queued", 256, mv.scheme_id)
    cg = queue_analysis(db, user, image=make_image(db, user, env), ndvi_source="synthetic_cyclegan")
    assert db.get(ModelVersion, cg.model_version_id).family == "cyclegan"


def test_queue_validation(db, user, env):
    img = make_image(db, user, env)
    q = lambda **kw: queue_analysis(db, user, **kw)  # noqa: E731
    cg = db.scalar(select(ModelVersion.id).where(ModelVersion.family == "cyclegan"))
    expect(422, "one_source", q)
    expect(422, "invalid_model", q, image=img, model_version_id=cg)
    expect(422, "invalid_model", q, image=img, ndvi_source="real_multispectral", model_version_id=cg)
    expect(422, "bands_missing", q, image=img, ndvi_source="real_multispectral")
    expect(422, "invalid_tile_size", q, image=img, tile_size_px=512)
    expect(422, "invalid_area", q, image=img, manual_area_ha=0)
    expect(422, "invalid_area", q, image=img, manual_area_ha=10001)
    expect(422, "invalid_area", q, image=img, manual_area_ha=True)
    expect(422, "invalid_thresholds", q, image=img, user_thresholds={"sehat": 0.9})
    other = other_user(db)
    expect(403, "forbidden", lambda **kw: queue_analysis(db, other, **kw), image=img)
    f = Field(owner_id=other.id, name="Milik Siti")
    db.add(f)
    db.flush()
    expect(403, "forbidden", q, image=img, field_id=f.id)
    expect(404, "not_found", q, image=img, field_id=10**9)
    img.deleted_at = datetime.now(UTC)
    expect(404, "not_found", q, image=img)


def test_queue_ndvi_real_ortho_and_missing_reference(db, user, env):
    from app.models import OrthoMosaic

    ortho = OrthoMosaic(
        owner_id=user.id,
        kind="ndvi_real",
        storage_path="orthomosaics/x.tif",
        original_filename="x.tif",
        size_bytes=1,
        sha256="0" * 64,
    )
    db.add(ortho)
    db.flush()
    expect(422, "invalid_source", lambda **kw: queue_analysis(db, user, **kw), ortho=ortho)
    assert queue_analysis(db, user, ortho=ortho, ndvi_source="real_multispectral").model_version_id is None
    db.execute(HealthClassScheme.__table__.update().values(is_active=False))
    expect(
        503,
        "reference_missing",
        lambda **kw: queue_analysis(db, user, **kw),
        ortho=ortho,
        ndvi_source="real_multispectral",
    )
    db.execute(
        ModelVersion.__table__.update()
        .where(ModelVersion.family == "cyclegan")
        .values(family="pix2pix", is_default=False)
    )
    expect(
        503,
        "reference_missing",
        lambda **kw: queue_analysis(db, user, **kw),
        image=make_image(db, user, env),
        ndvi_source="synthetic_cyclegan",
    )


def test_queue_real_uses_active_scheme(db, user, env):
    name = "DJI_20260530085954_0001_D.JPG"
    if raster.find_band_files(name) is None:
        pytest.skip("sampel band multispektral tidak ada")
    a = queue_analysis(
        db, user, image=make_image(db, user, env, original_filename=name), ndvi_source="real_multispectral"
    )
    assert db.get(HealthClassScheme, a.scheme_id).is_active and a.model_version_id is None


# --- fixes folded in from earlier reviews --------------------------------------------------


def test_lower_bounds_rejects_lowest_class_and_bool(db, env):
    sid = db.scalar(select(HealthClassScheme.id).where(HealthClassScheme.code == "model_v4_5"))
    cls = scheme_classes(db, sid)
    for bad in ({"non_vegetasi": -0.5}, {"sehat": True}):
        with pytest.raises(ApiError) as e:
            validate_lower_bounds(cls, bad)
        assert e.value.code == "invalid_thresholds"


def test_find_band_skips_sidecars(tmp_path, monkeypatch):
    monkeypatch.setattr(raster, "CITRA_DB_DIR", tmp_path)
    for n in ("A_MS_NIR.TIF.aux.xml", "A_MS_NIR.aux.xml", "A_MS_NIR.TIF", "A_MS_R.tif", "A_MS_R.tif.aux.xml"):
        (tmp_path / n).write_bytes(b"x")
    nir, red = raster.find_band_files("A_D.JPG")
    assert (nir.name, red.name) == ("A_MS_NIR.TIF", "A_MS_R.tif")


def test_load_generator_wraps_bad_checkpoint_and_reloads_on_mtime(tmp_path, monkeypatch):
    ckpt = tmp_path / "g.pth"
    ckpt.write_bytes(b"not a checkpoint")
    mv = ModelVersion(name="t_gen", family="pix2pix", checkpoint_path=str(ckpt))
    with pytest.raises(inference.PipelineError) as e:
        inference.load_generator(mv)
    assert e.value.code == "model_missing"
    loads = []
    monkeypatch.setattr(inference, "_load_pix2pix", lambda p: loads.append(p) or object())
    first = inference.load_generator(mv)
    assert inference.load_generator(mv) is first and len(loads) == 1
    st = ckpt.stat()
    os.utime(ckpt, ns=(st.st_atime_ns, st.st_mtime_ns + 10**9))
    assert inference.load_generator(mv) is not first and len(loads) == 2


def test_old_classification_accepts_list():
    from app.api.fields import old_classification

    rows = [{"class": "sehat", "pct": 10.0, "ha": None}, {"class": "non_vegetasi", "pct": 90.0, "ha": None}]
    assert old_classification(rows) == {"moderate": {"pct": 10.0, "ha": None}}
    assert old_classification({"rusak": {"pct": 5, "ha": 1}}) == {"non_veg": {"pct": 5, "ha": 1}}


def _utm_ndvi_tif(path, lng, lat, shape=(200, 200), px=10.0):
    from pyproj import Transformer
    from rasterio.transform import from_origin

    x, y = Transformer.from_crs("EPSG:4326", "EPSG:32749", always_xy=True).transform(lng, lat)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=shape[0],
        width=shape[1],
        count=1,
        dtype="float32",
        crs="EPSG:32749",
        transform=from_origin(x, y, px, px),
    ) as ds:
        ds.write(np.tile(np.linspace(0.9, -0.9, shape[1], dtype=np.float32), (shape[0], 1)), 1)


def _ndvi_ortho(db, user, env, **tif):
    from app.models import OrthoMosaic

    (env / "ortho").mkdir(exist_ok=True)
    _utm_ndvi_tif(env / "ortho/n.tif", **tif)
    ortho = OrthoMosaic(
        owner_id=user.id,
        kind="ndvi_real",
        storage_path="ortho/n.tif",
        original_filename="n.tif",
        size_bytes=1,
        sha256="0" * 64,
    )
    db.add(ortho)
    db.flush()
    return ortho


def test_ortho_overlay_is_north_up_wgs84(db, user, env):
    from geoalchemy2.shape import to_shape

    # Lat -45: a UTM pixel grid is clearly not square in degrees there, so the overlay must be resampled.
    ortho = _ndvi_ortho(db, user, env, lng=111.0, lat=-45.0)
    a = run(db, queue_analysis(db, user, ortho=ortho, ndvi_source="real_multispectral"))
    west, south, east, north = to_shape(a.overlay_bounds).bounds
    assert 110.9 < west < east < 111.1 and -45.1 < south < north < -44.9  # lon/lat at the raster's true place
    with PILImage.open(env / a.overlay_png_path) as png:
        w, h = png.size
    assert w / h == pytest.approx((east - west) / (north - south), rel=0.03)
    assert w / h > 1.2  # the raster grid itself is square
    assert a.hotspots is not None and a.valid_pixels == 40000


def test_ortho_run_beats_heart_around_the_read(db, user, env, monkeypatch):
    from app.processing import pipeline

    events = []
    real = pipeline.read_geotiff
    monkeypatch.setattr(pipeline, "read_geotiff", lambda p: (events.append("read"), real(p))[1])
    ortho = _ndvi_ortho(db, user, env, lng=110.4, lat=-7.25)
    a = queue_analysis(db, user, ortho=ortho, ndvi_source="real_multispectral")
    db.commit()
    run_analysis(db, a.id, heartbeat=lambda: events.append("hb"))
    i = events.index("read")
    assert events[i - 1] == "hb" and events[i + 1] == "hb" and events.count("hb") >= 4
