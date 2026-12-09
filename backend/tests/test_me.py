import io
import json
import re
from datetime import UTC, datetime

import pytest
from PIL import Image as PilImage

PILLOW_DEFAULT_LIMIT = PilImage.MAX_IMAGE_PIXELS  # captured before the app modules are imported

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.config import upload_dir
from app.models import AuditLog, Field, Image, TrustedDevice, User
from app.security import hash_password
from app.services import codes
from app.services.messaging import StubSender
from app.services.sessions import SESSION_COOKIE, create_session_token

PASSWORD = "Rahasia#123"
PHONE = "+6281111111111"


@pytest.fixture
def sender(monkeypatch):
    s = StubSender()
    monkeypatch.setattr(codes, "whatsapp_sender", lambda: s)
    monkeypatch.setattr(codes, "email_sender", lambda: s)
    return s


def _user(db, **kw):
    u = User(
        **{
            "username": "budi",
            "full_name": "Budi",
            "password_hash": hash_password(PASSWORD),
            "user_type": "petani",
            "status": "active",
            "age_confirmed_at": datetime.now(UTC),
            **kw,
        }
    )
    db.add(u)
    db.flush()
    return u


@pytest.fixture
def me(db, client):
    u = _user(db)
    client.cookies.set(SESSION_COOKIE, create_session_token(u))
    return u


def _jpeg_with_exif() -> bytes:
    im = PilImage.new("RGB", (600, 300), "green")
    exif = PilImage.Exif()
    exif[0x010F] = "CameraMaker"  # Make
    buf = io.BytesIO()
    im.save(buf, "JPEG", exif=exif)
    return buf.getvalue()


def _png(size=(50, 50)) -> bytes:
    buf = io.BytesIO()
    PilImage.new("RGB", size, "red").save(buf, "PNG")
    return buf.getvalue()


def test_get_me(client, me):
    body = client.get("/api/me").json()
    assert body["username"] == "budi" and body["email_verified"] is False and body["phone_verified"] is False
    assert body["masked_phone"] is None and body["avatar_url"] is None and body["ui_mode"] == "amateur"
    assert "password_changed_at" in body and "preferences" in body
    assert "password_hash" not in body and "avatar_path" not in body


def test_patch_me_updates_and_audits_type_change(client, me, db):
    r = client.patch(
        "/api/me",
        json={
            "full_name": "Budi S",
            "bio": "halo",
            "user_type": "kelompok_tani",
            "ui_mode": "professional",
            "username": "Budi.S",
        },
    )
    assert r.status_code == 200
    assert (r.json()["username"], r.json()["user_type"], r.json()["ui_mode"]) == (
        "budi.s",
        "kelompok_tani",
        "professional",
    )
    assert db.scalar(select(AuditLog).where(AuditLog.action == "user_type_change", AuditLog.actor_id == me.id))


def test_patch_me_username_taken(client, me, db):
    _user(db, username="siti")
    r = client.patch("/api/me", json={"username": "siti"})
    assert (r.status_code, r.json()["code"]) == (409, "username_taken")
    r = client.patch("/api/me", json={"username": "Ab"})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "username"


def test_patch_bio_too_long(client, me):
    r = client.patch("/api/me", json={"bio": "x" * 161})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "bio"


def test_switch_to_mitra_needs_contact(client, me, db):
    r = client.patch("/api/me", json={"user_type": "mitra_industri", "company_name": "PT A"})
    assert (r.status_code, r.json()["code"]) == (422, "mitra_needs_contact")
    me.email, me.phone = "a@b.id", PHONE
    me.email_verified_at = me.phone_verified_at = datetime.now(UTC)
    db.flush()
    assert client.patch("/api/me", json={"user_type": "mitra_industri"}).json()["code"] == "mitra_needs_contact"
    r = client.patch("/api/me", json={"user_type": "mitra_industri", "company_name": "PT A"})
    assert r.status_code == 200 and r.json()["company_name"] == "PT A"


def test_avatar_upload_reencoded_no_exif(client, me):
    raw = _jpeg_with_exif()
    assert PilImage.open(io.BytesIO(raw)).getexif()
    r = client.post("/api/me/avatar", files={"file": ("a.jpg", raw, "image/jpeg")})
    assert r.status_code == 200 and r.json()["avatar_url"].startswith("/api/me/avatar/400?v=")
    for size in (400, 96):
        got = client.get(f"/api/me/avatar/{size}")
        assert got.status_code == 200 and got.headers["content-type"] == "image/webp"
        im = PilImage.open(io.BytesIO(got.content))
        assert im.format == "WEBP" and im.size == (size, size)
        assert not im.getexif() and "exif" not in im.info
    old = list(upload_dir("avatars").iterdir())
    assert len(old) == 2
    client.post("/api/me/avatar", files={"file": ("b.png", _png(), "image/png")})
    new = list(upload_dir("avatars").iterdir())
    assert len(new) == 2 and not set(old) & set(new)
    assert client.delete("/api/me/avatar").status_code == 204
    assert list(upload_dir("avatars").iterdir()) == []
    assert client.get("/api/me/avatar/400").status_code == 404


