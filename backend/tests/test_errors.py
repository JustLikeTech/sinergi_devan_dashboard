from app.models import AuditLog
from app.services.sessions import create_session_token
from app.services.audit import audit


def _auth(user):
    return {"Authorization": f"Bearer {create_session_token(user)}"}


def test_404_body_has_code(client, user):
    r = client.get("/api/fields/999999", headers=_auth(user))
    assert r.status_code == 404
    assert set(r.json()) == {"detail", "code"}
    assert r.json()["code"] == "not_found"


def test_validation_error_shape(client):
    r = client.post("/api/auth/login", json={})
    assert r.status_code == 422
    body = r.json()
    assert body["code"] == "validation_error"
    assert "field" in body["errors"][0]


def test_request_id_header(client):
    assert client.get("/api/health").headers["X-Request-ID"]
    assert client.get("/api/health", headers={"X-Request-ID": "abc-123"}).headers["X-Request-ID"] == "abc-123"
    assert client.get("/api/health", headers={"X-Request-ID": "a b"}).headers["X-Request-ID"] != "a b"


def test_audit_writes_row(db, user):
    audit(db, "test_action", actor_id=user.id, details={"a": 1})
    db.flush()
    rows = db.query(AuditLog).filter_by(action="test_action").all()
    assert len(rows) == 1 and rows[0].details == {"a": 1}


def test_rate_limit_429(rate_limit_on):
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient

    from app.errors import install_error_handlers

    probe = FastAPI()
    install_error_handlers(probe)
    probe.state.limiter = rate_limit_on

    @probe.get("/p")
    @rate_limit_on.limit("1/minute")
    def p(request: Request):
        return {}

    c = TestClient(probe)
    assert c.get("/p").status_code == 200
    r = c.get("/p")
    assert r.status_code == 429 and r.json()["code"] == "rate_limited" and "Retry-After" in r.headers


def test_405_and_other_4xx_codes(client):
    r = client.delete("/api/health")
    assert r.status_code == 405 and r.json()["code"] == "method_not_allowed"
    from fastapi import HTTPException

    from app.errors import _http_error

    assert b"bad_request" in _http_error(None, HTTPException(418, "x")).body
