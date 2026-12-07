"""Application settings, loaded from environment variables / backend/.env."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=BACKEND_DIR / ".env", extra="ignore")

    database_url: str
    test_database_url: str | None = None
    owner_database_url: str | None = None
    owner_test_database_url: str | None = None
    jwt_secret: str
    jwt_ttl_hours: int = 8
    otp_hmac_key: str
    upload_dir: Path = BACKEND_DIR / "uploads"
    pix2pix_v4_checkpoint: Path = BACKEND_DIR / "checkpoints" / "pix2pix_v4.pth"
    pix2pix_v3_checkpoint: Path = BACKEND_DIR / "checkpoints" / "pix2pix_v3.pth"
    cyclegan_checkpoint: Path = BACKEND_DIR / "checkpoints" / "cyclegan.pth"
    max_upload_mb: int = 30
    max_geotiff_mb: int = 1024
    allowed_origins: list[str] = []
    smtp_host: str | None = None
    smtp_port: str | None = None
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None
    whatsapp_provider: Literal["console", "stub"] = "console"
    whatsapp_api_token: str | None = None
    whatsapp_sender_id: str | None = None
    otp_ttl_seconds: int = 300
    otp_resend_seconds: int = 60
    trusted_device_days: int = 30
    env: Literal["dev", "test", "prod"] = "dev"


@lru_cache
def get_settings() -> Settings:
    return Settings()
