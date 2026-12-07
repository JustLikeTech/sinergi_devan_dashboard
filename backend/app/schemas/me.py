"""Skema /api/me."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class ProfileIn(BaseModel):
    full_name: str | None = Field(default=None, min_length=1, max_length=100)
    username: str | None = None
    nickname: str | None = Field(default=None, max_length=50)
    domicile: str | None = Field(default=None, max_length=100)
    bio: str | None = Field(default=None, max_length=160)
    user_type: Literal["petani", "kelompok_tani", "mitra_industri"] | None = None
    company_name: str | None = Field(default=None, max_length=150)
    ui_mode: Literal["amateur", "professional"] | None = None


class ContactIn(BaseModel):
    phone: str | None = None
    email: str | None = None


class ContactVerifyIn(ContactIn):
    code: str


class PasswordIn(BaseModel):
    current_password: str
    new_password: str


class PreferencesIn(BaseModel):
    text_scale: Literal[100, 112, 125, 150]
    high_contrast: bool
    cursor: Literal["normal", "large", "xlarge"]
    reduce_motion: bool
