"""Admin-editable settings (app_settings table), with a fallback when the row is missing."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AppSetting


def get_setting(db: Session, key: str, default: Any = None) -> Any:
    value = db.scalar(select(AppSetting.value).where(AppSetting.key == key))
    return default if value is None else value
