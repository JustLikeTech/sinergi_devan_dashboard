import re
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.models import AuditLog, AuthCode, User
from app.security import hash_password, verify_password
from app.services import codes
from app.services.messaging import StubSender
from app.services.sessions import DEVICE_COOKIE, create_session_token

PASSWORD = "Rahasia#123"
NEW = "BaruSekali#456"
PHONE = "+6281111111111"
EMAIL = "Ops@Pabrik.id"
FORGOT_DETAIL = (
    "Bila akun ditemukan dan memiliki WhatsApp atau email yang sudah diverifikasi, kode atau tautan atur ulang sudah "
    "dikirim. Akun tanpa WhatsApp atau email: hubungi admin atau ketua kelompok tani."
)
UNIFORM = {"sent": "maybe", "detail": FORGOT_DETAIL}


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
def farmer(db):
    return _user(db)


@pytest.fixture
def mitra(db):
    now = datetime.now(UTC)
    return _user(
        db,
        username="ops",
        user_type="mitra_industri",
        company_name="PT Pabrik",
        email=EMAIL,
        phone=PHONE,
        phone_verified_at=now,
        email_verified_at=now,
    )


def _forgot(client, identifier, **kw):
    return client.post("/api/auth/password/forgot", json={"identifier": identifier, **kw})


def _reset(client, identifier, new_password=NEW, **kw):
    return client.post("/api/auth/password/reset", json={"identifier": identifier, "new_password": new_password, **kw})


def _code(sender, destination):
    return re.search(r"\b(\d{6})\b", [t for d, t in sender.sent if d == destination][-1]).group(1)


def _login(client, identifier, password):
    return client.post("/api/auth/login", json={"identifier": identifier, "password": password})


def test_forgot_password_same_answer_for_unknown_user(client, sender, farmer):
    a = _forgot(client, "budi")  # farmer without verified contact
    b = _forgot(client, "tidakada")
    assert a.status_code == b.status_code == 200
    assert a.json() == b.json() == UNIFORM
    assert sender.sent == []


@pytest.mark.parametrize("ident", ["tidakada", "budi", "mitra@example.com", "ops", EMAIL])
def test_forgot_same_answer_for_every_identifier(client, sender, farmer, mitra, ident):
    r = _forgot(client, ident)
    assert r.status_code == 200 and r.json() == UNIFORM


def test_forgot_still_sends_to_verified_contact(client, sender, mitra):
    _forgot(client, "ops")
    assert _code(sender, PHONE)


def test_reset_by_whatsapp_code(client, db, sender, mitra):
    r = _forgot(client, EMAIL)
    assert r.status_code == 200 and r.json() == UNIFORM
    code = _code(sender, PHONE)
    assert _reset(client, EMAIL, code="000000" if code != "000000" else "111111").status_code == 400
    r = _reset(client, EMAIL, code=code)
    assert r.status_code == 200 and SESSION_NOT_SET(r)
    assert _reset(client, EMAIL, code=code).status_code == 400  # single use
    assert db.scalar(select(AuditLog.id).where(AuditLog.action == "password_reset", AuditLog.entity_id == mitra.id))
    db.refresh(mitra)
    assert _login(client, "ops", NEW).json()["pre_auth_token"]  # new password works (Mitra: step 2 follows)
    assert _login(client, "ops", PASSWORD).status_code == 401


def SESSION_NOT_SET(r):
    return "sawahku_session" not in r.cookies and "access_token" not in r.json()


def test_reset_by_email_link(client, sender, mitra):
    r = _forgot(client, "ops", channel="email")
    assert r.json() == UNIFORM
    text = sender.sent[-1][1]
    assert "/reset-password?token=" in text
    token = re.search(r"token=([\w-]+)", text).group(1)
    assert _reset(client, "ops", token="salah").status_code == 400
    assert _reset(client, "ops", token=token).status_code == 200
    assert _reset(client, "ops", token=token).status_code == 400


def test_admin_reset_code_for_farmer(client, db, sender, farmer):
    admin = _user(db, username="admin1", role="admin")
    h = {"Authorization": f"Bearer {create_session_token(admin)}"}
    r = client.post(f"/api/admin/users/{farmer.id}/password-reset", headers=h)
    assert r.status_code == 200, r.text
    body = r.json()
    assert re.fullmatch(r"\d{6}", body["code"]) and body["expires_at"]
    assert sender.sent == []
    assert db.scalar(
        select(AuditLog.id).where(
            AuditLog.action == "admin_password_reset", AuditLog.actor_id == admin.id, AuditLog.entity_id == farmer.id
        )
    )
    assert _reset(client, "budi", code=body["code"]).status_code == 200
    assert _login(client, "budi", NEW).status_code == 200
    # the plain code never lands in the audit trail
    assert body["code"] not in str(db.scalars(select(AuditLog.details)).all())


def test_admin_cannot_reset_admin(client, db):
    admin = _user(db, username="admin1", role="admin")
    other = _user(db, username="admin2", role="admin")
    h = {"Authorization": f"Bearer {create_session_token(admin)}"}
    r = client.post(f"/api/admin/users/{other.id}/password-reset", headers=h)
    assert r.status_code == 403 and r.json()["code"] == "forbidden"


def test_admin_reset_requires_admin(client, db, farmer):
    h = {"Authorization": f"Bearer {create_session_token(farmer)}"}
    assert client.post(f"/api/admin/users/{farmer.id}/password-reset", headers=h).status_code == 403


