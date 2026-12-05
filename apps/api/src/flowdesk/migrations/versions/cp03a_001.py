"""Install the CP03-A knowledge and durable scheduling boundary."""

from pathlib import Path

from alembic import op

revision = "cp03a_001"
down_revision = "cp02e_001"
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
        raise RuntimeError("refusing to downgrade populated knowledge data")
    conn.exec_driver_sql("DROP SCHEMA flowdesk_knowledge CASCADE")
    conn.exec_driver_sql(
        "REVOKE EXECUTE ON FUNCTION flowdesk_api.bound_org() FROM flowdesk_job_writer"
    )
    conn.exec_driver_sql("REVOKE USAGE ON SCHEMA flowdesk_api FROM flowdesk_job_writer")
    conn.exec_driver_sql("REVOKE USAGE ON SCHEMA extensions FROM flowdesk_job_writer")
