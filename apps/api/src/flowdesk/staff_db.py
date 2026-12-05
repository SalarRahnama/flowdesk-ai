"""Global identity lookups and tenant-bound PostgreSQL transactions."""

from contextlib import asynccontextmanager
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from .migrate import REVISION
from .settings import Settings
from .staff_security import StaffError, unauthorized

MEMBERS = """
    SELECT id, user_id, role, grants, status, permission_revision
    FROM flowdesk_identity_data.organization_memberships
    WHERE org_id = %s
"""


def runtime_pool(settings: Settings, max_size: int = 4) -> AsyncConnectionPool:
    return AsyncConnectionPool(
        kwargs=settings.db_options() | {"row_factory": dict_row},
        min_size=0,
        max_size=max_size,
        timeout=2,
        max_waiting=16,
        check=AsyncConnectionPool.check_connection,
        open=False,
    )


@asynccontextmanager
async def transaction(pool: AsyncConnectionPool):
    async with pool.connection() as conn, conn.transaction():
        row = await (
            await conn.execute("SELECT flowdesk_api.schema_revision() AS revision")
        ).fetchone()
        if row is None or row["revision"] != REVISION:
            raise StaffError(
                503, "identity_unavailable", "Identity service is temporarily unavailable."
            )
        yield conn


async def actor_for(conn: AsyncConnection, digest: bytes | None):
    if digest is None:
        raise unauthorized()
    actor = await (
        await conn.execute("SELECT * FROM flowdesk_api.resolve_staff(%s)", (digest,))
    ).fetchone()
    if actor is None:
        raise unauthorized()
    return actor


async def bind_org(conn: AsyncConnection, org_id: UUID):
    await conn.execute("SELECT pg_catalog.set_config('flowdesk.org_id', %s, true)", (str(org_id),))


async def has_support_access(conn: AsyncConnection, org_id: UUID, member_id: UUID) -> bool:
    record = await (
        await conn.execute(
            """SELECT support_enabled FROM flowdesk_identity_data.organization_memberships
               WHERE org_id = %s AND id = %s AND status = 'active'""",
            (org_id, member_id),
        )
    ).fetchone()
    return record is not None and record["support_enabled"]


@asynccontextmanager
async def tenant_transaction(pool: AsyncConnectionPool, digest: bytes | None, slug: str):
    async with transaction(pool) as conn:
        actor = await actor_for(conn, digest)
        org = await (
            await conn.execute("SELECT * FROM flowdesk_api.staff_orgs(%s, %s)", (digest, slug))
        ).fetchone()
        if org is None:
            raise StaffError(404, "not_found", "Organization not found.")
        await bind_org(conn, org["org_id"])
        yield conn, actor, org