def test_reset_weak_password_rejected(client, db, sender, mitra):
    _forgot(client, EMAIL)
    code = _code(sender, PHONE)
    r = _reset(client, EMAIL, new_password="abc", code=code)
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "new_password"
    assert _reset(client, EMAIL, code=code).status_code == 200  # the code was not spent


def test_reset_revokes_old_sessions_and_devices(client, db, sender, mitra):
    old = {"Authorization": f"Bearer {create_session_token(mitra)}"}
    assert client.get("/api/auth/me", headers=old).status_code == 200
    # trusted device made through the real two-step login
    r = _login(client, EMAIL, PASSWORD)
    code = _code(sender, PHONE)
    r = client.post(
        "/api/auth/login/verify",
        headers={"Authorization": f"Bearer {r.json()['pre_auth_token']}"},
        json={"code": code, "trust_device": True},
    )
    assert r.status_code == 200 and DEVICE_COOKIE in client.cookies
    client.cookies.delete("sawahku_session")
    db.execute(update(AuthCode).values(created_at=AuthCode.created_at - timedelta(minutes=2)))
    db.flush()
    assert _login(client, EMAIL, PASSWORD).json().get("access_token")  # trusted: step 2 skipped
    client.cookies.delete("sawahku_session")

    _forgot(client, EMAIL)
    assert _reset(client, EMAIL, code=_code(sender, PHONE)).status_code == 200

    assert client.get("/api/auth/me", headers=old).status_code == 401
    r = _login(client, EMAIL, NEW)
    assert r.status_code == 200 and "pre_auth_token" in r.json() and "access_token" not in r.json()


def test_forgot_rate_limited(client, rate_limit_on):
    codes_ = [_forgot(client, "nobody").status_code for _ in range(11)]
    assert codes_[-1] == 429


def _admin_h(db):
    return {"Authorization": f"Bearer {create_session_token(_user(db, username='admin1', role='admin'))}"}


def test_reset_consumes_other_open_codes(client, db, sender, mitra):
    admin_code = client.post(f"/api/admin/users/{mitra.id}/password-reset", headers=_admin_h(db)).json()["code"]
    db.execute(update(AuthCode).values(created_at=AuthCode.created_at - timedelta(minutes=2)))
    _forgot(client, "ops", channel="email")
    token = re.search(r"token=([\w-]+)", sender.sent[-1][1]).group(1)
    db.execute(update(AuthCode).values(created_at=AuthCode.created_at - timedelta(minutes=2)))
    _forgot(client, "ops")
    assert _reset(client, "ops", code=_code(sender, PHONE)).status_code == 200
    assert _reset(client, "ops", new_password="Lain#Sekali789", code=admin_code).status_code == 400
    assert _reset(client, "ops", new_password="Lain#Sekali789", token=token).status_code == 400


def test_admin_code_expires_at_is_stored_value(client, db, farmer):
    r = client.post(f"/api/admin/users/{farmer.id}/password-reset", headers=_admin_h(db))
    stored = db.scalar(select(AuthCode.expires_at).where(AuthCode.user_id == farmer.id))
    assert datetime.fromisoformat(r.json()["expires_at"]) == stored


def test_login_code_cannot_reset_password(client, db, sender, mitra):
    _login(client, EMAIL, PASSWORD)
    assert _reset(client, EMAIL, code=_code(sender, PHONE)).status_code == 400


def test_admin_code_for_other_user_rejected(client, db, farmer):
    other = _user(db, username="siti")
    h = _admin_h(db)
    code = client.post(f"/api/admin/users/{farmer.id}/password-reset", headers=h).json()["code"]
    other_code = client.post(f"/api/admin/users/{other.id}/password-reset", headers=h).json()["code"]
    # both users hold a live code: farmer's code must not open siti's account
    assert _reset(client, "siti", code=code).status_code == 400
    assert verify_password(PASSWORD, other.password_hash)  # siti's password untouched
    assert _reset(client, "siti", code=other_code).status_code == 200
    assert verify_password(PASSWORD, farmer.password_hash)


def test_unverified_phone_gets_generic_answer(client, db, sender):
    _user(db, username="rina", phone=PHONE)
    r = _forgot(client, "rina")
    assert r.json() == UNIFORM and sender.sent == []


def _boom(*a, **k):
    raise RuntimeError("provider down")


def _age_codes(db):
    db.execute(update(AuthCode).values(created_at=datetime.now(UTC) - timedelta(minutes=30)))
    db.commit()


@pytest.mark.parametrize("case", ["cooldown", "code_limit", "send_failure"])
def test_forgot_identical_for_unknown_and_error_paths(client, db, sender, mitra, monkeypatch, case):
    unknown = _forgot(client, "tidakada")
    assert _forgot(client, "ops").status_code == 200  # first send leaves a code behind
    if case != "cooldown":
        _age_codes(db)  # out of the resend window
    if case == "code_limit":
        monkeypatch.setattr(codes, "get_setting", lambda *a: {"max_sends_per_hour": 0})
    if case == "send_failure":
        monkeypatch.setattr(sender, "send", _boom)
    before = len(sender.sent)
    r = _forgot(client, "ops")
    assert (r.status_code, r.json()) == (unknown.status_code, unknown.json()) == (200, UNIFORM)
    assert len(sender.sent) == before  # the error path really ran: nothing new was sent
