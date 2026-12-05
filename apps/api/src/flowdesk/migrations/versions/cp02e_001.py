"""Enforce creation history and late identity checks at the database boundary."""

from pathlib import Path

from alembic import op

revision = "cp02e_001"
down_revision = "cp02c_001"
branch_labels = None
depends_on = None


def upgrade():
    op.get_bind().exec_driver_sql(Path(__file__).with_suffix(".sql").read_text(encoding="utf-8"))


def downgrade():
    op.get_bind().exec_driver_sql(
        Path(__file__).with_suffix(".down.sql").read_text(encoding="utf-8")
    )
