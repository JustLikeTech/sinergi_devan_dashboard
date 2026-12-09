"""Pembatas laju per IP klien; mati saat ENV=test kecuali tes menyalakannya."""

from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import get_settings


def user_key(request) -> str:
    """Per-user bucket for authenticated routes (set by get_current_user, which runs before the limit check)."""
    uid = getattr(request.state, "user_id", None)
    return f"user:{uid}" if uid else get_remote_address(request)


limiter = Limiter(key_func=get_remote_address, enabled=get_settings().env != "test")
