"""
app/schemas/user.py — Pydantic models untuk request & response auth

Dipakai oleh app/api/auth.py untuk validasi input dan format output.
"""

from __future__ import annotations  # Python 3.14 annotation safety

from datetime import datetime
from pydantic import BaseModel, EmailStr, Field


# ---- Request models ----

class UserRegister(BaseModel):
    """Body untuk POST /api/auth/register"""
    username: str = Field(min_length=3, max_length=20, pattern=r"^[a-zA-Z0-9._]+$")
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)
    full_name: str | None = Field(default=None, max_length=100)
    role: str = Field(default="user", pattern=r"^(user|admin)$")


class UserLogin(BaseModel):
    """Body untuk POST /api/auth/login"""
    username: str
    password: str


# ---- Response models ----

class UserOut(BaseModel):
    """User data yang aman untuk dikembalikan (tanpa password)"""
    id: int
    username: str
    email: str | None
    full_name: str | None
    role: str
    created_at: datetime

    model_config = {"from_attributes": True}


class TokenResponse(BaseModel):
    """Response setelah login berhasil"""
    access_token: str
    token_type: str = "bearer"
    user: UserOut