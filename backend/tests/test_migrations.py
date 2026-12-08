"""Alembic migration 0001: round trip, app-role grants, dashboard views, model parity."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal

import psycopg
import pytest
from alembic import command
from sqlalchemy import create_engine, text
from sqlalchemy.exc import ProgrammingError

from app.config import get_settings
from app.models import AppSetting, Field, Image, NdviAnalysis


def _analysis(db, user, scheme, field, image, status, finished_at=None, **kw):
    a = NdviAnalysis(requested_by=user.id, field_id=field.id, image_id=image.id,
                     ndvi_source="real_multispectral", scheme_id=scheme.id, status=status,
                     finished_at=finished_at, **kw)
    db.add(a)
    db.flush()
    return a


@pytest.fixture
def field_with_image(db, user):
    f = Field(owner_id=user.id, name="Lahan A", manual_area_ha=2)
    db.add(f)
    db.flush()
    img = Image(uploader_id=user.id, field_id=f.id, storage_path="u/1.jpg",
                original_filename="1.jpg", mime_type="image/jpeg", size_bytes=10,
                sha256="a" * 64, metadata_status="complete")
    db.add(img)
    db.flush()
    return f, img


def test_v_field_latest_picks_latest_completed(db, user, scheme, field_with_image):
    f, img = field_with_image
    t = datetime(2026, 12, 1, tzinfo=timezone.utc)
    _analysis(db, user, scheme, f, img, "completed", t, ndvi_mean=0.5)
    newer = _analysis(db, user, scheme, f, img, "completed_pct_only", t + timedelta(days=1),
                      ndvi_mean=0.7)
    _analysis(db, user, scheme, f, img, "queued")
    f.latest_analysis_id = newer.id
    db.flush()
    rows = db.execute(text("SELECT analysis_id, ndvi_mean, photo_date FROM v_field_latest "
                           "WHERE field_id = :f"), {"f": f.id}).all()
    assert len(rows) == 1
    assert rows[0].analysis_id == newer.id
    assert float(rows[0].ndvi_mean) == 0.7
    assert rows[0].photo_date == t + timedelta(days=1)  # image has no captured_at
    assert db.execute(text("SELECT count(*) FROM v_field_timeseries WHERE field_id = :f"),
                      {"f": f.id}).scalar() == 2


def test_view_latest_follows_latest_analysis_id(db, user, scheme, field_with_image):
    f, img = field_with_image
    t = datetime(2026, 12, 1, tzinfo=timezone.utc)
    older_finish = _analysis(db, user, scheme, f, img, "completed", t)
    _analysis(db, user, scheme, f, img, "completed", t + timedelta(days=1))
    f.latest_analysis_id = older_finish.id  # the pointer wins over finished_at
    db.flush()
    row = db.execute(text("SELECT analysis_id FROM v_field_latest WHERE field_id = :f"),
                     {"f": f.id}).one()
    assert row.analysis_id == older_finish.id


def test_view_latest_has_ndvi_std(db, user, scheme, field_with_image):
    f, img = field_with_image
    a = _analysis(db, user, scheme, f, img, "completed", datetime.now(timezone.utc), ndvi_std=0.1234)
    f.latest_analysis_id = a.id
    db.flush()
    row = db.execute(text("SELECT ndvi_std FROM v_field_latest WHERE field_id = :f"),
                     {"f": f.id}).one()
    assert row.ndvi_std == Decimal("0.1234")


def test_v_user_overview_flags_by_alert_rule(db, user, scheme, field_with_image):
    f, img = field_with_image
    a = _analysis(db, user, scheme, f, img, "completed", datetime.now(timezone.utc),
                  damaged_pct=30, damaged_ha=0.6)
    f.latest_analysis_id = a.id
    db.flush()
    q = text("SELECT * FROM v_user_overview WHERE user_id = :u")
    row = db.execute(q, {"u": user.id}).one()
    assert (row.field_count, float(row.total_ha), float(row.damaged_ha)) == (1, 2.0, 0.6)
    assert row.fields_flagged == 1  # 30 % > default 20 %
    db.add(AppSetting(key="dashboard_alert_rules", value={"damaged_pct_above": 40}))
    db.flush()
    assert db.execute(q, {"u": user.id}).one().fields_flagged == 0


def test_overview_counts_leaf_fields_once(db, user, scheme, field_with_image):
    lahan, img = field_with_image  # manual_area_ha 2
    petak = Field(owner_id=user.id, parent_field_id=lahan.id, name="Petak 1", manual_area_ha=0.5)
    db.add(petak)
    db.flush()
    t = datetime.now(timezone.utc)
    lahan.latest_analysis_id = _analysis(db, user, scheme, lahan, img, "completed", t,
                                         damaged_pct=50, damaged_ha=1.0).id
    petak.latest_analysis_id = _analysis(db, user, scheme, petak, img, "completed", t,
                                         damaged_pct=40, damaged_ha=0.2).id
    db.flush()
    row = db.execute(text("SELECT * FROM v_user_overview WHERE user_id = :u"),
                     {"u": user.id}).one()
    assert (float(row.total_ha), float(row.damaged_ha), row.fields_flagged) == (0.5, 0.2, 1)
    assert (row.field_count, row.lahan_count) == (2, 1)


def test_app_role_cannot_update_audit_logs(pg_engine):
    url = get_settings().test_database_url
    if not url:
        pytest.skip("TEST_DATABASE_URL (sawahku_app) not set")
    engine = create_engine(url)
    try:
        with engine.connect() as conn, conn.begin():
            conn.execute(text("INSERT INTO audit_logs (action) VALUES ('test')"))
            conn.execute(text("SELECT count(*) FROM spatial_ref_sys"))
            conn.execute(text("SELECT * FROM v_user_overview"))
            for sql in ("UPDATE audit_logs SET action = 'x'", "DELETE FROM audit_logs"):
                with pytest.raises(ProgrammingError) as exc, conn.begin_nested():
                    conn.execute(text(sql))
                assert isinstance(exc.value.orig, psycopg.errors.InsufficientPrivilege)
            conn.rollback()
    finally:
        engine.dispose()


def test_models_match_migration(pg_engine, alembic_cfg):
    command.check(alembic_cfg)  # raises AutogenerateDiffsDetected on any diff


# Ends at head again, so later tests still find the session schema.
def test_upgrade_downgrade_upgrade(pg_engine, alembic_cfg):
    command.downgrade(alembic_cfg, "base")
    try:
        with pg_engine.connect() as conn:
            assert conn.execute(text("SELECT to_regclass('users')")).scalar() is None
        command.upgrade(alembic_cfg, "head")
        command.downgrade(alembic_cfg, "base")
    finally:
        command.upgrade(alembic_cfg, "head")
    command.upgrade(alembic_cfg, "head")
    with pg_engine.connect() as conn:
        conn.execute(text("SELECT * FROM v_user_overview")).all()
        conn.execute(text("SELECT * FROM v_group_overview")).all()
