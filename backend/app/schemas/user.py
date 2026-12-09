"""
app/schemas/user.py — Pydantic models untuk request & response auth

Dipakai oleh app/api/auth.py untuk validasi input dan format output.
"""

from __future__ import annotations  # Python 3.14 annotation safety

from datetime import datetime
from typing import Literal

from pydantic import AliasChoices, BaseModel, Field

# ---- Request models ----


class RegisterIn(BaseModel):
    """Body untuk POST /api/auth/register; isi dicek di route agar tiap masalah punya kode sendiri.
    Kolom lain (mis. role) diabaikan."""

    user_type: Literal["petani", "kelompok_tani", "mitra_industri"]
    password: str
    full_name: str = Field(min_length=1, max_length=100)
    age_confirmed: bool | None = False
    username: str | None = None
    email: str | None = None
    phone: str | None = None
    company_name: str | None = Field(default=None, max_length=150)


class UserLogin(BaseModel):
    """Body untuk POST /api/auth/login; `username` masih diterima untuk frontend lama."""

    identifier: str = Field(validation_alias=AliasChoices("identifier", "username"))
    password: str
    remember: bool = False  # shortcut: accepted but not used yet; cookie lifetime is always jwt_ttl_hours


class LoginVerifyIn(BaseModel):
    code: str
    trust_device: bool = False


class CodeIn(BaseModel):
    code: str


class ForgotIn(BaseModel):
    identifier: str
    channel: Literal["whatsapp", "email"] | None = None


class ResetIn(BaseModel):
    identifier: str
    new_password: str
    code: str | None = None
    token: str | None = None


class ResendIn(BaseModel):
    channel: Literal["whatsapp", "email"]


# ---- Response models ----


class UserOut(BaseModel):
    """User data yang aman untuk dikembalikan (tanpa password)"""

    id: int
    username: str
    email: str | None
    full_name: str | None
    role: str
    user_type: str
    status: str
    created_at: datetime

    model_config = {"from_attributes": True}


class TokenResponse(BaseModel):
    """Response setelah login berhasil"""

    access_token: str
    token_type: str = "bearer"
    user: UserOut
