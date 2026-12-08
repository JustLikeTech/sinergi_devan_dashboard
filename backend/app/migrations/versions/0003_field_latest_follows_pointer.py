"""v_field_latest follows fields.latest_analysis_id and exposes ndvi_std.

Revision ID: 0003
Revises: 0002
"""
import importlib.util
from pathlib import Path

from alembic import op

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None

_DONE = "a.status IN ('completed', 'completed_pct_only')"
_PHOTO_DATE = "COALESCE(i.captured_at, o.captured_at, a.finished_at)"

VIEW_SQL = f"""
    CREATE OR REPLACE VIEW v_field_latest AS
    SELECT f.id AS field_id, f.owner_id, f.parent_field_id, f.farmer_group_id, f.name,
           COALESCE(f.manual_area_ha, f.area_ha_polygon) AS field_area_ha,
           NOT EXISTS (SELECT 1 FROM fields c
                       WHERE c.parent_field_id = f.id AND c.deleted_at IS NULL) AS is_leaf,
           a.id AS analysis_id, a.ndvi_source, a.ndvi_mean, a.class_breakdown,
           a.damaged_pct, a.damaged_ha, a.total_area_ha, a.area_source,
           {_PHOTO_DATE} AS photo_date, a.finished_at, a.ndvi_std
    FROM fields f
    LEFT JOIN ndvi_analyses a ON a.id = f.latest_analysis_id AND {_DONE}
    LEFT JOIN images i ON i.id = a.image_id
    LEFT JOIN orthomosaics o ON o.id = a.orthomosaic_id
    WHERE f.deleted_at IS NULL
"""


def upgrade() -> None:
    op.execute(VIEW_SQL)


def downgrade() -> None:
    spec = importlib.util.spec_from_file_location(
        "m0001", Path(__file__).with_name("0001_initial.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    for view in ("v_group_overview", "v_user_overview", "v_field_latest"):
        op.execute(f"DROP VIEW {view}")
    for sql in (m.VIEW_SQL[0], m.VIEW_SQL[2], m.VIEW_SQL[3]):
        op.execute(sql)
    op.execute(f"GRANT SELECT ON v_field_latest, v_user_overview, v_group_overview TO {m.APP_ROLE}")
