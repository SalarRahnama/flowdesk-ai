"""Create the four identity entities and their narrow database privileges."""

from pathlib import Path

import sqlalchemy as sa
from alembic import op

from flowdesk.identity_schema import metadata

revision = "cp02a_001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    conn.exec_driver_sql("CREATE SCHEMA flowdesk_identity_data")
    conn.exec_driver_sql("CREATE SCHEMA flowdesk_api")
    metadata.create_all(conn, checkfirst=False)
    conn.exec_driver_sql(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade():
    conn = op.get_bind()
    for table in metadata.sorted_tables:
        if conn.scalar(sa.select(sa.exists().where(table.c.id.is_not(None)))):
            raise RuntimeError("refusing to downgrade database containing identity data")
    conn.exec_driver_sql("DROP SCHEMA flowdesk_api CASCADE")
    metadata.drop_all(conn, checkfirst=False)
    conn.exec_driver_sql("DROP SCHEMA flowdesk_identity_data")
    conn.exec_driver_sql("REVOKE USAGE ON SCHEMA flowdesk_meta FROM flowdesk_identity")
