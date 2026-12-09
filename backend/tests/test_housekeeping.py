"""Retention purge and account anonymisation (BSD 6). Runs as the owner role: the app role cannot delete audit rows."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import cli
from app.config import get_settings
from app.models import (
    AuditLog,
    AuthCode,
    CookieConsent,
    Field,
    HealthClassScheme,
    Image,
    ModelVersion,
    NdviAnalysis,
    OrthoMosaic,
    TrustedDevice,
    User,
)
from app.security import hash_password, verify_password
from app.services.housekeeping import run_housekeeping

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
BOUNDARY = "SRID=4326;POLYGON((113.6 -8.3,113.601 -8.3,113.601 -8.301,113.6 -8.301,113.6 -8.3))"
KEYS = {"auth_codes", "trusted_devices", "cookie_consents", "audit_logs", "accounts_anonymised"}


def ago(days, extra=0):
    """`days` old plus `extra` seconds: extra=-60 is just inside a window, +60 just outside."""
    return NOW - timedelta(days=days, seconds=extra)


@pytest.fixture
def owner_db(pg_engine):
    conn = pg_engine.connect()
    outer = conn.begin()
    session = Session(bind=conn, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        conn.close()


@pytest.fixture
def storage(tmp_path, monkeypatch):
    root = tmp_path / "store"
    root.mkdir()
    monkeypatch.setattr(get_settings(), "upload_dir", root)
    return root


def mkuser(db, name, **kw):
    u = User(
        username=name,
        full_name=name.title(),
        password_hash=hash_password("Sandi-Lama1!"),
        user_type=kw.pop("user_type", "petani"),
        status="active",
        age_confirmed_at=NOW,
        **kw,
    )
    db.add(u)
    db.flush()
    return u


def request_delete(db, user, days):
    db.add(AuditLog(actor_id=user.id, action="delete_request", entity="user", entity_id=user.id, created_at=ago(days)))
    db.flush()


def put(root, rel):
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x")
    return p


def count(db, model):
    return db.scalar(select(func.count()).select_from(model))


def mkimage(db, owner, sha, path):
    img = Image(
        uploader_id=owner.id,
        storage_path=path,
        original_filename="a.jpg",
        mime_type="image/jpeg",
        size_bytes=1,
        sha256=sha * 64,
        metadata_status="complete",
    )
    db.add(img)
    db.flush()
    return img


def test_purges_by_age(owner_db):
    u = mkuser(owner_db, "budi")
    for extra in (-60, 60):  # just inside, just outside each window
        owner_db.add(
            AuthCode(
                user_id=u.id,
                purpose="login",
                channel="email",
                destination_masked="b***",
                code_hash="h",
                expires_at=ago(7, extra),
                created_at=ago(7, extra),
            )
        )
        owner_db.add(TrustedDevice(user_id=u.id, token_hash=str(extra).ljust(64, "a"), expires_at=ago(30, extra)))
        owner_db.add(
            CookieConsent(
                user_id=u.id,
                functional=True,
                analytics=False,
                marketing=False,
                choice="custom",
                policy_version="1",
                created_at=ago(730, extra),
            )
        )
        owner_db.add(AuditLog(actor_id=u.id, action="login_failed", created_at=ago(365, extra)))
    # revoked_at wins over a later expiry: revoked 31 days ago -> gone; never revoked, expired 29 days ago -> kept
    owner_db.add(TrustedDevice(user_id=u.id, token_hash="r" * 64, expires_at=ago(-90), revoked_at=ago(31)))
    owner_db.add(TrustedDevice(user_id=u.id, token_hash="k" * 64, expires_at=ago(29)))
    owner_db.flush()
    audit_before = count(owner_db, AuditLog)

    counts = run_housekeeping(owner_db, NOW)

    assert counts == {
        "auth_codes": 1,
        "trusted_devices": 2,
        "cookie_consents": 1,
        "audit_logs": 1,
        "accounts_anonymised": 0,
    }
    assert count(owner_db, AuthCode) == 1
    assert count(owner_db, TrustedDevice) == 2  # inside the window, and the never-revoked one
    assert count(owner_db, CookieConsent) == 1
    assert count(owner_db, AuditLog) == audit_before - 1
    assert owner_db.get(User, u.id).deleted_at is None


def test_anonymises_after_30_days(owner_db, storage):
    cli.seed(owner_db)
    scheme_id = owner_db.scalar(select(func.min(HealthClassScheme.id)))
    model_id = owner_db.scalar(select(func.min(ModelVersion.id)))
    u = mkuser(
        owner_db,
        "siti",
        email="siti@example.com",
        phone="+628123456789",
        nickname="Sit",
        domicile="Jember",
        bio="halo",
        avatar_path="abc_400.webp",
    )
    other = mkuser(owner_db, "tono", email="tono@example.com", avatar_path="zzz_400.webp")
    field = Field(owner_id=u.id, name="Petak A", boundary=BOUNDARY)
    owner_db.add(field)
    owner_db.flush()

    def mkanalysis(owner, img, tag):
        a = NdviAnalysis(
            requested_by=owner.id,
            image_id=img.id,
            ndvi_source="synthetic_pix2pix",
            model_version_id=model_id,
            scheme_id=scheme_id,
            ndvi_raster_path=f"ndvi/{tag}.npy",
            overlay_png_path=f"overlay/{tag}.png",
            ndvi_geotiff_path=f"ndvi/{tag}.tif",
        )
        owner_db.add(a)
        owner_db.flush()
        return a

    mine, theirs = mkimage(owner_db, u, "a", "images/mine.jpg"), mkimage(owner_db, other, "b", "images/theirs.jpg")
    mine_an, their_an = mkanalysis(u, mine, "mine"), mkanalysis(other, theirs, "theirs")
    owner_db.add(TrustedDevice(user_id=u.id, token_hash="d" * 64, expires_at=ago(-30)))
    request_delete(owner_db, u, 31)
    outside = storage.parent / "outside.txt"
    outside.write_text("keep")
    mine_files = [
        "avatars/abc_400.webp",
        "avatars/abc_96.webp",
        "images/mine.jpg",
        "ndvi/mine.npy",
        "overlay/mine.png",
        "ndvi/mine.tif",
    ]
    other_files = ["avatars/zzz_400.webp", "images/theirs.jpg", "ndvi/theirs.npy", "overlay/theirs.png"]
    for rel in mine_files + other_files:
        put(storage, rel)

    counts = run_housekeeping(owner_db, NOW)

    assert counts["accounts_anonymised"] == 1
    owner_db.expire_all()
    u = owner_db.get(User, u.id)
    assert (u.username, u.full_name) == (f"dihapus.{u.id}", "Pengguna dihapus")
    assert (u.nickname, u.domicile, u.bio, u.avatar_path) == (None, None, None, None)
    assert u.email == f"dihapus.{u.id}@sawahku.invalid"
    assert u.phone == f"+620{u.id:011d}"
    assert u.status == "suspended" and u.deleted_at is not None
    assert not verify_password("Sandi-Lama1!", u.password_hash)
    assert owner_db.get(Image, mine.id).deleted_at is not None
    assert owner_db.get(NdviAnalysis, mine_an.id).overlay_png_path is None
    assert not any((storage / rel).exists() for rel in mine_files)
    assert count(owner_db, TrustedDevice) == 0
    audit_rows = owner_db.scalars(select(AuditLog).where(AuditLog.action == "account_anonymised")).all()
    assert [(a.actor_id, a.entity, a.entity_id) for a in audit_rows] == [(None, "user", u.id)]
    # nothing outside the user's scope is touched
    assert all((storage / rel).exists() for rel in other_files)
    assert outside.read_text() == "keep"
    assert owner_db.get(Field, field.id).name == "Petak A"  # the field row survives
    assert owner_db.get(Image, theirs.id).deleted_at is None
    assert owner_db.get(NdviAnalysis, their_an.id).overlay_png_path == "overlay/theirs.png"
    other = owner_db.get(User, other.id)
    assert (other.username, other.deleted_at, other.email) == ("tono", None, "tono@example.com")


def _scenario(db, storage):
    """A user due for anonymisation with a photo, an orthomosaic and a field that names a farmer."""
    u = mkuser(db, "lengkap")
    img = mkimage(db, u, "e", "images/p.jpg")
    img.gps_point, img.location_label = "SRID=4326;POINT(113.6 -8.3)", "Jember"
    img.exif, img.xmp, img.original_filename = {"Make": "DJI"}, {"x": "1"}, "rumah_budi.jpg"
    ortho = OrthoMosaic(
        owner_id=u.id,
        kind="rgb",
        storage_path="ortho/o.tif",
        preview_path="ortho/o.png",
        original_filename="sawah_pak_budi.tif",
        size_bytes=1,
        sha256="f" * 64,
    )
    field = Field(owner_id=u.id, name="Petak A", farmer_name="Pak Budi", boundary=BOUNDARY)
    db.add_all([ortho, field])
    request_delete(db, u, 31)
    files = [put(storage, rel) for rel in ("images/p.jpg", "ortho/o.tif", "ortho/o.png")]
    return u, img, ortho, field, files


def test_anonymise_clears_orthomosaics_and_pii(owner_db, storage):
    u, img, ortho, field, files = _scenario(owner_db, storage)
    run_housekeeping(owner_db, NOW)
    owner_db.expire_all()
    assert not any(f.exists() for f in files)
    assert ortho.deleted_at is not None and ortho.original_filename == "dihapus"
    assert (img.gps_point, img.location_label, img.exif, img.xmp) == (None, None, {}, {})
    assert img.original_filename == "dihapus" and img.deleted_at is not None
    assert field.farmer_name is None and field.name == "Petak A" and field.owner_id == u.id


def test_second_run_is_a_noop(owner_db, storage):
    _scenario(owner_db, storage)
    assert run_housekeeping(owner_db, NOW)["accounts_anonymised"] == 1
    audit_before = count(owner_db, AuditLog)
    assert run_housekeeping(owner_db, NOW) == dict.fromkeys(KEYS, 0)
    assert count(owner_db, AuditLog) == audit_before


def test_failed_commit_deletes_no_files(owner_db, storage, monkeypatch):
    *_, files = _scenario(owner_db, storage)

    def boom():
        raise RuntimeError("commit gagal")

    monkeypatch.setattr(owner_db, "commit", boom)
    with pytest.raises(RuntimeError):
        run_housekeeping(owner_db, NOW)
    assert all(f.exists() for f in files)


def test_never_deletes_outside_storage_root(owner_db, storage):
    u = mkuser(owner_db, "nakal", avatar_path="../../outside_400.webp")
    victim = storage.parent / "victim.jpg"
    victim.write_text("keep")
    mkimage(owner_db, u, "c", "../victim.jpg")
    request_delete(owner_db, u, 40)

    assert run_housekeeping(owner_db, NOW)["accounts_anonymised"] == 1
    assert victim.read_text() == "keep"
    assert owner_db.get(User, u.id).deleted_at is not None


def test_recent_request_untouched(owner_db):
    u = mkuser(owner_db, "baru", email="baru@example.com")
    request_delete(owner_db, u, 29)
    counts = run_housekeeping(owner_db, NOW)
    owner_db.expire_all()
    u = owner_db.get(User, u.id)
    assert counts["accounts_anonymised"] == 0
    assert (u.username, u.email, u.status, u.deleted_at) == ("baru", "baru@example.com", "active", None)


def test_later_request_resets_the_clock(owner_db):
    u = mkuser(owner_db, "ragu")
    request_delete(owner_db, u, 60)
    request_delete(owner_db, u, 5)  # the latest request decides
    assert run_housekeeping(owner_db, NOW)["accounts_anonymised"] == 0


def test_mitra_anonymised_keeps_constraints(owner_db):
    u = mkuser(
        owner_db,
        "pt.maju",
        user_type="mitra_industri",
        email="pt@example.com",
        phone="+628111222333",
        company_name="PT Maju",
    )
    request_delete(owner_db, u, 31)
    run_housekeeping(owner_db, NOW)
    owner_db.flush()  # the users_mitra_contact and phone CHECKs run here
    u = owner_db.get(User, u.id)
    assert (u.company_name, u.user_type) == ("Dihapus", "mitra_industri")
    assert u.phone.startswith("+620") and len(u.phone) == 15


def test_anonymised_user_cannot_log_in(owner_db, storage):
    from fastapi.testclient import TestClient

    from app.db import get_db
    from app.main import app as api

    u = mkuser(owner_db, "keluar", email="keluar@example.com", phone="+628999000111")
    request_delete(owner_db, u, 31)
    old = {"identifier": "keluar", "password": "Sandi-Lama1!"}
    api.dependency_overrides[get_db] = lambda: owner_db
    try:
        c = TestClient(api)
        assert c.post("/api/auth/login", json=old).status_code == 200
        run_housekeeping(owner_db, NOW)
        assert c.post("/api/auth/login", json=old).status_code == 401
        assert c.post("/api/auth/login", json={**old, "identifier": f"dihapus.{u.id}"}).status_code == 401
    finally:
        api.dependency_overrides.clear()


def test_dry_run_changes_nothing(owner_db, storage):
    u = mkuser(owner_db, "uji", avatar_path="d_400.webp")
    request_delete(owner_db, u, 31)
    owner_db.add(AuditLog(actor_id=u.id, action="login_failed", created_at=ago(400)))
    owner_db.add(
        CookieConsent(
            user_id=u.id,
            functional=True,
            analytics=False,
            marketing=False,
            choice="custom",
            policy_version="1",
            created_at=ago(800),
        )
    )
    owner_db.flush()
    avatar = put(storage, "avatars/d_400.webp")
    before = count(owner_db, AuditLog), count(owner_db, CookieConsent)

    counts = run_housekeeping(owner_db, NOW, dry_run=True)

    assert (counts["accounts_anonymised"], counts["audit_logs"], counts["cookie_consents"]) == (1, 1, 1)
    assert avatar.exists()
    assert (count(owner_db, AuditLog), count(owner_db, CookieConsent)) == before
    assert owner_db.get(User, u.id).deleted_at is None


def test_cli_housekeeping_dry_run(pg_engine, capsys):
    assert cli.main(["housekeeping", "--db", "test", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert all(k in out for k in KEYS)
    assert "DRY RUN" in out
