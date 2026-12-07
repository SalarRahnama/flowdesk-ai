"""Verify the database and volume boundary inside the owned qualification project."""

import json
import os
import sys
import time
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from flowdesk.knowledge_operator import SCHEMA, unreferenced_sources
from flowdesk.knowledge_source import LocalBlobStore, SourceError
from flowdesk.knowledge_worker import claim, connect
from flowdesk.migrate import owner_engine
from flowdesk.settings import Settings

CFG = Settings.from_env()
A, B = UUID(int=101), UUID(int=102)
DATA = (
    "knowledge_documents",
    "knowledge_document_versions",
    "knowledge_chunks",
    "durable_jobs",
)
assert os.getenv("FLOWDESK_AUTH_MODE") == "test" and "-cp01-" in CFG.queue_namespace


def rejected(conn, source, code="42501", params=None):
    try:
        with conn.begin_nested():
            conn.execute(text(source), params or {})
    except DBAPIError as error:
        assert error.orig.sqlstate == code, (error.orig.sqlstate, code)
    else:
        raise AssertionError(f"Expected SQLSTATE {code}")


def owner_checks(a_document, a_version, b_document, b_version, a_job):
    db = owner_engine()
    with db.begin() as conn:
        conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
        actual = conn.execute(
            text("""
            SELECT c.relname,c.relrowsecurity,c.relforcerowsecurity,pg_get_userbyid(c.relowner)
            FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace
            WHERE n.nspname='flowdesk_knowledge' AND c.relkind='r'
        """)
        ).all()
        assert set(actual) == {
            (name, True, True, "flowdesk_schema_owner") for name in (*DATA, "knowledge_embeddings")
        }
        assert (
            conn.scalar(
                text("""SELECT count(*) FROM pg_tables WHERE schemaname IN
                    ('flowdesk_identity_data','flowdesk_support','flowdesk_knowledge')""")
            )
            == 17
        )
        privileges = conn.execute(
            text("""
            SELECT p.proname, pg_get_userbyid(p.proowner), p.prosecdef, p.proconfig,
                   has_function_privilege('flowdesk_worker',p.oid,'EXECUTE'),
                   has_function_privilege('flowdesk_scheduler',p.oid,'EXECUTE'),
                   EXISTS (SELECT FROM aclexplode(coalesce(p.proacl,acldefault('f',p.proowner))) a
                           WHERE a.grantee=0)
            FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace
            WHERE n.nspname='flowdesk_knowledge'
        """)
        ).all()
        assert {
            (name, owner, worker, scheduler)
            for name, owner, _, _, worker, scheduler, _ in privileges
        } == {
            ("claim_job", "flowdesk_job_writer", True, False),
            ("finish_job", "flowdesk_job_writer", True, False),
            ("fail_job", "flowdesk_job_writer", True, False),
            ("publish_due", "flowdesk_job_dispatch", False, True),
            ("renew_job", "flowdesk_job_writer", True, False),
            ("processing_denial", "flowdesk_job_writer", False, False),
            ("staff_actor", "flowdesk_knowledge_http", False, False),
            ("prepare_upload", "flowdesk_knowledge_http", False, False),
            ("accept_upload", "flowdesk_knowledge_http", False, False),
            ("read_inventory", "flowdesk_knowledge_http", False, False),
            ("workspace_inventory", "flowdesk_knowledge_http", False, False),
            ("change_publication", "flowdesk_knowledge_http", False, False),
            ("source_manifest", "flowdesk_schema_owner", False, False),
            ("published_actor", "flowdesk_knowledge_http", False, False),
            ("active_profile", "flowdesk_knowledge_http", False, False),
            ("index_ready", "flowdesk_knowledge_http", False, False),
            ("request_reindex", "flowdesk_knowledge_http", False, False),
            ("choose_profile", "flowdesk_knowledge_http", False, False),
            ("eligible_evidence", "flowdesk_knowledge_http", False, False),
            ("rank_evidence", "flowdesk_knowledge_http", False, False),
            ("resolve_evidence", "flowdesk_knowledge_http", False, False),
            ("reindex_denial", "flowdesk_job_writer", False, False),
            ("reindex_input", "flowdesk_job_writer", True, False),
            ("finish_reindex", "flowdesk_job_writer", True, False),
        }
        assert all(
            definer
            == (
                name
                not in {"source_manifest", "eligible_evidence", "index_ready", "reindex_denial"}
            )
            and settings == ["search_path=pg_catalog, pg_temp"]
            and not public
            for name, _, definer, settings, _, _, public in privileges
        )
        assert conn.scalar(
            text("""SELECT has_function_privilege('flowdesk_runtime',
            'flowdesk_knowledge.workspace_inventory(bytea,text,text,uuid,uuid,uuid,integer)',
            'EXECUTE')""")
        )
        assert (
            conn.scalar(
                text("""SELECT count(*) FROM pg_default_acl d
            WHERE d.defaclrole IN ('flowdesk_job_writer'::regrole,'flowdesk_job_dispatch'::regrole,
                                   'flowdesk_knowledge_http'::regrole)
              AND d.defaclnamespace=0 AND d.defaclobjtype='f'
              AND NOT EXISTS (SELECT FROM aclexplode(d.defaclacl) a WHERE a.grantee=0)""")
            )
            == 3
        )
        for role in (
            "flowdesk_job_writer",
            "flowdesk_job_dispatch",
            "flowdesk_knowledge_http",
            "flowdesk_worker",
            "flowdesk_scheduler",
        ):
            flags = conn.execute(
                text("""SELECT rolsuper,rolbypassrls,rolcreaterole,rolcreatedb,
                EXISTS (SELECT FROM pg_auth_members m WHERE m.member=r.oid)
                FROM pg_roles r WHERE rolname=:role"""),
                {"role": role},
            ).one()
            assert tuple(flags) == (False, False, False, False, False)
        # Composite references are tested as an owner with a permissive maintenance policy.
        rejected(
            conn,
            f"""UPDATE {SCHEMA}.knowledge_document_versions SET document_id=:foreign
            WHERE (org_id,id)=(:org,:local)""",
            "23503",
            {"org": A, "local": a_version, "foreign": b_document},
        )
        for table in ("knowledge_chunks", "durable_jobs"):
            rejected(
                conn,
                f"""UPDATE {SCHEMA}.{table} SET version_id=:foreign
                WHERE org_id=:org AND version_id=:local""",
                "23503",
                {"org": A, "local": a_version, "foreign": b_version},
            )
        rejected(
            conn,
            f"""UPDATE {SCHEMA}.knowledge_documents SET uploader_id=:a_only
            WHERE (org_id,id)=(:org,:local)""",
            "23503",
            {"org": B, "local": b_document, "a_only": UUID(int=304)},
        )
    # Exercise RLS as the actual runtime login with narrowly scoped grants on this disposable DB.
    params = {"org": B, "id": a_document, "member": UUID(int=301)}
    with db.begin() as conn:
        conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
        conn.execute(
            text(f"""INSERT INTO {SCHEMA}.knowledge_documents
            (org_id,id,uploader_id,title,policy_scope)
            VALUES (:org,:id,:member,'Overlap fixture','general')"""),
            params,
        )
        conn.execute(
            text(f"GRANT SELECT,INSERT ON ALL TABLES IN SCHEMA {SCHEMA} TO flowdesk_runtime")
        )
    try:
        with psycopg.connect(**CFG.db_options()) as conn:
            for context, expected in (
                (None, None),
                ("", None),
                ("malformed", None),
                (str(A), A),
                (str(B), B),
            ):
                if context is not None:
                    conn.execute("SELECT set_config('flowdesk.org_id',%s,true)", (context,))
                for table in DATA:
                    actual = conn.execute(
                        f"SELECT DISTINCT org_id FROM {SCHEMA}.{table}"
                    ).fetchall()
                    assert actual == ([] if expected is None else [(expected,)]), (
                        table,
                        context,
                    )
                # The earlier suites run before semantic indexing, so verify the
                # policy definition and the empty relation under the actual login.
                assert conn.execute(
                    f"SELECT count(*) FROM {SCHEMA}.knowledge_embeddings"
                ).fetchone() == (0,)
            conn.execute("SELECT set_config('flowdesk.org_id',%s,true)", (str(A),))
            try:
                with conn.transaction():
                    conn.execute(
                        f"""INSERT INTO {SCHEMA}.knowledge_documents
                      (org_id,id,uploader_id,title,policy_scope)
                      VALUES (%s,%s,%s,'Rejected foreign document','general')""",
                        (B, uuid4(), UUID(int=301)),
                    )
            except psycopg.errors.InsufficientPrivilege as error:
                assert "row-level security" in error.diag.message_primary
            else:
                raise AssertionError("Cross-tenant RLS did not deny write")
            assert conn.execute(
                f"SELECT count(*) FROM {SCHEMA}.durable_jobs WHERE id=%s", (a_job,)
            ).fetchone() == (1,)
    finally:
        with db.begin() as conn:
            conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
            conn.execute(
                text(f"REVOKE SELECT,INSERT ON ALL TABLES IN SCHEMA {SCHEMA} FROM flowdesk_runtime")
            )
            conn.execute(
                text(f"DELETE FROM {SCHEMA}.knowledge_documents WHERE (org_id,id)=(:org,:id)"),
                params,
            )
    with db.begin() as conn:
        conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
        store = LocalBlobStore(Path(os.environ["FLOWDESK_SOURCE_ROOT"]))
        orphan, checksum = store.put(A, b"Synthetic orphan")
        live = conn.scalar(
            text(f"SELECT blob_key FROM {SCHEMA}.knowledge_document_versions WHERE id=:id"),
            {"id": a_version},
        )
        cutoff = time.time() - 90000
        # Age one live object and one orphan in this disposable volume.
        with store.directory() as fd:
            for key in (orphan, live):
                os.utime(key, (cutoff, cutoff), dir_fd=fd, follow_symlinks=False)
            unsafe = f"{A.hex}.{uuid4().hex}"
            os.symlink(orphan, unsafe, dir_fd=fd)
            try:
                store.read(A, unsafe, checksum)
            except SourceError as error:
                assert error.code == "invalid_blob_key"
            else:
                raise AssertionError("symlink was readable")
            finally:
                os.unlink(unsafe, dir_fd=fd)
        candidates = unreferenced_sources(conn, store)
        assert orphan in candidates and live not in candidates
        assert store.read(A, orphan, checksum) == b"Synthetic orphan"
    with psycopg.connect(**CFG.db_options()) as conn:
        for statement in (
            f"SELECT * FROM {SCHEMA}.durable_jobs",
            f"SELECT * FROM {SCHEMA}.knowledge_embeddings",
            f"ALTER TABLE {SCHEMA}.knowledge_documents DISABLE ROW LEVEL SECURITY",
            f"DROP POLICY versions_tenant ON {SCHEMA}.knowledge_document_versions",
            f"SELECT {SCHEMA}.claim_job(NULL)",
            "SET ROLE flowdesk_worker",
            "SET ROLE flowdesk_scheduler",
            "SET ROLE flowdesk_job_writer",
            "SET ROLE flowdesk_knowledge_http",
        ):
            try:
                with conn.transaction():
                    conn.execute(statement)
            except psycopg.errors.InsufficientPrivilege:
                continue
            raise AssertionError("Unexpected knowledge runtime permission")
    print(
        json.dumps(
            {
                "catalog_entities": 17,
                "force_rls": 5,
                "tenant_tables": 4,
                "composite_fk_denials": 4,
                "runtime_denials": 9,
                "scope_and_overlap": True,
                "symlink_denied": True,
                "orphan_grace_and_live_reference": True,
            }
        )
    )