def test_avatar_rejects_gif_and_big(client, me):
    buf = io.BytesIO()
    PilImage.new("RGB", (20, 20)).save(buf, "GIF")
    r = client.post("/api/me/avatar", files={"file": ("a.png", buf.getvalue(), "image/png")})
    assert (r.status_code, r.json()["code"]) == (422, "avatar_type")
    r = client.post("/api/me/avatar", files={"file": ("a.jpg", b"not an image", "image/jpeg")})
    assert (r.status_code, r.json()["code"]) == (422, "avatar_type")
    r = client.post("/api/me/avatar", files={"file": ("a.png", _png() + b"\0" * (2 * 1024 * 1024), "image/png")})
    assert (r.status_code, r.json()["code"]) == (413, "too_large")
    assert client.get("/api/me/avatar/400").status_code == 404
    assert client.get("/api/me/avatar/50").status_code == 404


def test_avatar_requires_login(client):
    assert client.get("/api/me/avatar/400").status_code == 401


def _code(sender, destination):
    return re.search(r"\b(\d{6})\b", [t for d, t in sender.sent if d == destination][-1]).group(1)


def test_change_contact_phone_flow(client, me, db, sender):
    me.phone = PHONE
    db.flush()
    r = client.post("/api/me/contact", json={"phone": "0822-2222-2222"})
    assert r.status_code == 200 and "2222" in r.json()["masked"]
    new = "+6282222222222"
    code = _code(sender, new)
    bad = client.post("/api/me/contact/verify", json={"phone": new, "code": "000000"})
    assert (bad.status_code, bad.json()["code"]) == (400, "code_invalid")
    db.refresh(me)
    assert me.phone == PHONE  # old value stays until verified
    r = client.post("/api/me/contact/verify", json={"phone": "0822 2222 2222", "code": code})
    assert r.status_code == 200 and r.json()["phone_verified"] is True
    db.refresh(me)
    assert me.phone == new and me.phone_verified_at is not None
    assert db.scalar(select(AuditLog).where(AuditLog.action == "contact_change", AuditLog.actor_id == me.id))


def test_change_contact_email_and_taken(client, me, db, sender):
    _user(db, username="siti", email="siti@contoh.id", phone="+6283333333333")
    assert client.post("/api/me/contact", json={"email": "siti@contoh.id"}).status_code == 409
    assert client.post("/api/me/contact", json={"phone": "+6283333333333"}).json()["code"] == "phone_taken"
    assert client.post("/api/me/contact", json={}).status_code == 422
    assert client.post("/api/me/contact", json={"email": "Budi@Contoh.id"}).status_code == 200
    code = _code(sender, "budi@contoh.id")
    r = client.post("/api/me/contact/verify", json={"email": "budi@contoh.id", "code": code})
    assert r.status_code == 200 and r.json()["email_verified"] is True


def test_change_password_revokes_devices(client, me, db):
    db.add(TrustedDevice(user_id=me.id, token_hash="a" * 64, expires_at=datetime(2999, 1, 1, tzinfo=UTC)))
    db.flush()
    old = create_session_token(me)
    r = client.post("/api/me/password", json={"current_password": "Salah#123", "new_password": "BaruLagi#456"})
    assert (r.status_code, r.json()["code"]) == (400, "wrong_password")
    r = client.post("/api/me/password", json={"current_password": PASSWORD, "new_password": "lemah"})
    assert r.status_code == 422 and r.json()["errors"][0]["code"].startswith("password_")
    r = client.post("/api/me/password", json={"current_password": PASSWORD, "new_password": "BaruLagi#456"})
    assert r.status_code == 200 and r.json()["access_token"]
    assert db.scalar(select(TrustedDevice.revoked_at).where(TrustedDevice.user_id == me.id)) is not None
    assert SESSION_COOKIE in r.headers["set-cookie"]
    assert client.get("/api/me").status_code == 200  # new cookie works
    client.cookies.clear()
    assert client.get("/api/me", headers={"Authorization": f"Bearer {old}"}).status_code == 401
    assert db.scalar(select(AuditLog).where(AuditLog.action == "password_change"))


