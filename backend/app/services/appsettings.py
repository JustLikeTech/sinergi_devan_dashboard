"""Admin-editable settings (app_settings table), with a fallback when the row is missing."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AppSetting

DEFAULTS = {
    "max_upload_mb": 30,
    "max_batch_files": 50,
    "max_avatar_mb": 2,
    "default_tile_overlap_px": 32,
    "maintenance_message": None,
    "dashboard_alert_rules": {"damaged_pct_above": 20, "damaged_pct_increase": 10},
    "legal_versions": {"privacy_notice": "2026-12-07", "terms_of_use": "2026-12-07", "cookie_policy": "2026-12-07"},
    "otp": {"ttl_seconds": 300, "resend_seconds": 60, "max_sends_per_hour": 5},
    "trusted_device_days": 30,
    "lockout": {"max_failures": 5, "window_minutes": 15, "lock_minutes": 5},
    "map_tile_url": {
        "default": {
            "name": "Esri World Imagery",
            "maxZoom": 19,
            "url": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
            "attribution": "Tiles © Esri",
        },
        "osm": {
            "name": "OpenStreetMap",
            "maxZoom": 19,
            "url": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
            "attribution": "© OpenStreetMap contributors",
        },
    },
}


def get_setting(db: Session, key: str, default: Any = None) -> Any:
    value = db.scalar(select(AppSetting.value).where(AppSetting.key == key))
    return default if value is None else value
