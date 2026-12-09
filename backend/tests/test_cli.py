import subprocess
import sys
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from app.cli import create_admin, load_samples, seed
from app.config import BACKEND_DIR
from app.models import AppSetting, CameraProfile, HealthClassScheme, Image, ModelVersion, NdviAnalysis, User
from app.security import verify_password

SETTING_KEYS = {
    "max_upload_mb",
    "max_batch_files",
    "max_avatar_mb",
    "default_tile_overlap_px",
    "maintenance_message",
    "dashboard_alert_rules",
    "legal_versions",
    "otp",
    "trusted_device_days",
    "lockout",
    "map_tile_url",
}


def _versions(db):
    return {m.name: m for m in db.scalars(select(ModelVersion))}


def test_seed_schemes_idempotent(db):
    seed(db)
    seed(db)
    schemes = {s.code: s for s in db.scalars(select(HealthClassScheme))}
    assert set(schemes) == {"model_v4_5", "thesis_4"}
    assert schemes["model_v4_5"].is_active and not schemes["thesis_4"].is_active
    v45 = {c.code: c for c in schemes["model_v4_5"].classes}
    assert [c.code for c in schemes["model_v4_5"].classes] == [
        "sangat_sehat",
        "sehat",
        "kurang_sehat",
        "rusak",
        "non_vegetasi",
    ]
    want = {
        "sangat_sehat": ("Sangat Sehat", "0.60", "1.00", "#1a9850"),
        "sehat": ("Sehat", "0.40", "0.60", "#91cf60"),
        "kurang_sehat": ("Kurang Sehat", "0.20", "0.40", "#fee08b"),
        "rusak": ("Rusak", "0.00", "0.20", "#d73027"),
        "non_vegetasi": ("Non Vegetasi", "-1.00", "0.00", "#8c8c8c"),
    }
    for code, (label, lo, hi, color) in want.items():
        c = v45[code]
        assert (c.label_id, c.ndvi_min, c.ndvi_max, c.color_hex) == (label, Decimal(lo), Decimal(hi), color)
    assert {c.code for c in v45.values() if c.is_damaged} == {"rusak"}
    t4 = {c.code: (c.ndvi_min, c.ndvi_max, c.is_damaged) for c in schemes["thesis_4"].classes}
    assert t4 == {
        "sangat_sehat": (Decimal("0.66"), Decimal("1.00"), False),
        "sehat": (Decimal("0.33"), Decimal("0.66"), False),
        "kurang_sehat": (Decimal("0.00"), Decimal("0.33"), False),
        "rusak": (Decimal("-1.00"), Decimal("0.00"), True),
    }


def test_seed_models_cameras_settings(db):
    seed(db)
    seed(db)
    v = _versions(db)
    assert set(v) == {"pix2pix_v4", "pix2pix_v3", "cyclegan_v2_2"}
    v4 = v["pix2pix_v4"]
    assert (v4.is_default, v4.is_selectable, v4.input_size_px, v4.tile_overlap_px, v4.supported_tile_sizes) == (
        True,
        True,
        256,
        32,
        [256],
    )
    schemes = {s.id: s.code for s in db.scalars(select(HealthClassScheme))}
    assert schemes[v4.scheme_id] == "model_v4_5"
    assert schemes[v["pix2pix_v3"].scheme_id] == "thesis_4"
    assert v["pix2pix_v3"].is_selectable and not v["pix2pix_v3"].is_default
    assert "Pix2Pix V3 · 4 kelas" in v["pix2pix_v3"].notes
    assert not v["cyclegan_v2_2"].is_selectable and not v["cyclegan_v2_2"].is_default
    assert v["cyclegan_v2_2"].family == "cyclegan"
    cams = {c.model: c for c in db.scalars(select(CameraProfile))}
    p3 = cams["DJI Phantom 3 Standard"]
    assert (p3.sensor_width_mm, p3.sensor_height_mm, p3.focal_length_mm, p3.image_width_px, p3.image_height_px) == (
        Decimal("6.17"),
        Decimal("4.55"),
        Decimal("3.61"),
        4000,
        3000,
    )
    m3 = cams["DJI Mavic 3M RGB"]
    assert (m3.sensor_width_mm, m3.sensor_height_mm, m3.focal_length_mm, m3.image_width_px, m3.image_height_px) == (
        Decimal("17.3"),
        Decimal("13.0"),
        Decimal("12.29"),
        5280,
        3956,
    )
    assert len(cams) == 2
    s = {a.key: a.value for a in db.scalars(select(AppSetting))}
    assert set(s) == SETTING_KEYS
    assert s["otp"] == {"ttl_seconds": 300, "resend_seconds": 60, "max_sends_per_hour": 5}
    assert s["lockout"] == {"max_failures": 5, "window_minutes": 15, "lock_minutes": 5}


