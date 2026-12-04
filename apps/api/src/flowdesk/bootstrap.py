"""Apply and verify the CP01-only PostgreSQL bootstrap."""

import asyncio
import os

import psycopg
from psycopg import sql

from .health import database_evidence
from .settings import DB_BOOTSTRAP, DB_NAME, DB_OWNER, DB_RUNTIME, Settings


def provision(settings: Settings, bootstrap_password: str) -> None:
    options = settings.db_options() | {
        "user": DB_BOOTSTRAP,
        "password": bootstrap_password,
        "options": "-c statement_timeout=15000 -c lock_timeout=4000",
    }
    with psycopg.connect(**options) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(647492601)")
        if conn.info.user != DB_BOOTSTRAP or conn.info.dbname != DB_NAME:
            raise RuntimeError("invalid bootstrap target")

        for role, login in ((DB_OWNER, False), (DB_RUNTIME, True)):
            row = conn.execute(
                """
                SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolreplication,
                       rolbypassrls, EXISTS (SELECT 1 FROM pg_auth_members WHERE member = r.oid)
                FROM pg_roles r WHERE rolname = %s
                """,
                (role,),
            ).fetchone()
            expected = (login, False, False, False, False, False, False)
            if row is not None and row != expected:
                raise RuntimeError("unexpected existing role privileges")
            if row is None:
                conn.execute(
                    sql.SQL("CREATE ROLE {} {} NOSUPERUSER NOCREATEDB NOCREATEROLE").format(
                        sql.Identifier(role), sql.SQL("LOGIN" if login else "NOLOGIN")
                    )
                )

        conn.execute(
            sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                sql.Identifier(DB_RUNTIME), sql.Literal(settings.db_password.get_secret_value())
            )
        )
        conn.execute("ALTER DATABASE flowdesk OWNER TO flowdesk_schema_owner")
        conn.execute("REVOKE ALL ON DATABASE flowdesk FROM PUBLIC")
        conn.execute("REVOKE ALL ON DATABASE flowdesk FROM flowdesk_runtime")
        conn.execute("GRANT CONNECT ON DATABASE flowdesk TO flowdesk_runtime")
        conn.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        conn.execute("CREATE SCHEMA IF NOT EXISTS extensions AUTHORIZATION flowdesk_schema_owner")
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector WITH SCHEMA extensions")
        conn.execute("GRANT USAGE ON SCHEMA extensions TO flowdesk_runtime")

        consistent = conn.execute(
            """
            SELECT n.nspname = 'extensions' AND n.nspowner = 'flowdesk_schema_owner'::regrole
            FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace
            WHERE e.extname = 'vector'
            """
        ).fetchone()
        if consistent != (True,):
            raise RuntimeError("inconsistent vector bootstrap")


def main() -> None:
    try:
        settings = Settings.from_env()
        admin = os.environ["FLOWDESK_BOOTSTRAP_PASSWORD"]
        if len(admin) < 16 or admin == settings.db_password.get_secret_value():
            raise ValueError("bootstrap credential policy")
        provision(settings, admin)
        asyncio.run(database_evidence(settings))
    except Exception as exc:
        raise SystemExit(f"bootstrap failed ({type(exc).__name__})") from None
    print('{"event":"bootstrap_verified"}')


if __name__ == "__main__":
    main()
