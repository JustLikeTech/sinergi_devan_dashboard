import pytest
from sqlalchemy import select

from app.models import AuditLog, AuthCode, Consent, User
from app.services import codes
from app.services.messaging import StubSender

PASSWORD = "Rahasia#123"


@pytest.fixture
def sender(monkeypatch):
    s = StubSender()
    monkeypatch.setattr(codes, "whatsapp_sender", lambda: s)
    monkeypatch.setattr(codes, "email_sender", lambda: s)
    return s


def farmer(**kw):
    return {
        "user_type": "petani",
        "username": "Budi_01",
        "password": PASSWORD,
        "full_name": "Budi",
        "age_confirmed": True,
        **kw,
    }


def mitra(**kw):
    return {
        "user_type": "mitra_industri",
        "email": "PT.Maju@contoh.id",
        "phone": "0812-3456-7890",
        "company_name": "PT Maju",
        "password": PASSWORD,
        "full_name": "Sari",
        "age_confirmed": True,
        **kw,
    }


def _codes(r):
    return {e["code"] for e in r.json()["errors"]}


def test_register_farmer_active_with_session(client, db):
    r = client.post("/api/auth/register", json=farmer())
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["token_type"] == "bearer" and body["user"]["username"] == "budi_01"
    assert "sawahku_session" in r.cookies
    assert client.get("/api/auth/me").status_code == 200
    u = db.scalar(select(User).where(User.username == "budi_01"))
    assert u.status == "active" and u.user_type == "petani" and u.age_confirmed_at
    rows = db.scalars(select(Consent).where(Consent.user_id == u.id)).all()
    assert {c.kind: c.document_version for c in rows} == {"terms_of_use": "2026-12-07", "privacy_notice": "2026-12-07"}
    assert db.scalar(select(AuditLog).where(AuditLog.action == "register", AuditLog.actor_id == u.id))


def test_register_requires_age_confirmed(client):
    for extra in ({"age_confirmed": False}, {"age_confirmed": None}):
        r = client.post("/api/auth/register", json=farmer(**extra))
        assert r.status_code == 422 and "age_not_confirmed" in _codes(r)
    body = farmer()
    del body["age_confirmed"]
    assert "age_not_confirmed" in _codes(client.post("/api/auth/register", json=body))


def test_register_role_ignored(client, db):
    r = client.post("/api/auth/register", json=farmer(role="admin"))
    assert r.status_code == 201 and r.json()["user"]["role"] == "user"


def test_register_mitra_pending_sends_code(client, db, sender):
    r = client.post("/api/auth/register", json=mitra())
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["pre_auth_token"] and body["masked_phone"] == "0812 •••• 7890"
    assert body["email"] == "PT.Maju@contoh.id" and "sawahku_session" not in r.cookies
    u = db.scalar(select(User).where(User.company_name == "PT Maju"))
    assert u.status == "pending" and u.phone == "+6281234567890" and u.username == "pt.maju"
    sent = dict(sender.sent)
    assert "Kode Sawahku" in sent["+6281234567890"]
    assert "http://localhost:8000/api/auth/verify-email?token=" in sent["PT.Maju@contoh.id"]
    assert {c.purpose for c in db.scalars(select(AuthCode).where(AuthCode.user_id == u.id))} == {
        "verify_phone",
        "verify_email",
    }
    assert db.scalar(select(Consent).where(Consent.user_id == u.id, Consent.kind == "terms_of_use"))


@pytest.mark.parametrize(
    "drop,code", [("email", "email_invalid"), ("phone", "phone_invalid"), ("company_name", "company_name_required")]
)
def test_register_mitra_requires_company_email_phone(client, sender, drop, code):
    body = mitra()
    del body[drop]
    r = client.post("/api/auth/register", json=body)
    assert r.status_code == 422 and code in _codes(r)


def test_register_validation_codes(client):
    r = client.post("/api/auth/register", json=farmer(username="A!"))
    assert "username_invalid" in _codes(r)
    r = client.post("/api/auth/register", json=mitra(email="bukan-email", phone="12345"))
    assert {"email_invalid", "phone_invalid"} <= _codes(r)


