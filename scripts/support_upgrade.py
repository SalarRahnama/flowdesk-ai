"""Assert population and compare full CP02-A identity snapshots across upgrade."""

import hashlib
import json
import secrets
import sys
from uuid import uuid4

import psycopg
from sqlalchemy import text

from flowdesk.migrate import IDENTITY_REVISION, REVISION, owner_engine
from flowdesk.settings import Settings
from flowdesk.staff_security import verify_password

action = sys.argv[1]
if action not in {"create", "compare"}:
    raise ValueError("unexpected snapshot operation")
expected = IDENTITY_REVISION if action == "create" else REVISION
with owner_engine().begin() as conn:
    conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
    assert conn.scalar(text("SELECT version_num FROM flowdesk_meta.alembic_version")) == expected

if action == "create":
    with psycopg.connect(**Settings.from_env().db_options()) as conn:
        user, verifier = conn.execute(
            "SELECT * FROM flowdesk_api.login_verifier(%s)", ("admin-a@flowdesk.test",)
        ).fetchone()
        assert verify_password(verifier, sys.stdin.readline().rstrip("\r\n"))
        assert conn.execute(
            "SELECT flowdesk_api.issue_session(%s,%s,NULL,%s,%s,NULL,1800,43200)",
            (user, verifier, uuid4(), hashlib.sha256(secrets.token_bytes(32)).digest()),
        ).fetchone() == (True,)

with owner_engine().begin() as conn:
    conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
    identities = []
    counts = {}
    for table in ("organizations", "users", "organization_memberships", "sessions"):
        rows = (
            conn.execute(
                text(
                    f"SELECT (to_jsonb(t) - 'intake_enabled' - 'support_enabled' "
                    f"- 'knowledge_profile')::text "
                    f"FROM flowdesk_identity_data.{table} AS t ORDER BY 1"
                )
            )
            .scalars()
            .all()
        )
        counts[table] = len(rows)
        identities.append(rows)
    if action == "compare":
        assert (
            conn.scalar(
                text("""SELECT count(*) FROM flowdesk_identity_data.organizations
            WHERE knowledge_profile<>'offline-sha256-unit-v1'""")
            )
            == 0
        )
    assert counts == {"organizations": 2, "users": 7, "organization_memberships": 8, "sessions": 1}
    fingerprint = hashlib.sha256(json.dumps(identities).encode()).hexdigest()
    print(json.dumps({"counts": counts, "snapshot": fingerprint}, sort_keys=True))
