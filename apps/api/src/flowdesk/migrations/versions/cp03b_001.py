"""Extend the existing four knowledge relations in place."""

from importlib import import_module
from pathlib import Path

from alembic import op

revision = "cp03b_001"
down_revision = "cp03a_001"
branch_labels = None
depends_on = None


def upgrade():
    op.get_bind().exec_driver_sql(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade():
    # Reinstall the exact prior definitions only on an empty, disposable knowledge schema.
    prior = import_module("flowdesk.migrations.versions.cp03a_001")
    prior.downgrade()
    conn = op.get_bind()
    conn.exec_driver_sql(
        "REVOKE EXECUTE ON FUNCTION flowdesk_api.bound_org() FROM flowdesk_knowledge_http"
    )
    conn.exec_driver_sql("SET LOCAL ROLE flowdesk_identity")
    conn.exec_driver_sql(
        "REVOKE EXECUTE ON FUNCTION flowdesk_api.staff_orgs(bytea,text), "
        "flowdesk_support.lock_actor(bytea,uuid,text) "
        "FROM flowdesk_knowledge_http"
    )
    conn.exec_driver_sql("SET LOCAL ROLE flowdesk_schema_owner")
    conn.exec_driver_sql(
        "REVOKE USAGE ON SCHEMA flowdesk_api,flowdesk_support FROM flowdesk_knowledge_http"
    )
    conn.exec_driver_sql(
        "REVOKE SELECT (id,status) ON flowdesk_identity_data.organizations FROM flowdesk_job_writer"
    )
    conn.exec_driver_sql("REVOKE USAGE ON SCHEMA flowdesk_identity_data FROM flowdesk_job_writer")
    prior.upgrade()
