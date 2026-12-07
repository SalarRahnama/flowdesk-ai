"""Compare populated support data across the CP02-C and CP02-E schema boundaries."""

import hashlib
import json
import os
import sys

from sqlalchemy import select, text

from flowdesk import identity_schema, support_schema
from flowdesk.migrate import (
    INTAKE_REVISION,
    QUALIFIED_SUPPORT_REVISION,
    REVISION,
    SUPPORT_REVISION,
    owner_engine,
)

mode = sys.argv[1]
expected = {
    "before": SUPPORT_REVISION,
    "after": REVISION,
    "intake": INTAKE_REVISION,
    "qualified": REVISION,
    "cp02e": QUALIFIED_SUPPORT_REVISION,
}[mode]
assert os.environ.get("FLOWDESK_AUTH_MODE") == "test"
with owner_engine().begin() as conn:
    conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
    assert conn.scalar(text("SELECT version_num FROM flowdesk_meta.alembic_version")) == expected
    counts = {}
    digest = hashlib.sha256()
    for metadata in (identity_schema.metadata, support_schema.metadata):
        for table in sorted(metadata.tables.values(), key=lambda item: item.fullname):
            keys = ", ".join(column.name for column in table.primary_key.columns)
            projection = (
                "to_jsonb(t)-'knowledge_profile'"
                if table.name == "organizations"
                else "to_jsonb(t)"
            )
            rows = (
                conn.execute(text(f"SELECT {projection} FROM {table.fullname} t ORDER BY {keys}"))
                if mode in {"intake", "qualified", "cp02e"}
                else conn.execute(select(table).order_by(*table.primary_key.columns))
            ).all()
            assert rows, f"Expected populated table {table.name}"
            counts[table.name] = len(rows)
            digest.update(
                json.dumps(
                    [table.name, [list(row) for row in rows]], default=str, sort_keys=True
                ).encode()
            )
    if mode == "after":
        for schema, table, changed in (
            ("flowdesk_identity_data", "organizations", "intake_enabled"),
            ("flowdesk_identity_data", "organization_memberships", "NOT support_enabled"),
            ("flowdesk_support", "ticket_messages", "claimed_contact IS NOT NULL"),
        ):
            assert conn.scalar(text(f"SELECT count(*) FROM {schema}.{table} WHERE {changed}")) == 0
    elif mode in {"intake", "qualified", "cp02e"}:
        if mode == "qualified":
            assert (
                conn.scalar(
                    text("""SELECT count(*) FROM flowdesk_identity_data.organizations
                WHERE knowledge_profile<>'offline-sha256-unit-v1'""")
                )
                == 0
            )
        assert (
            conn.scalar(
                text(
                    "SELECT count(*) FROM flowdesk_support.ticket_messages "
                    "WHERE claimed_contact IS NOT NULL"
                )
            )
            > 0
        )
print(json.dumps({"counts": counts, "snapshot": digest.hexdigest()}, sort_keys=True))
