"""M6.5: per-user limits on the heavy field routes (H5)."""

import pytest

from tests.test_fields import _mk
from tests.test_images import admin, auth, other  # noqa: F401

# Bodies only need to pass schema validation (it runs before the limiter); the handler may then answer 4xx.
FAR = [[-7.0, 110.0], [-7.0, 110.1], [-7.1, 110.1]]
ROUTES = [
    ("GET", "/api/fields/{fid}/drift", None, 30),
    ("POST", "/api/fields/{fid}/subplots", {"coords": FAR}, 60),
    ("GET", "/api/fields/export?format=geojson", None, 20),
    (
        "POST",
        "/api/fields/{fid}/split",
        {"line": {"type": "LineString", "coordinates": [[110.0, -7.0], [110.1, -7.1]]}},
        30,
    ),
]


@pytest.mark.parametrize("method,path,body,limit", ROUTES)
def test_route_rate_limited(client, auth, rate_limit_on, method, path, body, limit):
    path = path.format(fid=_mk(client, auth, "Petak")["id"])
    for _ in range(limit):  # the limit counts requests, whatever the handler answers
        assert client.request(method, path, headers=auth, json=body).status_code != 429
    r = client.request(method, path, headers=auth, json=body)
    assert r.status_code == 429 and r.json()["code"] == "rate_limited"


def test_limit_is_per_user(client, auth, other, rate_limit_on):
    for _ in range(20):
        assert client.get("/api/fields/export?format=geojson", headers=auth).status_code == 200
    assert client.get("/api/fields/export?format=geojson", headers=auth).status_code == 429
    assert client.get("/api/fields/export?format=geojson", headers=other).status_code == 200
