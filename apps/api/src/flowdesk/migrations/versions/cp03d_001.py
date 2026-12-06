"""Expose bounded administrator workspace projections over the existing inventory."""

from pathlib import Path

from alembic import op

revision = "cp03d_001"
down_revision = "cp03c_001"
branch_labels = None
depends_on = None


def upgrade():
    op.get_bind().exec_driver_sql(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade():
    op.execute(
        "DROP FUNCTION flowdesk_knowledge.workspace_inventory"
        "(bytea,text,text,uuid,uuid,uuid,integer)"
    )
