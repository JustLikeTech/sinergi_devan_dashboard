"""Shared fixtures. The test schema is built by `alembic upgrade head` on sawahku_test."""

import argparse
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

os.environ["ENV"] = "test"  # overrides ENV=dev from .env: turns the rate limiter off

import pytest  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.config import get_settings  # noqa: E402


@pytest.fixture(scope="session")
def alembic_cfg():
    from alembic.config import Config

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.cmd_opts = argparse.Namespace(x=["db=test"])  # env.py -> OWNER_TEST_DATABASE_URL
    return cfg


@pytest.fixture(scope="session")
def pg_engine(alembic_cfg):
    url = get_settings().owner_test_database_url
    if not url:
        pytest.skip("OWNER_TEST_DATABASE_URL not set: PostgreSQL model tests need sawahku_test")
    from alembic import command

    command.upgrade(alembic_cfg, "head")
    engine = create_engine(url)
    yield engine
    engine.dispose()
    command.downgrade(alembic_cfg, "base")


@pytest.fixture(scope="session")
def app_engine(pg_engine):
    """Engine as the runtime role sawahku_app: API tests must not run with owner powers."""
    url = get_settings().test_database_url
    if not url:
        pytest.skip("TEST_DATABASE_URL (sawahku_app) not set")
    engine = create_engine(url)
    yield engine
    engine.dispose()


@pytest.fixture
def db(app_engine):
    conn = app_engine.connect()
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


@pytest.fixture
def client(db, tmp_path, monkeypatch):
    """TestClient on app.main, sharing the savepoint session; seeded; uploads in tmp_path."""
    from fastapi.testclient import TestClient

    from app import cli
    from app.db import get_db
    from app.main import app as api

    monkeypatch.setattr(cli, "_sha256", lambda path: None)  # skip hashing 400 MB of checkpoints
    cli.seed(db)
    monkeypatch.setattr(get_settings(), "upload_dir", tmp_path)
    api.dependency_overrides[get_db] = lambda: db
    try:
        yield TestClient(api)
    finally:
        api.dependency_overrides.clear()


@pytest.fixture
def rate_limit_on():
    """Enable the rate limiter for one test; counters are cleared before and after."""
    from app.services.ratelimit import limiter

    limiter.reset()
    limiter.enabled = True
    try:
        yield limiter
    finally:
        limiter.enabled = False
        limiter.reset()
