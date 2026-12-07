"""Run Alembic explicitly with the dedicated migration login."""

import argparse
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import URL, create_engine, text
from sqlalchemy.pool import NullPool

from .settings import DB_MIGRATOR, Settings

IDENTITY_REVISION = "cp02a_001"
SUPPORT_REVISION = "cp02b_001"
INTAKE_REVISION = "cp02c_001"
QUALIFIED_SUPPORT_REVISION = "cp02e_001"
KNOWLEDGE_TXT_REVISION = "cp03a_001"
KNOWLEDGE_INGEST_REVISION = "cp03b_001"
KNOWLEDGE_RETRIEVAL_REVISION = "cp03c_001"
REVISION = "cp03d_001"


def owner_engine():
    params = Settings.from_env().db_options()
    password = os.environ["FLOWDESK_MIGRATION_PASSWORD"]
    if len(password) < 24 or password == params["password"]:
        raise ValueError("migration credential policy")
    url = URL.create(
        "postgresql+psycopg",
        DB_MIGRATOR,
        password,
        params["host"],
        params["port"],
        params["dbname"],
    )
    return create_engine(
        url,
        poolclass=NullPool,
        hide_parameters=True,
        connect_args={
            "connect_timeout": 3,
            "options": "-c statement_timeout=15000 -c lock_timeout=4000",
        },
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=(
            "upgrade",
            "upgrade-identity-test",
            "upgrade-knowledge-txt-test",
            "upgrade-knowledge-ingest-test",
            "downgrade-empty",
            "downgrade-to-identity-empty",
            "downgrade-to-support-test",
            "downgrade-to-intake-test",
            "downgrade-to-qualified-support-test",
            "downgrade-to-knowledge-txt-test",
            "downgrade-to-knowledge-ingest-test",
            "downgrade-to-knowledge-retrieval-test",
        ),
    )
    args = parser.parse_args()
    try:
        config = Config()
        config.set_main_option("script_location", str(Path(__file__).with_name("migrations")))
        with owner_engine().begin() as conn:
            conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
            conn.execute(text("SELECT pg_advisory_xact_lock(647492601)"))
            conn.execute(text("CREATE SCHEMA IF NOT EXISTS flowdesk_meta"))
            config.attributes["connection"] = conn
            if args.action == "upgrade":
                command.upgrade(config, "head")
            else:
                if os.environ.get("FLOWDESK_AUTH_MODE") != "test":
                    raise RuntimeError("migration experiments restricted to test")
                if args.action == "upgrade-identity-test":
                    command.upgrade(config, IDENTITY_REVISION)
                elif args.action == "upgrade-knowledge-txt-test":
                    command.upgrade(config, KNOWLEDGE_TXT_REVISION)
                elif args.action == "upgrade-knowledge-ingest-test":
                    command.upgrade(config, KNOWLEDGE_INGEST_REVISION)
                else:
                    target = {
                        "downgrade-to-identity-empty": IDENTITY_REVISION,
                        "downgrade-to-support-test": SUPPORT_REVISION,
                        "downgrade-to-intake-test": INTAKE_REVISION,
                        "downgrade-to-qualified-support-test": QUALIFIED_SUPPORT_REVISION,
                        "downgrade-to-knowledge-txt-test": KNOWLEDGE_TXT_REVISION,
                        "downgrade-to-knowledge-ingest-test": KNOWLEDGE_INGEST_REVISION,
                        "downgrade-to-knowledge-retrieval-test": KNOWLEDGE_RETRIEVAL_REVISION,
                    }.get(args.action, "base")
                    command.downgrade(config, target)
        print(f"Database migration {args.action} complete")
    except Exception as exc:
        raise SystemExit(f"Database migration failed ({type(exc).__name__})") from None


if __name__ == "__main__":
    main()
