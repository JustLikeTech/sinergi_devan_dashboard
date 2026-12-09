"""M6.4: latitude/longitude range checks and the LineString point shape."""

import pytest

from tests.test_fields import VLINE, _mk, _split
from tests.test_images import _square, admin, auth, other  # noqa: F401  (fixtures)

MSG = "Koordinat di luar jangkauan: lintang -90 sampai 90, bujur -180 sampai 180."


def _detail(r):
    assert r.status_code == 422, r.text
    body = r.json()
    assert body["code"] == "validation_error"
    return [e["detail"] for e in body["errors"]]


@pytest.mark.parametrize("pt", [[91, 110], [-91, 110], [-8.1, 181], [-8.1, -181]])
def test_field_point_out_of_range(client, auth, pt):
    coords = _square(-8.3, 113.6)[:3] + [pt]
    r = client.post("/api/fields", json={"name": "X", "coords": coords}, headers=auth)
    assert MSG in _detail(r)


def test_field_point_edges_ok(client, auth):
    # the schema accepts the extremes; any later polygon rule may still refuse them
    r = client.post(
        "/api/fields",
        json={"name": "X", "coords": [[-90, -180], [-90, 180], [90, 180], [90, -180]]},
        headers=auth,
    )
    assert MSG not in (e["detail"] for e in r.json().get("errors", []))


def test_subplot_point_out_of_range(client, auth):
    f = _mk(client, auth, "Lahan")
    r = client.post(f"/api/fields/{f['id']}/subplots", json={"coords": [[0, 0], [0, 1], [91, 1]]}, headers=auth)
    assert MSG in _detail(r)


def test_split_line_point_shape(client, auth):
    f = _mk(client, auth, "Lahan")
    assert _detail(_split(client, auth, f["id"], [[110.1], [110.2, -8.1]]))


def test_split_line_out_of_range(client, auth):
    f = _mk(client, auth, "Lahan")
    assert MSG in _detail(_split(client, auth, f["id"], [[200, -8.1], [110.2, -8.1]]))


def test_split_line_nan(client, auth):
    f = _mk(client, auth, "Lahan")
    r = client.post(
        f"/api/fields/{f['id']}/split",
        content='{"line": {"type": "LineString", "coordinates": [[NaN, -8.1], [110.2, -8.1]]}}',
        headers={**auth, "Content-Type": "application/json"},
    )
    assert r.status_code == 422


def test_split_line_valid_still_works(client, auth):
    f = _mk(client, auth, "Lahan")
    assert _split(client, auth, f["id"], VLINE).status_code == 201
