"""Pembatas laju per IP klien; mati saat ENV=test kecuali tes menyalakannya."""

from slowapi import Limiter
from slowapi.util import get_remote_address

from app.config import get_settings

limiter = Limiter(key_func=get_remote_address, enabled=get_settings().env != "test")
