"""Apply and verify the CP01-only PostgreSQL bootstrap."""

import asyncio
import os

import psycopg
from psycopg import sql

from .health import database_evidence
from .settings import DB_BOOTSTRAP, DB_MIGRATOR, DB_NAME, DB_OWNER, DB_RUNTIME, Settings

DEFINERS = (
    "flowdesk_identity",
    "flowdesk_membership_admin",
    "flowdesk_intake",
    "flowdesk_job_writer",
    "flowdesk_job_dispatch",
    "flowdesk_knowledge_http",
)


def provision(settings: Settings, bootstrap_password: str, passwords: dict[str, str]) -> None:
    options = settings.db_options() | {
        "user": DB_BOOTSTRAP,
        "password": bootstrap_password,
        "options": "-c statement_timeout=15000 -c lock_timeout=4000",
    }
    with psycopg.connect(**options) as conn:
        conn.execute("SELECT pg_advisory_xact_lock(647492601)")
        if conn.info.user != DB_BOOTSTRAP or conn.info.dbname != DB_NAME:
            raise RuntimeError("invalid bootstrap target")

        roles = {DB_OWNER: False} | dict.fromkeys(passwords, True)
        roles.update(dict.fromkeys(DEFINERS, False))
        allowed_parents = {DB_OWNER: set(DEFINERS), DB_MIGRATOR: {DB_OWNER}}
        for role, login in roles.items():
            row = conn.execute(
                """
                SELECT rolcanlogin, rolsuper, rolcreatedb, rolcreaterole, rolreplication,
                       rolbypassrls, ARRAY(
                         SELECT p.rolname FROM pg_auth_members m
                         JOIN pg_roles p ON p.oid = m.roleid WHERE m.member = r.oid
                       )
                FROM pg_roles r WHERE r.rolname = %s
                """,
                (role,),
            ).fetchone()
            expected = (login, False, False, False, False, False)
            if row is not None and (
                row[:6] != expected or set(row[6]) - allowed_parents.get(role, set())
            ):
                raise RuntimeError("unexpected existing role privileges")
            if row is None:
                conn.execute(
                    sql.SQL("CREATE ROLE {} {} NOSUPERUSER NOCREATEDB NOCREATEROLE").format(
                        sql.Identifier(role), sql.SQL("LOGIN" if login else "NOLOGIN")
                    )
                )

        conn.execute(
            "GRANT flowdesk_schema_owner TO flowdesk_migrator WITH INHERIT FALSE, SET TRUE"
        )
        for definer in DEFINERS:
            conn.execute(
                sql.SQL("GRANT {} TO flowdesk_schema_owner WITH INHERIT FALSE, SET TRUE").format(
                    sql.Identifier(definer)
                )
            )
        for login, password in passwords.items():
            conn.execute(
                sql.SQL("ALTER ROLE {} PASSWORD {}").format(
                    sql.Identifier(login), sql.Literal(password)
                )
            )
        conn.execute("ALTER DATABASE flowdesk OWNER TO flowdesk_schema_owner")
        conn.execute("REVOKE ALL ON DATABASE flowdesk FROM PUBLIC")
        conn.execute("REVOKE ALL ON DATABASE flowdesk FROM flowdesk_runtime")
        for login in passwords:
            conn.execute(
                sql.SQL("GRANT CONNECT ON DATABASE flowdesk TO {}").format(sql.Identifier(login))
            )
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
        passwords = {
            DB_RUNTIME: settings.db_password.get_secret_value(),
            DB_MIGRATOR: os.environ["FLOWDESK_MIGRATION_PASSWORD"],
            "flowdesk_worker": os.environ["FLOWDESK_WORKER_PASSWORD"],
            "flowdesk_scheduler": os.environ["FLOWDESK_SCHEDULER_PASSWORD"],
        }
        if (
            len(admin) < 16
            or any(len(value) < 24 for key, value in passwords.items() if key != DB_RUNTIME)
            or len({admin, *passwords.values()}) != 5
        ):
            raise ValueError("bootstrap credential policy")
        provision(settings, admin, passwords)
        asyncio.run(database_evidence(settings))
    except Exception as exc:
        raise SystemExit(f"bootstrap failed ({type(exc).__name__})") from None
    print('{"event":"bootstrap_verified"}')


if __name__ == "__main__":
    main()
