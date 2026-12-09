def test_legal_versions(client):
    r = client.get("/api/legal/versions")
    assert r.status_code == 200
    assert r.json()["privacy_notice"] == "2026-12-07" and r.json()["terms_of_use"]


def test_health_classes_active_scheme(client):
    r = client.get("/api/health-classes")
    assert r.status_code == 200
    body = r.json()
    assert body["code"] == "model_v4_5"
    assert [(c["label_id"], c["color_hex"], c["is_damaged"]) for c in body["classes"]] == [
        ("Sangat Sehat", "#1a9850", False),
        ("Sehat", "#91cf60", False),
        ("Kurang Sehat", "#fee08b", False),
        ("Rusak", "#d73027", True),
        ("Non Vegetasi", "#8c8c8c", False),
    ]
    assert float(body["classes"][0]["ndvi_min"]) == 0.6


def test_model_versions_selectable(client):
    r = client.get("/api/model-versions?selectable=true")
    assert r.status_code == 200
    assert [m["name"] for m in r.json()] == ["pix2pix_v4", "pix2pix_v3"]
    assert "checkpoint" not in r.text
    assert "cyclegan" not in r.text


def test_camera_profiles(client):
    r = client.get("/api/camera-profiles")
    assert r.status_code == 200 and len(r.json()) == 2 and r.json()[0]["model"]


def test_health_classes_has_scheme_id(client, db):
    from sqlalchemy import select

    from app.models import HealthClassScheme

    active = db.scalar(select(HealthClassScheme).where(HealthClassScheme.is_active))
    assert client.get("/api/health-classes").json()["scheme_id"] == active.id


def test_map_tiles_from_settings(client, user):
    from app.services.sessions import create_session_token

    assert client.get("/api/map-tiles").status_code == 401
    r = client.get("/api/map-tiles", headers={"Authorization": "Bearer " + create_session_token(user)})
    assert r.status_code == 200
    body = r.json()
    assert body["default"]["url"].startswith("https://server.arcgisonline.com/")
    assert body["osm"]["attribution"] == "© OpenStreetMap contributors"


def test_api_never_imports_cli():
    from pathlib import Path

    api = Path(__file__).parent.parent / "app" / "api"
    starts = ("from app.cli", "import app.cli")
    bad = [
        p.name
        for p in api.glob("*.py")
        if any(ln.strip().startswith(starts) for ln in p.read_text(encoding="utf-8").splitlines())
    ]
    assert bad == []


def test_map_tiles_default_from_appsettings(client, db, user):
    from app.models import AppSetting
    from app.services.appsettings import DEFAULTS
    from app.services.sessions import create_session_token

    db.execute(AppSetting.__table__.delete().where(AppSetting.key == "map_tile_url"))
    r = client.get("/api/map-tiles", headers={"Authorization": "Bearer " + create_session_token(user)})
    assert r.status_code == 200 and r.json() == DEFAULTS["map_tile_url"]
