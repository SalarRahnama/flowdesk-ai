"""Compare only pre-CP02-C columns and verify new defaults on populated upgrades."""

import hashlib
import json
import os
import sys

from sqlalchemy import select, text

from flowdesk import identity_schema, support_schema
from flowdesk.migrate import REVISION, SUPPORT_REVISION, owner_engine

expected = {"before": SUPPORT_REVISION, "after": REVISION}[sys.argv[1]]
assert os.environ.get("FLOWDESK_AUTH_MODE") == "test"
with owner_engine().begin() as conn:
    conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
    assert conn.scalar(text("SELECT version_num FROM flowdesk_meta.alembic_version")) == expected
    counts = {}
    digest = hashlib.sha256()
    for metadata in (identity_schema.metadata, support_schema.metadata):
        for table in sorted(metadata.tables.values(), key=lambda item: item.fullname):
            rows = conn.execute(select(table).order_by(*table.primary_key.columns)).all()
            assert rows, f"Expected populated table {table.name}"
            counts[table.name] = len(rows)
            digest.update(
                json.dumps([table.name, [list(row) for row in rows]], default=str).encode()
            )
    if expected == REVISION:
        for schema, table, changed in (
            ("flowdesk_identity_data", "organizations", "intake_enabled"),
            ("flowdesk_identity_data", "organization_memberships", "NOT support_enabled"),
            ("flowdesk_support", "ticket_messages", "claimed_contact IS NOT NULL"),
        ):
            assert conn.scalar(text(f"SELECT count(*) FROM {schema}.{table} WHERE {changed}")) == 0
print(json.dumps({"counts": counts, "snapshot": digest.hexdigest()}, sort_keys=True))
