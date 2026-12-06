"""Measure actual database lock waits at the knowledge effect boundary."""

import base64
import json
import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

from sqlalchemy import text

from flowdesk.migrate import owner_engine
from flowdesk.settings import Settings

assert os.getenv("FLOWDESK_AUTH_MODE") == "test" and "-cp01-" in Settings.from_env().queue_namespace
DB = owner_engine()
SCHEMA = "flowdesk_knowledge"
TENANT = UUID(int=101)


def wait_for_lock(pid, future, kind):
    with DB.begin() as conn:
        end = time.monotonic() + 2.5
        while time.monotonic() < end and not future.done():
            if conn.scalar(
                text("""SELECT EXISTS (SELECT FROM pg_locks WHERE NOT granted AND locktype=:kind
                              AND :pid=ANY(pg_blocking_pids(pg_locks.pid)))"""),
                {"pid": pid, "kind": kind},
            ):
                return
            time.sleep(0.01)
    raise AssertionError(f"Expected real {kind} wait")


def request(path, headers, body):
    resource = Request("http://web:3000/api/v1/orgs/shop-a" + path, data=body, headers=headers)
    try:
        with urlopen(resource, timeout=9) as response:
            return response.status
    except HTTPError as error:
        return error.code


def authority(headers, document, version):
    key = uuid4()
    path = "/knowledge/documents"
    metadata = (
        base64.urlsafe_b64encode(
            json.dumps(
                {
                    "title": "Synthetic denied write",
                    "filename": "policy.txt",
                    "locale": "en",
                    "scope": "general",
                    "effective_from": "2026-01-01T00:00:00Z",
                }
            ).encode()
        )
        .decode()
        .rstrip("=")
    )
    target = {"org": TENANT, "member": UUID(int=301)}
    for route, fields, body in (
        (
            path,
            {
                "Content-Type": "text/plain",
                "Idempotency-Key": str(key),
                "X-Knowledge-Metadata": metadata,
            },
            b"Synthetic denied content",
        ),
        (f"{path}/{document}/versions/{version}/publish", {}, b""),
    ):
        with ThreadPoolExecutor(max_workers=1) as pool:
            with DB.begin() as conn:
                conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
                pid = conn.scalar(text("SELECT pg_backend_pid()"))
                conn.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:label,2048))"),
                    {"label": str(TENANT)},
                )
                pending = pool.submit(request, route, headers | fields, body)
                wait_for_lock(pid, pending, "advisory")
                conn.execute(
                    text("""UPDATE flowdesk_identity_data.organization_memberships
                    SET role='support',permission_revision=permission_revision+1
                    WHERE (org_id,id)=(:org,:member)"""),
                    target,
                )
            try:
                assert pending.result() == 403
            finally:
                with DB.begin() as conn:
                    conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
                    conn.execute(
                        text("""UPDATE flowdesk_identity_data.organization_memberships
                        SET role='administrator',permission_revision=permission_revision+1
                        WHERE (org_id,id)=(:org,:member)"""),
                        target,
                    )
    with DB.begin() as conn:
        conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
        assert (
            conn.scalar(
                text(f"SELECT count(*) FROM {SCHEMA}.durable_jobs WHERE operation_key=:key"),
                {"key": key},
            )
            == 0
        )
        assert (
            conn.scalar(
                text(
                    f"SELECT publication_state "
                    f"FROM {SCHEMA}.knowledge_document_versions WHERE id=:id"
                ),
                {"id": UUID(version)},
            )
            == "unpublished"
        )
    return {
        "upload_status": 403,
        "publication_status": 403,
        "actual_lock_waits": 2,
        "accepted_effects": 0,
    }


def renewal(job):
    job = UUID(job)
    with ThreadPoolExecutor(max_workers=1) as pool:
        with DB.begin() as conn:
            conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
            pid = conn.scalar(text("SELECT pg_backend_pid()"))
            # Keep the lease initially valid, then release the row after its deadline.
            conn.execute(
                text(f"""UPDATE {SCHEMA}.durable_jobs
                SET lease_until=clock_timestamp()+interval '1 second' WHERE id=:id"""),
                {"id": job},
            )

            def renew():
                with DB.begin() as other:
                    other.execute(text("SET LOCAL ROLE flowdesk_job_writer"))
                    return other.scalar(text(f"SELECT {SCHEMA}.renew_job(:id,1)"), {"id": job})

            pending = pool.submit(renew)
            wait_for_lock(pid, pending, "transactionid")
            conn.execute(text("SELECT pg_sleep(1.15)"))
        assert pending.result() is False
    return {"renewal_waited_past_expiry": True}


def citation_race(request_data):
    headers, payload = request_data
    member = {"org": TENANT, "member": UUID(int=302)}
    with ThreadPoolExecutor(max_workers=1) as pool:
        with DB.begin() as conn:
            conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
            pid = conn.scalar(text("SELECT pg_backend_pid()"))
            conn.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:label,2048))"),
                {"label": str(TENANT)},
            )
            future = pool.submit(
                request,
                "/knowledge/citations/resolve",
                headers | {"Content-Type": "application/json"},
                json.dumps(payload).encode(),
            )
            wait_for_lock(pid, future, "advisory")
            conn.execute(
                text("""UPDATE flowdesk_identity_data.organization_memberships
                SET support_enabled=false WHERE (org_id,id)=(:org,:member)"""),
                member,
            )
        try:
            assert future.result() == 403
        finally:
            with DB.begin() as conn:
                conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
                conn.execute(
                    text("""UPDATE flowdesk_identity_data.organization_memberships
                    SET support_enabled=true WHERE (org_id,id)=(:org,:member)"""),
                    member,
                )
    return {"actual_advisory_wait": True, "status": 403}


action, *arguments = sys.argv[1:]
if action == "authority":
    result = authority(json.load(sys.stdin), *arguments)
elif action == "renew":
    result = renewal(*arguments)
elif action == "citation":
    result = citation_race(json.load(sys.stdin))
else:
    raise SystemExit(2)
print(json.dumps(result))
