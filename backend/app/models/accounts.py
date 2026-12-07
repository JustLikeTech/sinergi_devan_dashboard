"""Accounts and governance tables (BSD 2.1)."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (BigInteger, Boolean, CHAR, CheckConstraint, ForeignKey, Index,
                        SmallInteger, func, text)
from sqlalchemy.dialects.postgresql import CITEXT, INET, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, IdPk, Timestamps, enum_check


class User(IdPk, Timestamps, Base):
    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("username ~ '^[a-z0-9._]{3,20}$'", name="users_username_check"),
        CheckConstraint(r"phone ~ '^\+62[0-9]{8,13}$'", name="users_phone_check"),
        CheckConstraint("char_length(bio) <= 160", name="users_bio_check"),
        enum_check("users", "user_type", "petani", "kelompok_tani", "mitra_industri"),
        enum_check("users", "role", "user", "admin"),
        enum_check("users", "ui_mode", "amateur", "professional"),
        enum_check("users", "status", "pending", "active", "suspended"),
        CheckConstraint("user_type <> 'mitra_industri' OR (company_name IS NOT NULL "
                        "AND email IS NOT NULL AND phone IS NOT NULL)", name="users_mitra_contact"),
    )

    username: Mapped[str] = mapped_column(unique=True)
    email: Mapped[str | None] = mapped_column(CITEXT, unique=True)
    email_verified_at: Mapped[datetime | None]
    phone: Mapped[str | None] = mapped_column(unique=True)
    phone_verified_at: Mapped[datetime | None]
    password_hash: Mapped[str]
    password_changed_at: Mapped[datetime] = mapped_column(server_default=func.now())
    full_name: Mapped[str]
    nickname: Mapped[str | None]
    domicile: Mapped[str | None]
    bio: Mapped[str | None]
    avatar_path: Mapped[str | None]
    user_type: Mapped[str] = mapped_column(server_default="petani")
    company_name: Mapped[str | None]
    role: Mapped[str] = mapped_column(server_default="user")
    ui_mode: Mapped[str] = mapped_column(server_default="amateur")
    preferences: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    age_confirmed_at: Mapped[datetime]
    status: Mapped[str] = mapped_column(server_default="pending")
    last_login_at: Mapped[datetime | None]
    deleted_at: Mapped[datetime | None]

    fields: Mapped[list["Field"]] = relationship(back_populates="owner")  # noqa: F821


class Consent(IdPk, Timestamps, Base):
    __tablename__ = "consents"
    __table_args__ = (enum_check("consents", "kind", "privacy_notice", "terms_of_use"),)

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str]
    document_version: Mapped[str]
    accepted_at: Mapped[datetime] = mapped_column(server_default=func.now())
    ip: Mapped[str | None] = mapped_column(INET)


class CookieConsent(IdPk, Base):
    __tablename__ = "cookie_consents"
    __table_args__ = (
        enum_check("cookie_consents", "choice", "accept_all", "reject_non_essential", "custom"),
        CheckConstraint("user_id IS NOT NULL OR anon_id IS NOT NULL", name="cookie_consent_owner"),
    )

    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    anon_id: Mapped[uuid.UUID | None] = mapped_column(UUID)
    functional: Mapped[bool]
    analytics: Mapped[bool]
    marketing: Mapped[bool]
    choice: Mapped[str]
    policy_version: Mapped[str]
    ip: Mapped[str | None] = mapped_column(INET)
    user_agent: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class AuthCode(IdPk, Base):
    __tablename__ = "auth_codes"
    __table_args__ = (
        enum_check("auth_codes", "purpose", "login", "verify_phone", "verify_email",
                   "password_reset", "change_contact"),
        enum_check("auth_codes", "channel", "whatsapp", "email", "email_link", "admin"),
        Index("idx_auth_codes_user_recent", "user_id", text("created_at DESC")),
    )

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    purpose: Mapped[str]
    channel: Mapped[str]
    destination_masked: Mapped[str]
    code_hash: Mapped[str]
    expires_at: Mapped[datetime]
    attempts: Mapped[int] = mapped_column(SmallInteger, server_default="0")
    max_attempts: Mapped[int] = mapped_column(SmallInteger, server_default="5")
    consumed_at: Mapped[datetime | None]
    created_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    ip: Mapped[str | None] = mapped_column(INET)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class TrustedDevice(IdPk, Base):
    __tablename__ = "trusted_devices"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    token_hash: Mapped[str] = mapped_column(CHAR(64), unique=True)
    user_agent: Mapped[str | None]
    ip: Mapped[str | None] = mapped_column(INET)
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    last_used_at: Mapped[datetime | None]
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]


class AuditLog(IdPk, Base):
    __tablename__ = "audit_logs"

    actor_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), index=True)
    action: Mapped[str] = mapped_column(index=True)
    entity: Mapped[str | None]
    entity_id: Mapped[int | None] = mapped_column(BigInteger)
    details: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    ip: Mapped[str | None] = mapped_column(INET)
    request_id: Mapped[str | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now(), index=True)


class Notification(IdPk, Base):
    __tablename__ = "notifications"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str]
    title: Mapped[str]
    body: Mapped[str | None]
    link: Mapped[str | None]
    read_at: Mapped[datetime | None]
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())


class FarmerGroup(IdPk, Timestamps, Base):
    __tablename__ = "farmer_groups"

    name: Mapped[str]
    regency: Mapped[str | None]
    village: Mapped[str | None]
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)


class FarmerGroupMember(Timestamps, Base):
    __tablename__ = "farmer_group_members"
    __table_args__ = (enum_check("farmer_group_members", "group_role", "leader", "member"),)

    group_id: Mapped[int] = mapped_column(ForeignKey("farmer_groups.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), primary_key=True, index=True)
    group_role: Mapped[str] = mapped_column(server_default="member")
    joined_at: Mapped[datetime] = mapped_column(server_default=func.now())
