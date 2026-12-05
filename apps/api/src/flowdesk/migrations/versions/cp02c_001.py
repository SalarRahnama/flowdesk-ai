"""Add CP02-C authority, intake metadata and narrowly scoped writes."""

from pathlib import Path

from alembic import op

revision = "cp02c_001"
down_revision = "cp02b_001"
branch_labels = None
depends_on = None


def upgrade():
    op.get_bind().exec_driver_sql(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade():
    conn = op.get_bind()
    if conn.exec_driver_sql(
        """
        SELECT EXISTS (
          SELECT 1 FROM flowdesk_support.ticket_messages WHERE claimed_contact IS NOT NULL
        ) OR EXISTS (
          SELECT 1 FROM flowdesk_identity_data.organizations WHERE intake_enabled
        ) OR EXISTS (
          SELECT 1 FROM flowdesk_identity_data.organization_memberships WHERE NOT support_enabled
        )
        """
    ).scalar_one():
        raise RuntimeError("refusing to discard CP02-C intake records or permissions")
    conn.exec_driver_sql(Path(__file__).with_suffix(".down.sql").read_text(encoding="utf-8"))