GOOD = dict(username="admin", email="a@sawahku.local", phone="+6281200000000", password="Str0ng!pass")


def test_create_admin(db):
    u = create_admin(db, **GOOD)
    assert (u.role, u.status, u.user_type) == ("admin", "active", "petani")
    assert u.email_verified_at and u.phone_verified_at and u.age_confirmed_at
    assert verify_password(GOOD["password"], u.password_hash)


def test_create_admin_exists(db):
    create_admin(db, **GOOD)
    with pytest.raises(SystemExit, match="Admin sudah ada"):
        create_admin(db, **{**GOOD, "password": "Other1!pass"})
    assert db.scalar(select(func.count()).select_from(User)) == 1


@pytest.mark.parametrize("field,value", [("email", "A@sawahku.local"), ("phone", "+6281200000000")])
def test_create_admin_duplicate_email_clean_error(db, field, value):
    create_admin(db, **GOOD)
    other = {**GOOD, "username": "admin2", "email": "b@sawahku.local", "phone": "+6281200000001", field: value}
    with pytest.raises(SystemExit) as e:
        create_admin(db, **other)
    msg = str(e.value)
    assert "sudah dipakai" in msg and GOOD["password"] not in msg and "INSERT" not in msg and "[SQL" not in msg


@pytest.mark.parametrize(
    "field,value,msg",
    [
        ("phone", "081200000000", r"\+62"),
        ("phone", "+62812", r"\+62"),
        ("password", "Sh0rt!a", "8"),
        ("password", "alllower1!", "besar"),
        ("password", "ALLUPPER1!", "kecil"),
        ("password", "NoDigits!!", "angka"),
        ("password", "NoSymbol12", "simbol"),
    ],
)
def test_create_admin_validation(db, field, value, msg):
    with pytest.raises(ValueError, match=msg):
        create_admin(db, **{**GOOD, field: value})


def test_cli_seed_subprocess(pg_engine):
    try:
        for _ in range(2):
            r = subprocess.run(
                [sys.executable, "-m", "app.cli", "seed", "--db", "test"],
                cwd=BACKEND_DIR,
                capture_output=True,
                text=True,
            )
            assert r.returncode == 0, r.stderr
        with pg_engine.connect() as c:
            assert c.exec_driver_sql("select count(*) from health_class_schemes").scalar() == 2
    finally:  # the subprocess commits for real: leave the shared test DB clean
        with pg_engine.begin() as c:
            c.exec_driver_sql(
                "truncate model_versions, health_classes, health_class_schemes, "
                "camera_profiles, app_settings restart identity cascade"
            )


def test_reseed_preserves_operator_edits(db):
    seed(db)
    mv = _versions(db)["pix2pix_v4"]
    mv.metrics = {"mae": 0.1}
    mv.checkpoint_sha256 = "abc"  # checkpoint file absent in CI: must not be nulled
    setting = db.scalar(select(AppSetting).where(AppSetting.key == "max_upload_mb"))
    setting.value = 99
    scheme = db.scalar(select(HealthClassScheme).where(HealthClassScheme.code == "thesis_4"))
    db.scalar(
        select(HealthClassScheme).where(HealthClassScheme.code == "model_v4_5")
    ).is_active = False  # only one scheme may be active
    db.flush()
    scheme.is_active = True
    db.flush()
    seed(db)
    db.refresh(mv), db.refresh(setting), db.refresh(scheme)
    assert mv.metrics == {"mae": 0.1}
    assert setting.value == 99 and scheme.is_active is True
    if not (BACKEND_DIR / mv.checkpoint_path).is_file():
        assert mv.checkpoint_sha256 == "abc"


SAMPLE = BACKEND_DIR.parent / "citra_database" / "D" / "DJI_20260530085954_0001_D.JPG"


@pytest.mark.skipif(not SAMPLE.is_file(), reason="sample photo not available")
def test_load_samples_idempotent(client, db, user, tmp_path):
    folder = tmp_path / "samples"
    folder.mkdir()
    data = SAMPLE.read_bytes()
    (folder / "a.JPG").write_bytes(data)
    (folder / "b.JPG").write_bytes(data + b"\0")  # trailing byte: still a JPEG, different sha256
    (folder / "note.txt").write_text("skip")

    assert load_samples(db, folder, user.username, analyze=True) == (2, 0, 2)
    assert load_samples(db, folder, user.username, analyze=True) == (0, 2, 0)
    assert db.scalar(select(func.count()).select_from(Image)) == 2
    assert db.scalar(select(func.count()).select_from(NdviAnalysis)) == 2

    with pytest.raises(SystemExit, match="tidak ditemukan"):
        load_samples(db, folder, "nobody", analyze=False)
