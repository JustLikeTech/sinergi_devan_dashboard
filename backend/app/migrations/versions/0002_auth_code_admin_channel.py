"""auth_codes.channel accepts 'admin' (admin-issued reset codes).

Revision ID: 0002
Revises: 0001
"""

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

NAME = "auth_codes_channel_check"


def upgrade() -> None:
    op.drop_constraint(NAME, "auth_codes", type_="check")
    op.create_check_constraint(NAME, "auth_codes", "channel IN ('whatsapp','email','email_link','admin')")


def downgrade() -> None:
    op.execute("DELETE FROM auth_codes WHERE channel = 'admin'")
    op.drop_constraint(NAME, "auth_codes", type_="check")
    op.create_check_constraint(NAME, "auth_codes", "channel IN ('whatsapp','email','email_link')")
