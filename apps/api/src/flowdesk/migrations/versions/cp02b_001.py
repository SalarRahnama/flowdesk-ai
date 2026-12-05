"""Add the eight CP02-B tenant-owned support and commerce tables."""

from pathlib import Path

import sqlalchemy as sa
from alembic import op

from flowdesk.support_schema import metadata

revision = "cp02b_001"
down_revision = "cp02a_001"
branch_labels = None
depends_on = None


def upgrade():
    conn = op.get_bind()
    conn.exec_driver_sql("CREATE SCHEMA flowdesk_support")
    metadata.create_all(conn, checkfirst=False)
    for table in metadata.sorted_tables:
        # These identifiers come exclusively from versioned SQLAlchemy metadata.
        qualified = conn.dialect.identifier_preparer.format_table(table)
        conn.exec_driver_sql(f"ALTER TABLE {qualified} ENABLE ROW LEVEL SECURITY")
        conn.exec_driver_sql(f"ALTER TABLE {qualified} FORCE ROW LEVEL SECURITY")
        conn.exec_driver_sql(
            f"CREATE POLICY operator_maintenance ON {qualified} FOR ALL "
            "TO flowdesk_schema_owner USING (true) WITH CHECK (true)"
        )
        conn.exec_driver_sql(
            f"CREATE POLICY runtime_tenant ON {qualified} FOR ALL TO flowdesk_runtime "
            "USING (org_id = flowdesk_api.bound_org()) "
            "WITH CHECK (org_id = flowdesk_api.bound_org())"
        )
    conn.exec_driver_sql(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade():
    conn = op.get_bind()
    for table in metadata.sorted_tables:
        if conn.scalar(sa.select(sa.exists().where(table.c.id.is_not(None)))):
            raise RuntimeError("refusing to downgrade database containing support data")
    conn.exec_driver_sql(
        "DROP TRIGGER support_org_status_lock ON flowdesk_identity_data.organizations"
    )
    metadata.drop_all(conn, checkfirst=False)
    conn.exec_driver_sql("DROP FUNCTION flowdesk_support.serialize_org_status()")
    conn.exec_driver_sql("DROP FUNCTION flowdesk_support.require_ticket_event()")
    conn.exec_driver_sql("DROP FUNCTION flowdesk_support.check_event_revision()")
    conn.exec_driver_sql("DROP FUNCTION flowdesk_support.lock_actor(bytea, uuid, text)")
    conn.exec_driver_sql("DROP SCHEMA flowdesk_support")
