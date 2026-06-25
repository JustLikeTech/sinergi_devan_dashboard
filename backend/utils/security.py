"""
utils/security.py — Password hashing & JWT token management

- hash_password / verify_password: bcrypt langsung (tanpa passlib)
- create_access_token / decode_access_token: JWT via python-jose

SECRET_KEY: Untuk development lokal, hardcoded di sini.
Di production, pindahkan ke environment variable.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import bcrypt
from jose import JWTError, jwt

# ---- Konfigurasi ----
SECRET_KEY = "sawah-monitoring-dev-secret-key-ganti-di-production"
ALGORITHM = "HS256"
ACCESS_TOKEN_EXPIRE_HOURS = 24


# ---- Password hashing (bcrypt langsung, tanpa passlib) ----

def hash_password(plain: str) -> str:
    """Hash plaintext password menggunakan bcrypt."""
    salt = bcrypt.gensalt()
    hashed = bcrypt.hashpw(plain.encode("utf-8"), salt)
    return hashed.decode("utf-8")


def verify_password(plain: str, hashed: str) -> bool:
    """Verifikasi plaintext password terhadap hash bcrypt."""
    return bcrypt.checkpw(plain.encode("utf-8"), hashed.encode("utf-8"))


# ---- JWT ----

def create_access_token(data: dict, expires_delta: timedelta | None = None) -> str:
    """
    Buat JWT access token.

    Args:
        data: payload (minimal {"sub": username})
        expires_delta: durasi token (default 24 jam)

    Returns:
        Encoded JWT string
    """
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + (
        expires_delta or timedelta(hours=ACCESS_TOKEN_EXPIRE_HOURS)
    )
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> dict | None:
    """
    Decode dan verifikasi JWT token.

    Returns:
        Payload dict jika valid, None jika expired/invalid.
    """
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except JWTError:
        return None