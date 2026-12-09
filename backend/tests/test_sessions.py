from datetime import UTC, datetime, timedelta

from app.security import verify_password
from app.services.passwords import password_problems
from app.services.sessions import (
    SESSION_COOKIE,
    create_preauth_token,
    create_session_token,
    revoke_user_access,
)


def _me(client, **kw):
    return client.get("/api/auth/me", **kw)


def test_cookie_session_works(client, user):
    client.cookies.set(SESSION_COOKIE, create_session_token(user))
    assert _me(client).status_code == 200


def test_bearer_still_works(client, user):
    r = _me(client, headers={"Authorization": f"Bearer {create_session_token(user)}"})
    assert r.status_code == 200 and r.json()["username"] == "budi"


def test_no_credentials_401(client):
    r = _me(client)
    assert r.status_code == 401 and r.json()["code"] == "unauthorized"


def test_preauth_token_rejected_as_session(client, user):
    r = _me(client, headers={"Authorization": f"Bearer {create_preauth_token(user, 'login')}"})
    assert r.status_code == 401 and r.json()["code"] == "unauthorized"


def test_old_token_rejected_after_password_change(client, db, user):
    token = create_session_token(user)
    user.password_changed_at = datetime.now(UTC) + timedelta(seconds=2)
    revoke_user_access(db, user)  # stamps now(); push it past the token's second
    user.password_changed_at = datetime.now(UTC) + timedelta(seconds=2)
    db.flush()
    r = _me(client, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401 and r.json()["code"] == "session_expired"
    client.cookies.set(SESSION_COOKIE, token)
    r = _me(client)
    assert r.status_code == 401 and r.json()["code"] == "session_expired"


def test_suspended_user_token_rejected(client, db, user):
    h = {"Authorization": f"Bearer {create_session_token(user)}"}
    user.status = "suspended"
    db.flush()
    r = _me(client, headers=h)
    assert r.status_code == 401 and r.json()["code"] == "account_suspended"
    user.status = "active"
    user.deleted_at = datetime.now(UTC)
    db.flush()
    r = _me(client, headers=h)
    assert r.status_code == 401 and r.json()["code"] == "unauthorized"


def test_logout_clears_cookie(client, user):
    client.cookies.set(SESSION_COOKIE, create_session_token(user))
    r = client.post("/api/auth/logout")
    assert r.status_code == 204
    cookie = r.headers["set-cookie"].lower()
    assert SESSION_COOKIE in cookie and ("max-age=0" in cookie or "1970" in cookie)


def test_login_sets_cookie(client, db, user):
    from app.security import hash_password

    user.password_hash = hash_password("Abcdef1!")
    db.flush()
    r = client.post("/api/auth/login", json={"username": "budi", "password": "Abcdef1!"})
    assert r.status_code == 200 and "access_token" in r.json()
    assert SESSION_COOKIE in r.headers["set-cookie"]
    assert _me(client).status_code == 200


def test_password_over_72_bytes_rejected(client, db, user):
    assert "password_too_long" in password_problems("Aa1!" + "a" * 69)
    long_pw = "Aa1!" + "a" * 69  # 73 bytes
    assert verify_password(long_pw, "$2b$12$" + "a" * 53) is False
    r = client.post("/api/auth/login", json={"username": "budi", "password": long_pw})
    assert r.status_code == 401


def test_two_password_changes_in_one_second_invalidate_between(client, db, user):
    revoke_user_access(db, user)
    token = create_session_token(user)
    revoke_user_access(db, user)  # same second as the first change
    r = _me(client, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401 and r.json()["code"] == "session_expired"


def test_trusted_device_days_setting(db, user):
    from unittest.mock import MagicMock

    from app.models import AppSetting, TrustedDevice
    from app.services.sessions import issue_trusted_device

    db.add(AppSetting(key="trusted_device_days", value=7))
    db.flush()
    req = MagicMock(headers={}, client=None)
    issue_trusted_device(db, user, req, MagicMock())
    db.flush()  # test session has autoflush off like production
    d = db.query(TrustedDevice).filter_by(user_id=user.id).one()
    assert timedelta(days=6, hours=23) < d.expires_at - datetime.now(UTC) <= timedelta(days=7)
