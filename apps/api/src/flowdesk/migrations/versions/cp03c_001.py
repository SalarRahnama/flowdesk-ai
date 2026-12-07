"""Separate canonical source chunks from a second embedding space."""

from importlib import import_module
from pathlib import Path

from alembic import op

revision = "cp03c_001"
down_revision = "cp03b_001"
branch_labels = None
depends_on = None


def upgrade():
    op.get_bind().exec_driver_sql(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade():
    conn = op.get_bind()
    conn.exec_driver_sql(
        "LOCK TABLE flowdesk_knowledge.knowledge_documents IN ACCESS EXCLUSIVE MODE"
    )
    if conn.exec_driver_sql(
        "SELECT EXISTS (SELECT FROM flowdesk_knowledge.knowledge_documents)"
    ).scalar():
        raise RuntimeError("refusing to downgrade populated retrieval data")
    conn.exec_driver_sql(
        "REVOKE SELECT (org_id,id,status,support_enabled) "
        "ON flowdesk_identity_data.organization_memberships FROM flowdesk_knowledge_http"
    )
    conn.exec_driver_sql(
        "DROP POLICY retrieval_members ON flowdesk_identity_data.organization_memberships"
    )
    conn.exec_driver_sql(
        "REVOKE USAGE ON SCHEMA flowdesk_identity_data FROM flowdesk_knowledge_http"
    )
    conn.exec_driver_sql("REVOKE USAGE ON SCHEMA extensions FROM flowdesk_knowledge_http")
    conn.exec_driver_sql(
        "ALTER TABLE flowdesk_identity_data.organizations DROP COLUMN knowledge_profile"
    )
    prior = import_module("flowdesk.migrations.versions.cp03b_001")
    prior.downgrade()
    prior.upgrade()
