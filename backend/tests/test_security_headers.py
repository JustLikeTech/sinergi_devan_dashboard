"""M6.2: security headers, CSP, Origin check, body limit, request id on 500."""

import pytest
from fastapi.testclient import TestClient

import app.main
from app.middleware import CSP, DOCS_CSP
from app.services.sessions import SESSION_COOKIE, create_session_token


def test_csp_on_pages(client):
    for path in ("/", "/auth/login"):
        r = client.get(path)
        assert r.headers["Content-Security-Policy"] == CSP
    assert "'unsafe-inline'" not in CSP


def test_docs_get_docs_csp(client):
    assert client.get("/docs").headers["Content-Security-Policy"] == DOCS_CSP


def test_security_headers_on_api(client):
    h = client.get("/api/health").headers
    assert h["X-Content-Type-Options"] == "nosniff"
    assert h["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert h["X-Frame-Options"] == "DENY"
    assert "geolocation=(self)" in h["Permissions-Policy"]
    assert h["Cross-Origin-Opener-Policy"] == "same-origin"
    assert "Cache-Control" not in h


@pytest.mark.parametrize("path", ["/css/base.css", "/js/boot.js"])
def test_static_assets_revalidate(client, path):
    r = client.get(path)
    assert r.headers["Cache-Control"] == "no-cache"
    assert "etag" in r.headers


def test_page_cache_control_kept(client, user):
    client.cookies.set(SESSION_COOKIE, create_session_token(user))
    assert client.get("/app/dasbor").headers["Cache-Control"] == "no-store"
    client.cookies.clear()
    assert client.get("/").headers["Cache-Control"] == "no-cache"


def test_no_cors_by_default(client):
    r = client.options(
        "/api/auth/login",
        headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
    )
    assert "access-control-allow-origin" not in r.headers


def _post(client, origin=None, **kw):
    headers = kw.pop("headers", {})
    if origin is not None:
        headers["Origin"] = origin
    return client.post("/api/auth/login", json={}, headers=headers, **kw)


def test_cross_origin_post_rejected(client):
    r = _post(client, "https://evil.example")
    assert r.status_code == 403
    assert r.json() == {"detail": "Permintaan dari situs lain ditolak", "code": "bad_origin"}


def test_null_origin_rejected(client):
    assert _post(client, "null").json()["code"] == "bad_origin"


def test_same_origin_post_allowed(client):
    assert _post(client, "http://testserver").status_code != 403


def test_same_host_origin_allowed_behind_proxy(client):
    r = _post(client, "https://sawahku.example", headers={"Host": "sawahku.example"})
    assert r.status_code != 403


def test_listed_origin_allowed(client, monkeypatch):
    # Rebuilt per call from settings would be overkill; the middleware takes the list directly.
    from app.middleware import OriginCheckMiddleware

    seen = []

    async def inner(scope, receive, send):
        seen.append(1)

    mw = OriginCheckMiddleware(inner, ["https://ok.example"])
    scope = {
        "type": "http",
        "method": "POST",
        "path": "/api/x",
        "headers": [(b"origin", b"https://ok.example"), (b"host", b"other")],
    }
    import asyncio

    asyncio.run(mw(scope, None, None))
    assert seen


def test_no_origin_allowed(client):
    assert _post(client).status_code != 403


def test_body_limit_json(client):
    r = client.post("/api/auth/login", content=b"{" + b" " * (2 * 1024 * 1024) + b"}")
    assert r.status_code == 413
    assert r.json() == {"detail": "Ukuran permintaan terlalu besar", "code": "payload_too_large"}
    assert "X-Request-ID" in r.headers


def test_body_limit_allows_max_geotiff_multipart(client):
    r = client.post(
        "/api/auth/login",
        content=b"x",
        headers={"Content-Type": "multipart/form-data; boundary=x", "Content-Length": str(1024 * 1024 * 1024 + 65536)},
    )
    assert r.status_code != 413


def test_500_has_request_id(monkeypatch):
    def boom(db):
        raise RuntimeError("x")

    monkeypatch.setattr(app.main, "_worker_state", boom)
    with TestClient(app.main.app, raise_server_exceptions=False) as c:
        r = c.get("/api/health")
    assert r.status_code == 500
    assert r.json() == {"detail": "Terjadi kesalahan pada server", "code": "server_error"}
    assert r.headers["X-Request-ID"]