def worker_checks(test_job):
    for mode in (False, True):
        with connect(CFG, scheduler=mode) as conn:
            role = "flowdesk_scheduler" if mode else "flowdesk_worker"
            assert conn.execute("SELECT current_user AS role").fetchone()["role"] == role
            statements = [
                f"SELECT * FROM {SCHEMA}.{table}" for table in (*DATA, "knowledge_embeddings")
            ] + [
                "SELECT * FROM flowdesk_support.customers",
                "SELECT password_hash FROM flowdesk_identity_data.users",
                "SET ROLE flowdesk_job_writer",
                "SET ROLE flowdesk_schema_owner",
                (f"SELECT {SCHEMA}.claim_job(NULL)" if mode else f"SELECT {SCHEMA}.publish_due()"),
            ]
            for statement in statements:
                try:
                    with conn.transaction():
                        conn.execute(statement)
                except psycopg.errors.InsufficientPrivilege:
                    continue
                raise AssertionError("Unexpected scheduling or worker privilege")
    with connect(CFG) as conn:
        assert claim(conn, uuid4()) is None
        conn.commit()
        conn.execute("SELECT set_config('flowdesk.org_id',%s,true)", (str(B),))
        claimed = claim(conn, test_job)
        assert claimed["org_id"] == A and claimed["generation"] == 1
        assert conn.execute("SELECT current_setting('flowdesk.org_id',true) AS bound").fetchone()[
            "bound"
        ] == str(B)
        conn.rollback()
        assert not conn.execute(
            "SELECT current_setting('flowdesk.org_id',true) AS bound"
        ).fetchone()["bound"]
        conn.commit()
        with conn.transaction(force_rollback=True):
            claim(conn, test_job)
            conn.execute("SELECT set_config('flowdesk.org_id',%s,true)", (str(A),))
        conn.execute("SET statement_timeout='100ms'")
        try:
            conn.execute("SELECT pg_sleep(2)")
        except psycopg.errors.QueryCanceled:
            conn.rollback()
        else:
            raise AssertionError("Expected server cancellation")
        assert not conn.execute(
            "SELECT current_setting('flowdesk.org_id',true) AS bound"
        ).fetchone()["bound"]
    print(
        json.dumps(
            {
                "scheduler_and_worker_denials": 20,
                "unknown_job_noop": True,
                "trusted_claim": True,
                "binding_restored_after_claim_rollback_and_cancellation": True,
            }
        )
    )


if __name__ == "__main__":
    mode, *args = sys.argv[1:]
    if mode == "owner":
        owner_checks(*map(UUID, args))
    else:
        assert mode == "worker"
        worker_checks(UUID(args[0]))
