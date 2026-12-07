"""SQLAlchemy engine, session and declarative base shared by every model."""

from collections.abc import Iterator
from datetime import date, datetime

from sqlalchemy import (BigInteger, CheckConstraint, Date, Identity, Text, TIMESTAMP,
                        create_engine, func)
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    type_annotation_map = {str: Text, datetime: TIMESTAMP(timezone=True), date: Date}


class IdPk:
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)


class Timestamps:
    created_at: Mapped[datetime] = mapped_column(server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(server_default=func.now(), onupdate=func.now())


def enum_check(table: str, column: str, *values: str) -> CheckConstraint:
    """TEXT enum CHECK, named the way PostgreSQL names an inline column check."""
    allowed = ",".join(f"'{v}'" for v in values)
    return CheckConstraint(f"{column} IN ({allowed})", name=f"{table}_{column}_check")


engine = create_engine(get_settings().database_url, pool_pre_ping=True)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
