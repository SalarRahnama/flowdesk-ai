"""Operate on an owned CP03-A test project's PostgreSQL and private source volume."""

import json
import os
import sys
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import text

from flowdesk.knowledge_operator import SCHEMA, accept
from flowdesk.knowledge_source import LocalBlobStore, validate_key
from flowdesk.migrate import owner_engine
from flowdesk.settings import Settings
from flowdesk.staff_operator import fixture_id

settings = Settings.from_env()
assert os.getenv("FLOWDESK_AUTH_MODE") == "test" and "-cp01-" in settings.queue_namespace
mode, *args = sys.argv[1:]
engine = owner_engine()
if mode == "modern":
    org, member, document, version, job = (
        fixture_id(101),
        fixture_id(301),
        uuid4(),
        uuid4(),
        uuid4(),
    )
    store = LocalBlobStore(Path(os.environ["FLOWDESK_SOURCE_ROOT"]))
    source = b"# CP03-B historical policy\n\nStore verified evidence for the next migration."
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
        assert (
            conn.scalar(text("SELECT version_num FROM flowdesk_meta.alembic_version"))
            == "cp03b_001"
        )
        blob, digest = store.put(org, source)
        params = dict(
            org=org,
            member=member,
            doc=document,
            version=version,
            job=job,
            blob=blob,
            digest=digest,
            amount=len(source),
        )
        conn.execute(
            text(f"""INSERT INTO {SCHEMA}.knowledge_documents
          (org_id,id,uploader_id,title,policy_scope)
          VALUES (:org,:doc,:member,'Historical fixture','general')"""),
            params,
        )
        conn.execute(
            text(f"""INSERT INTO {SCHEMA}.knowledge_document_versions
          (org_id,id,document_id,version_number,mime_type,source_checksum,blob_key,source_bytes,
           locale,effective_from,parser_revision,embedding_profile,source_name,uploaded_by,chunk_revision)
          VALUES (:org,:version,:doc,1,'text/markdown',:digest,:blob,:amount,
            'en',clock_timestamp(),'markdown-struct-v1','offline-sha256-unit-v1',
            'fixture.md',:member,'structure-400-60-v1')"""),
            params,
        )
        conn.execute(
            text(f"""INSERT INTO {SCHEMA}.durable_jobs
          (org_id,id,version_id,operation_key,kind,payload_version,request_checksum)
          VALUES (:org,:job,:version,:job,'knowledge_ingest',2,:digest)"""),
            params,
        )
    print(json.dumps({"job_id": str(job), "version_id": str(version)}))
elif mode in {"hold", "producer_exit", "rollback", "invalid"}:
    org, operation = args
    blob = LocalBlobStore(Path(os.environ["FLOWDESK_SOURCE_ROOT"]))
    source = sys.stdin.buffer.read() if mode != "invalid" else b"Fictional invalid TXT: \xff"
    ids = None
    try:
        with engine.begin() as conn:
            conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
            ids = accept(
                conn,
                blob,
                org_slug=org,
                member_id=fixture_id(301),
                operation=UUID(operation),
                title="Synthetic knowledge experiment",
                scope="shipping",
                content=source,
            )
            if mode != "producer_exit":
                conn.execute(
                    text(f"""UPDATE {SCHEMA}.durable_jobs
                    SET next_publish_at=clock_timestamp()+interval '60 seconds'
                    WHERE id=:job_id"""),
                    ids,
                )
            if mode == "rollback":
                conn.execute(text("SELECT 1/0"))
    except Exception as exc:
        if mode != "rollback" or getattr(getattr(exc, "orig", None), "sqlstate", None) != "22012":
            raise
    print(json.dumps(ids, default=str), flush=True)
    if mode == "producer_exit":
        os._exit(47)
elif mode == "corrupt":
    with engine.begin() as conn:
        conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
        row = conn.execute(
            text(f"""SELECT org_id,blob_key FROM {SCHEMA}.knowledge_document_versions
            WHERE id=:id"""),
            {"id": UUID(args[0])},
        ).one()
    root = Path(os.environ["FLOWDESK_SOURCE_ROOT"])
    store = LocalBlobStore(root)
    validate_key(row.org_id, row.blob_key)
    with store.directory() as fd:
        with os.fdopen(
            os.open(row.blob_key, os.O_WRONLY | os.O_NOFOLLOW, dir_fd=fd), "wb"
        ) as stream:
            stream.write(b"Synthetic integrity mismatch.")
            stream.truncate()
    print(json.dumps({"substituted": True}))
else:
    raise SystemExit("Unknown knowledge probe")
