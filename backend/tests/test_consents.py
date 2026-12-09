import uuid
from datetime import UTC, datetime

from sqlalchemy import select

from app.models import CookieConsent, User
from app.security import hash_password
from app.services.sessions import SESSION_COOKIE, create_session_token

URL = "/api/consents/cookies"
BODY = {"functional": True, "analytics": False, "marketing": False, "choice": "custom"}


def _login(client, db):
    u = User(
        username="budi",
        full_name="Budi",
        password_hash=hash_password("Rahasia#123"),
        user_type="petani",
        status="active",
        age_confirmed_at=datetime.now(UTC),
    )
    db.add(u)
    db.flush()
    client.cookies.set(SESSION_COOKIE, create_session_token(u))
    return u


def test_visitor_consent_cookie_no_row(client, db):
    assert client.get(URL).json() == {"choice": None}
    r = client.put(URL, json=BODY)
    assert r.status_code == 200
    set_cookie = r.headers["set-cookie"].lower()
    assert "sawahku_consent=" in set_cookie and "httponly" not in set_cookie
    assert "samesite=lax" in set_cookie and "max-age=31536000" in set_cookie
    saved = r.json()
    assert saved["choice"] == "custom" and saved["version"] == "2026-12-07" and saved["functional"] is True
    assert client.get(URL).json() == saved
    assert db.scalar(select(CookieConsent)) is None


def test_visitor_with_anon_id_row(client, db):
    anon = uuid.uuid4()
    client.cookies.set("sawahku_anon", str(anon))
    assert client.put(URL, json=BODY).status_code == 200
    row = db.scalar(select(CookieConsent))
    assert (row.anon_id, row.user_id, row.choice, row.policy_version) == (anon, None, "custom", "2026-12-07")


def test_logged_in_consent_row(client, db):
    u = _login(client, db)
    assert client.get(URL).json() == {"choice": None}
    assert client.put(URL, json=BODY).status_code == 200
    assert client.put(URL, json={**BODY, "analytics": True}).status_code == 200
    assert db.query(CookieConsent).filter_by(user_id=u.id).count() == 2
    client.cookies.delete("sawahku_consent")
    got = client.get(URL).json()
    assert (got["analytics"], got["choice"], got["version"]) == (True, "custom", "2026-12-07")


def test_accept_all_forces_true(client):
    r = client.put(URL, json={"functional": False, "analytics": False, "marketing": False, "choice": "accept_all"})
    assert (r.json()["functional"], r.json()["analytics"], r.json()["marketing"]) == (True, True, True)
    r = client.put(
        URL, json={"functional": True, "analytics": True, "marketing": True, "choice": "reject_non_essential"}
    )
    assert (r.json()["functional"], r.json()["analytics"], r.json()["marketing"]) == (False, False, False)
    assert client.put(URL, json={**BODY, "choice": "nope"}).status_code == 422


def test_tampered_cookies_ignored(client, db):
    for bad in (
        "not json",
        '{"choice": "x"}',
        "[1]",
        "[" * 500 + "]" * 500,
        "[" * 5000,
        "x" * 2000,
        '{"functional": 1, "analytics": true, "marketing": true, "choice": "custom"}',
    ):
        client.cookies.set("sawahku_consent", bad)
        assert client.get(URL).json() == {"choice": None}
    client.cookies.set("sawahku_anon", "not-a-uuid")
    assert client.put(URL, json=BODY).status_code == 200
    assert db.scalar(select(CookieConsent)) is None


def test_invalid_session_cookie_is_visitor(client, db):
    client.cookies.set(SESSION_COOKIE, "garbage.token.value")
    assert client.get(URL).status_code == 200
    assert client.put(URL, json=BODY).status_code == 200
    assert db.scalar(select(CookieConsent)) is None


def test_logged_in_put_ignores_anon_id(client, db):
    u = _login(client, db)
    client.cookies.set("sawahku_anon", str(uuid.uuid4()))
    assert client.put(URL, json=BODY).status_code == 200
    row = db.scalar(select(CookieConsent))
    assert (row.user_id, row.anon_id) == (u.id, None)
