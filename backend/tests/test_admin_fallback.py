"""The /app file fallback must never serve admin files, whatever the path spelling (R93)."""

import pytest

from app.services.sessions import SESSION_COOKIE, create_session_token


@pytest.mark.parametrize(
    "path",
    [
        "/app/a/../admin/users.html",
        "/app/ADMIN/users.html",
        "/app/%61dmin/users.html",
        "/app/Admin/user.html",
        "/app/admin/users.html",
    ],
)
def test_fallback_never_serves_admin_files(client, user, path):
    client.cookies.set(SESSION_COOKIE, create_session_token(user))
    # build the request by hand so httpx does not normalise the dot-dot segments
    req = client.build_request("GET", path)
    req.url = req.url.copy_with(raw_path=path.encode())
    r = client.send(req)
    assert r.status_code == 404 and "Halaman tidak ditemukan" in r.text, path
