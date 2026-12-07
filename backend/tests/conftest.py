"""Shared fixtures. Schema comes from Base.metadata.create_all until M1.3 switches to Alembic."""

import os
from datetime import datetime, timezone

from dotenv import dotenv_values

from app.config import BACKEND_DIR

# A clean CI checkout has no backend/.env: give Settings dummy values so the app imports.
# Only fill a key that neither the environment nor .env sets, so local .env values still win.
_env_file = dotenv_values(BACKEND_DIR / ".env")
for _key, _value in {
    "JWT_SECRET": "test-jwt-secret",
    "OTP_HMAC_KEY": "test-otp-hmac-key",
    "DATABASE_URL": "postgresql+psycopg://unset@localhost:5432/unset",
}.items():
    if not _env_file.get(_key):
        os.environ.setdefault(_key, _value)

import pytest  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import get_settings  # noqa: E402


@pytest.fixture(scope="session")
def pg_engine():
    url = get_settings().owner_test_database_url
    if not url:
        pytest.skip("OWNER_TEST_DATABASE_URL not set: PostgreSQL model tests need sawahku_test")
    from app.db import Base
    import app.models  # noqa: F401  registers every table on Base.metadata

    engine = create_engine(url)
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def db(pg_engine):
    conn = pg_engine.connect()
    outer = conn.begin()
    session = Session(bind=conn, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        outer.rollback()
        conn.close()


@pytest.fixture
def user(db):
    from app.models import User

    u = User(username="budi", full_name="Budi", password_hash="x", user_type="petani",
             status="active", age_confirmed_at=datetime.now(timezone.utc))
    db.add(u)
    db.flush()
    return u


@pytest.fixture
def scheme(db):
    from app.models import HealthClassScheme

    s = HealthClassScheme(code="test5", name="Test 5-class", is_active=False)
    db.add(s)
    db.flush()
    return s