def test_register_duplicate_username_409(client, sender):
    assert client.post("/api/auth/register", json=farmer()).status_code == 201
    r = client.post("/api/auth/register", json=farmer(username="BUDI_01"))
    assert r.status_code == 409 and r.json()["code"] == "username_taken"


def test_register_duplicate_email_and_phone_409(client, sender):
    assert client.post("/api/auth/register", json=mitra()).status_code == 201
    r = client.post("/api/auth/register", json=mitra(email="pt.maju@CONTOH.id", phone="+6280000000001"))
    assert r.status_code == 409 and r.json()["code"] == "email_taken"
    r = client.post("/api/auth/register", json=mitra(email="lain@contoh.id", phone="6281234567890"))
    assert r.status_code == 409 and r.json()["code"] == "phone_taken"


def test_register_mitra_username_suffix_when_taken(client, db, sender):
    client.post("/api/auth/register", json=farmer(username="pt.maju"))
    r = client.post("/api/auth/register", json=mitra())
    assert r.status_code == 201
    name = db.scalar(select(User.username).where(User.company_name == "PT Maju"))
    assert name != "pt.maju" and name.startswith("pt.maju") and 9 <= len(name) <= 11


def test_register_weak_password(client):
    r = client.post("/api/auth/register", json=farmer(password="abc"))
    assert r.status_code == 422 and r.json()["code"] == "validation_error"
    errs = [e for e in r.json()["errors"] if e["field"] == "password"]
    assert {"password_too_short", "password_no_upper", "password_no_digit", "password_no_symbol"} <= {
        e["code"] for e in errs
    }
    assert all(e["detail"] for e in errs)


def test_register_malformed_json_field_body(client):
    r = client.post("/api/auth/register", content="{bad", headers={"content-type": "application/json"})
    assert r.status_code == 422 and r.json()["errors"][0]["field"] == "body"


def test_register_rate_limited(client, rate_limit_on):
    # invalid payloads (422 from the route) still count toward the limit
    codes_ = [client.post("/api/auth/register", json=farmer(password="x")).status_code for _ in range(11)]
    assert codes_[:10] == [422] * 10 and codes_[10] == 429


def test_register_duplicate_race_409(client, db, monkeypatch):
    assert client.post("/api/auth/register", json=farmer()).status_code == 201
    real = db.scalar
    # pre-check misses, as when a concurrent request commits between check and insert
    monkeypatch.setattr(
        db, "scalar", lambda stmt, *a, **k: None if str(stmt).startswith("SELECT users.id") else real(stmt, *a, **k)
    )
    r = client.post("/api/auth/register", json=farmer(full_name="Lain"))
    assert r.status_code == 409 and r.json()["code"] == "username_taken"


def test_register_send_failure_503_rolls_back(client, db, monkeypatch):
    class Boom:
        def send(self, *a):
            raise RuntimeError("smtp down")

    monkeypatch.setattr(codes, "whatsapp_sender", lambda: Boom())
    r = client.post("/api/auth/register", json=mitra())
    assert r.status_code == 503 and r.json()["code"] == "send_failed"
    assert db.scalar(select(User).where(User.company_name == "PT Maju")) is None


def test_register_non_sender_error_is_not_503(client, db, monkeypatch):
    from app.api import auth

    def boom(*a, **k):
        raise RuntimeError("bug")

    monkeypatch.setattr(auth, "audit", boom)
    with pytest.raises(RuntimeError):
        client.post("/api/auth/register", json=farmer())
    assert db.scalar(select(User).where(User.username == "budi_01")) is None


def test_register_73_byte_password_422(client):
    r = client.post(
        "/api/auth/register",
        json={
            "user_type": "petani",
            "username": "budi",
            "full_name": "Budi",
            "age_confirmed": True,
            "password": "Aa1!" + "a" * 69,
        },
    )
    assert r.status_code == 422
    assert "password_too_long" in [e["code"] for e in r.json()["errors"]]
