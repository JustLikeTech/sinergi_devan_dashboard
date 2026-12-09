import re
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app.models import AppSetting, AuditLog, AuthCode, TrustedDevice, User
from app.security import hash_password
from app.services import codes
from app.services.messaging import StubSender
from app.services.sessions import DEVICE_COOKIE, SESSION_COOKIE, revoke_user_access

PASSWORD = "Rahasia#123"
HASH = hash_password(PASSWORD)
PHONE = "+6281111111111"
EMAIL = "Ops@Pabrik.id"


@pytest.fixture
def sender(monkeypatch):
    s = StubSender()
    monkeypatch.setattr(codes, "whatsapp_sender", lambda: s)
    monkeypatch.setattr(codes, "email_sender", lambda: s)
    return s


def _now():
    return datetime.now(UTC)


def _user(db, **kw):
    u = User(
        **{
            "username": "budi",
            "full_name": "Budi",
            "password_hash": HASH,
            "user_type": "petani",
            "status": "active",
            "age_confirmed_at": _now(),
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
    return _user(
        db,
        username="ops",
        full_name="Sari",
        user_type="mitra_industri",
        company_name="PT Pabrik",
        email=EMAIL,
        phone=PHONE,
        phone_verified_at=_now(),
    )


def _login(client, identifier, password=PASSWORD, **kw):
    return client.post("/api/auth/login", json={"identifier": identifier, "password": password, **kw})


def _code(sender, destination):
    return re.search(r"\b(\d{6})\b", [t for d, t in sender.sent if d == destination][-1]).group(1)


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def _age_codes(db):
    """Move every code past the 60 s resend cooldown."""
    db.execute(update(AuthCode).values(created_at=AuthCode.created_at - timedelta(minutes=2)))
    db.flush()


def _mitra_two_step(client, db, sender, trust_device=False):
    r = _login(client, EMAIL)
    r = client.post(
        "/api/auth/login/verify",
        headers=_bearer(r.json()["pre_auth_token"]),
        json={"code": _code(sender, PHONE), "trust_device": trust_device},
    )
    _age_codes(db)
    return r


def test_farmer_login_one_step(client, db, farmer):
    r = _login(client, "BUDI")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["token_type"] == "bearer" and body["access_token"] and body["user"]["username"] == "budi"
    assert SESSION_COOKIE in r.cookies
    assert client.get("/api/auth/me").status_code == 200
    db.refresh(farmer)
    assert farmer.last_login_at is not None
    # the old frontend still sends {username, password}
    assert client.post("/api/auth/login", json={"username": "budi", "password": PASSWORD}).status_code == 200


def test_wrong_and_unknown_identifier_same_body(client, farmer):
    wrong = _login(client, "budi", "Salah#1234")
    unknown = _login(client, "tidakada", PASSWORD)
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() and wrong.json()["code"] == "invalid_credentials"


def test_mitra_login_two_step(client, db, mitra, sender):
    r = _login(client, "ops@PABRIK.id")
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == {"pre_auth_token", "masked_phone", "full_name", "email"}
    assert body["masked_phone"] == "0811 •••• 1111" and body["full_name"] == "Sari" and body["email"] == EMAIL
    assert SESSION_COOKIE not in r.cookies
    r = client.post(
        "/api/auth/login/verify",
        headers=_bearer(body["pre_auth_token"]),
        json={"code": _code(sender, PHONE), "trust_device": False},
    )
    assert r.status_code == 200, r.text
    assert r.json()["token_type"] == "bearer" and r.json()["user"]["user_type"] == "mitra_industri"
    assert SESSION_COOKIE in r.cookies and DEVICE_COOKIE not in r.cookies
    assert client.get("/api/auth/me").status_code == 200
    db.refresh(mitra)
    assert mitra.last_login_at is not None


def test_second_login_within_cooldown_still_reaches_step2(client, db, mitra, sender):
    assert "pre_auth_token" in _login(client, EMAIL).json()
    code = _code(sender, PHONE)
    sent = len(sender.sent)
    r = _login(client, EMAIL)
    assert r.status_code == 200 and r.json()["pre_auth_token"] and len(sender.sent) == sent
    r = client.post(
        "/api/auth/login/verify",
        headers=_bearer(r.json()["pre_auth_token"]),
        json={"code": code, "trust_device": False},
    )
    assert r.status_code == 200, r.text


def test_login_past_hourly_code_cap_429(client, db, mitra, sender):
    for _ in range(5):
        assert "pre_auth_token" in _login(client, EMAIL).json()
        _age_codes(db)
    r = _login(client, EMAIL)
    assert r.status_code == 429 and r.json()["code"] == "code_limit"


def test_mitra_wrong_code(client, db, mitra, sender):
    token = _login(client, EMAIL).json()["pre_auth_token"]
    code = _code(sender, PHONE)
    r = client.post(
        "/api/auth/login/verify",
        headers=_bearer(token),
        json={"code": "000000" if code != "000000" else "111111", "trust_device": True},
    )
    assert r.status_code == 400 and r.json()["code"] == "code_invalid"
    assert SESSION_COOKIE not in r.cookies and DEVICE_COOKIE not in r.cookies
    assert db.scalar(select(AuthCode.attempts).where(AuthCode.user_id == mitra.id)) == 1


def test_mitra_login_send_failure_503(client, mitra, monkeypatch):
    class Boom:
        def send(self, *a):
            raise RuntimeError("down")

    monkeypatch.setattr(codes, "whatsapp_sender", lambda: Boom())
    r = _login(client, EMAIL)
    assert r.status_code == 503
    assert r.json() == {"detail": "Kode belum bisa dikirim. Coba lagi beberapa saat lagi.", "code": "send_failed"}


def test_preauth_cannot_call_me(client, mitra, sender):
    token = _login(client, EMAIL).json()["pre_auth_token"]
    r = client.get("/api/auth/me", headers=_bearer(token))
    assert r.status_code == 401
    # nor can a session token or no token reach the step-2 endpoint
    assert client.post("/api/auth/login/verify", json={"code": "123456"}).status_code == 401


def test_trusted_device_skips_step2(client, db, mitra, sender):
    r = _mitra_two_step(client, db, sender, trust_device=True)
    assert r.status_code == 200 and DEVICE_COOKIE in r.cookies
    device = db.scalar(select(TrustedDevice).where(TrustedDevice.user_id == mitra.id))
    assert device.token_hash != r.cookies[DEVICE_COOKIE] and len(device.token_hash) == 64
    client.cookies.delete(SESSION_COOKIE)
    sent = len(sender.sent)
    r = _login(client, EMAIL)
    assert r.status_code == 200 and r.json()["access_token"] and SESSION_COOKIE in r.cookies
    assert len(sender.sent) == sent  # no code sent
    db.refresh(device)
    assert device.last_used_at is not None
    # an expired device no longer skips step 2
    device.expires_at = _now() - timedelta(seconds=1)
    db.flush()
    r = _login(client, EMAIL)
    assert r.status_code == 200 and "pre_auth_token" in r.json()
    # nor does an unknown device cookie
    _age_codes(db)
    client.cookies.clear()
    client.cookies.set(DEVICE_COOKIE, "palsu")
    assert "pre_auth_token" in _login(client, EMAIL).json()


def test_trusted_device_of_other_user_does_not_skip(client, db, mitra, sender):
    assert _mitra_two_step(client, db, sender, trust_device=True).status_code == 200
    _user(
        db,
        username="lain",
        full_name="Lain",
        user_type="mitra_industri",
        company_name="PT Lain",
        email="lain@pabrik.id",
        phone="+6282222222222",
        phone_verified_at=_now(),
    )
    r = _login(client, "lain@pabrik.id")  # the jar still holds the first user's device cookie
    assert r.status_code == 200 and "pre_auth_token" in r.json() and "access_token" not in r.json()


def test_trusted_device_revoked_after_password_change(client, db, mitra, sender):
    assert _mitra_two_step(client, db, sender, trust_device=True).status_code == 200
    assert "access_token" in _login(client, EMAIL).json()
    revoke_user_access(db, mitra)  # what a password change or reset calls
    assert db.scalar(select(TrustedDevice.revoked_at).where(TrustedDevice.user_id == mitra.id)) is not None
    r = _login(client, EMAIL)
    assert r.status_code == 200 and "pre_auth_token" in r.json() and "access_token" not in r.json()


def test_lockout_after_5_failures(client, db, farmer):
    for _ in range(5):
        r = _login(client, "budi", "Salah#1234")
        assert r.status_code == 401 and r.json()["code"] == "invalid_credentials"
    failed = db.scalars(select(AuditLog).where(AuditLog.action == "login_failed")).all()
    assert len(failed) == 5 and all(a.entity == "user" and a.entity_id == farmer.id for a in failed)
    assert db.scalar(select(AuditLog).where(AuditLog.action == "account_locked", AuditLog.entity_id == farmer.id))
    r = _login(client, "budi")  # right password, still locked
    assert r.status_code == 423 and r.json()["code"] == "account_locked"
    assert 0 < int(r.headers["Retry-After"]) <= 300
    # once the lock has passed, old failures do not lock again at once
    db.execute(
        update(AppSetting)
        .where(AppSetting.key == "lockout")
        .values(value={"max_failures": 5, "window_minutes": 15, "lock_minutes": 0})
    )
    db.flush()
    assert _login(client, "budi", "Salah#1234").status_code == 401
    assert _login(client, "budi").status_code == 200


def test_lockout_resets_after_successful_login(client, db, farmer):
    for _ in range(4):
        assert _login(client, "budi", "Salah#1234").status_code == 401
    assert _login(client, "budi").status_code == 200
    assert _login(client, "budi", "Salah#1234").status_code == 401
    assert _login(client, "budi").status_code == 200


def test_resend_email_channel(client, db, mitra, sender):
    token = _login(client, EMAIL).json()["pre_auth_token"]
    _age_codes(db)
    r = client.post("/api/auth/code/resend", headers=_bearer(token), json={"channel": "email"})
    assert r.status_code == 400 and r.json()["code"] == "email_unverified"
    mitra.email_verified_at = _now()
    db.flush()
    r = client.post("/api/auth/code/resend", headers=_bearer(token), json={"channel": "email"})
    assert r.status_code == 200, r.text
    r = client.post(
        "/api/auth/login/verify", headers=_bearer(token), json={"code": _code(sender, EMAIL), "trust_device": False}
    )
    assert r.status_code == 200
    # immediately again: cooldown
    r = client.post("/api/auth/code/resend", headers=_bearer(token), json={"channel": "whatsapp"})
    assert r.status_code == 429 and r.json()["code"] == "code_cooldown"


def _register_mitra(client):
    return client.post(
        "/api/auth/register",
        json={
            "user_type": "mitra_industri",
            "email": "PT.Maju@contoh.id",
            "phone": "0812-3456-7890",
            "company_name": "PT Maju",
            "password": PASSWORD,
            "full_name": "Sari",
            "age_confirmed": True,
        },
    )


def test_resend_verify_phone_email_unverified_ok(client, db, sender):
    token = _register_mitra(client).json()["pre_auth_token"]
    _age_codes(db)
    r = client.post("/api/auth/code/resend", headers=_bearer(token), json={"channel": "email"})
    assert r.status_code == 200, r.text
    r = client.post("/api/auth/verify-phone", headers=_bearer(token), json={"code": _code(sender, "PT.Maju@contoh.id")})
    assert r.status_code == 200


def test_verify_phone_activates_mitra(client, db, sender):
    token = _register_mitra(client).json()["pre_auth_token"]
    r = client.post("/api/auth/login/verify", headers=_bearer(token), json={"code": _code(sender, "+6281234567890")})
    assert r.status_code == 401  # a verify_phone token cannot finish a login
    r = client.post("/api/auth/verify-phone", headers=_bearer(token), json={"code": _code(sender, "+6281234567890")})
    assert r.status_code == 200, r.text
    assert r.json()["access_token"] and SESSION_COOKIE in r.cookies
    u = db.scalar(select(User).where(User.company_name == "PT Maju"))
    assert u.status == "active" and u.phone_verified_at is not None
    assert client.get("/api/auth/me").status_code == 200


def test_verify_email_link(client, db, sender):
    _register_mitra(client)
    link = [t for d, t in sender.sent if d == "PT.Maju@contoh.id"][-1]
    token = re.search(r"token=(\S+)", link).group(1)
    r = client.get("/api/auth/verify-email", params={"token": token}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/?email_verified=1"
    assert db.scalar(select(User.email_verified_at).where(User.company_name == "PT Maju")) is not None
    r = client.get("/api/auth/verify-email", params={"token": token}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/?email_verified=0"
    r = client.get("/api/auth/verify-email", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/?email_verified=0"


def test_pending_mitra_gets_verify_phone_token(client, db, sender):
    _register_mitra(client)
    assert _login(client, "pt.maju@contoh.id", "Salah#1234").status_code == 401
    sent = len(sender.sent)
    r = _login(client, "pt.maju@contoh.id")  # within the cooldown: token, but no new code
    assert r.status_code == 403 and r.json()["code"] == "account_pending" and r.json()["pre_auth_token"]
    assert SESSION_COOKIE not in r.cookies and len(sender.sent) == sent
    _age_codes(db)
    r = _login(client, "pt.maju@contoh.id")
    assert r.status_code == 403 and r.json()["masked_phone"] == "0812 •••• 7890"
    assert len(sender.sent) == sent + 1 and sender.sent[-1][0] == "+6281234567890"
    r = client.post(
        "/api/auth/verify-phone",
        headers=_bearer(r.json()["pre_auth_token"]),
        json={"code": _code(sender, "+6281234567890")},
    )
    assert r.status_code == 200, r.text


def test_suspended_login_403(client, db, farmer):
    farmer.status = "suspended"
    db.flush()
    r = _login(client, "budi")
    assert r.status_code == 403 and r.json()["code"] == "account_suspended"
    assert SESSION_COOKIE not in r.cookies and "access_token" not in r.json()


def test_login_rate_limited(client, rate_limit_on):
    codes_ = [_login(client, "tidakada").status_code for _ in range(11)]
    assert codes_[:10] == [401] * 10 and codes_[10] == 429


def _register_and_email_code(client, db, sender):
    token = _register_mitra(client).json()["pre_auth_token"]
    _age_codes(db)
    client.post("/api/auth/code/resend", headers=_bearer(token), json={"channel": "email"})
    return token, _code(sender, "PT.Maju@contoh.id")


def test_verify_phone_by_email_does_not_verify_phone(client, db, sender):
    token, code = _register_and_email_code(client, db, sender)
    r = client.post("/api/auth/verify-phone", headers=_bearer(token), json={"code": code})
    assert r.status_code == 200, r.text
    u = db.scalar(select(User).where(User.company_name == "PT Maju"))
    assert u.status == "active" and u.phone_verified_at is None and u.email_verified_at is not None


def test_verify_phone_by_whatsapp_leaves_email_unverified(client, db, sender):
    token = _register_mitra(client).json()["pre_auth_token"]
    client.post("/api/auth/verify-phone", headers=_bearer(token), json={"code": _code(sender, "+6281234567890")})
    u = db.scalar(select(User).where(User.company_name == "PT Maju"))
    assert u.phone_verified_at is not None and u.email_verified_at is None


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("post", "/api/auth/login/verify", {"code": "123456"}),
        ("post", "/api/auth/code/resend", {"channel": "whatsapp"}),
        ("post", "/api/auth/verify-phone", {"code": "123456"}),
        ("post", "/api/me/contact", {}),  # 422: still counted, no cooldown
        ("post", "/api/me/contact/verify", {"phone": "+6281234567891", "code": "123456"}),
    ],
)
def test_code_endpoints_rate_limited(client, db, farmer, rate_limit_on, method, path, body):
    from app.services.sessions import create_preauth_token, create_session_token

    token = create_session_token(farmer) if "/me/" in path else create_preauth_token(farmer, "login")
    statuses = [client.request(method, path, json=body, headers=_bearer(token)).status_code for _ in range(11)]
    assert 429 not in statuses[:10] and statuses[10] == 429