def test_preferences_validation(client, me):
    good = {"text_scale": 125, "high_contrast": True, "cursor": "large", "reduce_motion": False}
    assert client.put("/api/me/preferences", json=good).json()["preferences"] == good
    assert client.get("/api/me").json()["preferences"] == good
    for bad in ({**good, "text_scale": 110}, {**good, "cursor": "huge"}, {"text_scale": 100}):
        assert client.put("/api/me/preferences", json=bad).status_code == 422


def test_export_has_no_hashes(client, me, db):
    other = _user(db, username="siti")
    db.add_all([Field(owner_id=me.id, name="Lahan A", manual_area_ha=2), Field(owner_id=other.id, name="Rahasia")])
    db.add(
        Image(
            uploader_id=me.id,
            storage_path="/secret/path.jpg",
            original_filename="a.jpg",
            mime_type="image/jpeg",
            size_bytes=10,
            sha256="f" * 64,
            metadata_status="complete",
        )
    )
    db.flush()
    r = client.get("/api/me/export")
    assert r.headers["content-disposition"] == 'attachment; filename="sawahku-data-saya.json"'
    text = r.text
    data = json.loads(text)
    assert set(data) >= {"profile", "consents", "cookie_consents", "fields", "images", "analyses"}
    assert [f["name"] for f in data["fields"]] == ["Lahan A"]
    assert data["images"][0]["original_filename"] == "a.jpg"
    for forbidden in (
        "password_hash",
        "sha256",
        "f" * 64,
        "/secret/path.jpg",
        "storage_path",
        "Rahasia",
        "avatar_path",
    ):
        assert forbidden not in text


def test_delete_request(client, me, db):
    assert client.post("/api/me/delete-request").status_code == 202
    assert db.scalar(select(AuditLog).where(AuditLog.action == "delete_request", AuditLog.actor_id == me.id))


def test_avatar_pixel_cap_and_alpha(client, me):
    buf = io.BytesIO()
    PilImage.new("L", (5100, 5100)).save(buf, "PNG")  # tiny bytes, 26M pixels
    assert len(buf.getvalue()) < 2 * 1024 * 1024
    r = client.post("/api/me/avatar", files={"file": ("a.png", buf.getvalue(), "image/png")})
    assert (r.status_code, r.json()["code"]) == (422, "avatar_type")
    buf = io.BytesIO()
    PilImage.new("RGBA", (40, 40), (0, 0, 0, 0)).save(buf, "PNG")
    r = client.post("/api/me/avatar", files={"file": ("a.png", buf.getvalue(), "image/png")})
    assert r.status_code == 200 and "?v=" in r.json()["avatar_url"]
    assert PilImage.open(io.BytesIO(client.get("/api/me/avatar/96").content)).convert("RGB").getpixel((5, 5)) == (
        255,
        255,
        255,
    )


def test_pillow_global_limit_untouched():
    assert PilImage.MAX_IMAGE_PIXELS == PILLOW_DEFAULT_LIMIT


def test_mitra_company_name_cannot_be_blanked(client, db):
    u = _user(
        db,
        username="ops",
        user_type="mitra_industri",
        company_name="PT A",
        email="o@p.id",
        phone=PHONE,
        email_verified_at=datetime.now(UTC),
        phone_verified_at=datetime.now(UTC),
    )
    client.cookies.set(SESSION_COOKIE, create_session_token(u))
    for blank in (None, "  "):
        r = client.patch("/api/me", json={"company_name": blank})
        assert (r.status_code, r.json()["errors"][0]["code"]) == (422, "company_name_required")


def test_change_password_rate_limited(client, me, rate_limit_on):
    codes_ = [
        client.post("/api/me/password", json={"current_password": "x", "new_password": "y"}).status_code
        for _ in range(11)
    ]
    assert codes_[-1] == 429 and codes_[0] == 400


@pytest.mark.parametrize("kind,value", [("phone", "+6282222222222"), ("email", "baru@contoh.id")])
def test_verify_contact_integrity_conflict_409(client, me, db, sender, monkeypatch, kind, value):
    client.post("/api/me/contact", json={kind: value})
    code = _code(sender, value)
    real_commit = db.commit

    def boom():
        db.commit = real_commit
        raise IntegrityError("INSERT", {}, Exception("duplicate key"))

    monkeypatch.setattr(db, "commit", boom)
    r = client.post("/api/me/contact/verify", json={kind: value, "code": code})
    assert (r.status_code, r.json()["code"]) == (409, f"{kind}_taken")
