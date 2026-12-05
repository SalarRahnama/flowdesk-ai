"""Accept and inspect synthetic TXT jobs under explicit local operator authority."""

import argparse
import json
import os
import sys
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import text

from .knowledge_source import (
    MAX_BYTES,
    PARSER,
    PROFILE,
    BlobStore,
    LocalBlobStore,
    digest,
    validate_size,
)
from .migrate import owner_engine

SCHEMA = "flowdesk_knowledge"
STORAGE_MAINTENANCE_LOCK = 647492602


def accept(
    conn,
    store: BlobStore,
    *,
    org_slug: str,
    member_id: UUID,
    operation: UUID,
    title: str,
    scope: str,
    content: bytes,
) -> dict:
    """Run on an authorized operator transaction; successful return still requires commit."""
    validate_size(content)
    if not 0 < len(title.strip()) <= 160 or scope not in {"shipping", "returns", "general"}:
        raise ValueError("invalid document metadata")
    org_id = conn.scalar(
        text("""SELECT o.id FROM flowdesk_identity_data.organizations o
             JOIN flowdesk_identity_data.organization_memberships m ON m.org_id=o.id
             JOIN flowdesk_identity_data.users u ON u.id=m.user_id
             WHERE o.slug=:slug AND o.status='active' AND m.id=:member AND m.status='active'
               AND m.role='administrator' AND u.status='active' FOR SHARE OF o,m,u"""),
        {"slug": org_slug, "member": member_id},
    )
    if org_id is None:
        raise ValueError("operator fixture not authorized")
    params = {
        "org": org_id,
        "member": member_id,
        "operation": operation,
        "title": title.strip(),
        "scope": scope,
        "bytes": len(content),
        "parser": PARSER,
        "profile": PROFILE,
    }
    conn.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:operation,303))"),
        {"operation": f"{org_id}:{operation}"},
    )
    previous = (
        conn.execute(
            text(f"""SELECT j.id AS job_id,j.version_id,d.id AS document_id,v.source_checksum,
             d.uploader_id,d.title,d.policy_scope FROM {SCHEMA}.durable_jobs j
             JOIN {SCHEMA}.knowledge_document_versions v ON (v.org_id,v.id)=(j.org_id,j.version_id)
             JOIN {SCHEMA}.knowledge_documents d ON (d.org_id,d.id)=(v.org_id,v.document_id)
             WHERE j.org_id=:org AND j.kind='knowledge_txt' AND j.operation_key=:operation"""),
            params,
        )
        .mappings()
        .one_or_none()
    )
    if previous:
        if (
            previous["source_checksum"],
            previous["uploader_id"],
            previous["title"],
            previous["policy_scope"],
        ) != (digest(content), member_id, params["title"], scope):
            raise ValueError("conflicting ingestion operation")
        return {key: previous[key] for key in ("job_id", "version_id", "document_id")}

    conn.execute(
        text("SELECT pg_advisory_xact_lock_shared(:key)"), {"key": STORAGE_MAINTENANCE_LOCK}
    )
    blob, checksum = store.put(org_id, content)
    if checksum != digest(content):
        raise ValueError("storage checksum mismatch")
    ids = {key: uuid4() for key in ("job_id", "version_id", "document_id")}
    params |= ids | {"blob": blob, "checksum": checksum}
    conn.execute(
        text(f"""INSERT INTO {SCHEMA}.knowledge_documents
         (org_id,id,uploader_id,title,policy_scope)
         VALUES (:org,:document_id,:member,:title,:scope)"""),
        params,
    )
    conn.execute(
        text(f"""INSERT INTO {SCHEMA}.knowledge_document_versions
         (org_id,id,document_id,version_number,mime_type,source_checksum,blob_key,source_bytes,
          locale,effective_from,parser_revision,embedding_profile)
         VALUES (:org,:version_id,:document_id,1,'text/plain',:checksum,:blob,:bytes,'en',
                 clock_timestamp(),:parser,:profile)"""),
        params,
    )
    conn.execute(
        text(f"""INSERT INTO {SCHEMA}.durable_jobs
         (org_id,id,version_id,operation_key) VALUES (:org,:job_id,:version_id,:operation)"""),
        params,
    )
    return ids


def inspect(conn, org_slug: str, job_id: UUID) -> dict | None:
    record = (
        conn.execute(
            text(f"""SELECT j.id,j.state,j.phase,j.attempts,j.generation,j.publication_attempts,
        j.created_at,j.updated_at,j.deadline_at,j.due_at,j.lease_until,j.last_claimed_at,j.failure_code,
        j.terminal_receipt,v.processing_state,v.publication_state
        FROM {SCHEMA}.durable_jobs j
        JOIN {SCHEMA}.knowledge_document_versions v ON (v.org_id,v.id)=(j.org_id,j.version_id)
        JOIN flowdesk_identity_data.organizations o ON o.id=j.org_id
        WHERE j.id=:id AND o.slug=:org"""),
            {"id": job_id, "org": org_slug},
        )
        .mappings()
        .one_or_none()
    )
    return dict(record) if record is not None else None


def unreferenced_sources(conn, store: LocalBlobStore) -> list[str]:
    held = conn.scalar(
        text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": STORAGE_MAINTENANCE_LOCK}
    )
    if not held:
        raise RuntimeError("source maintenance is busy")
    keys = list(store.old_objects())
    referenced = conn.scalars(
        text(
            f"SELECT blob_key FROM {SCHEMA}.knowledge_document_versions WHERE blob_key=ANY(:keys)"
        ),
        {"keys": keys},
    ).all()
    return sorted(set(keys).difference(referenced))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    submit = commands.add_parser("accept", help="read a bounded synthetic TXT fixture from stdin")
    submit.add_argument("org")
    submit.add_argument("member", type=UUID)
    submit.add_argument("operation", type=UUID)
    submit.add_argument("title")
    submit.add_argument("--scope", choices=("shipping", "returns", "general"), default="general")
    status = commands.add_parser("inspect")
    status.add_argument("org")
    status.add_argument("job", type=UUID)
    commands.add_parser("orphans", help="report old unreferenced immutable objects")
    args = parser.parse_args()
    if os.environ.get("FLOWDESK_AUTH_MODE") not in {"test", "development"}:
        raise SystemExit("Synthetic knowledge operator is restricted to local development.")
    try:
        with owner_engine().begin() as conn:
            conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
            if args.action == "accept":
                store = LocalBlobStore(Path(os.environ["FLOWDESK_SOURCE_ROOT"]))
                result = accept(
                    conn,
                    store,
                    org_slug=args.org,
                    member_id=args.member,
                    operation=args.operation,
                    title=args.title,
                    scope=args.scope,
                    content=sys.stdin.buffer.read(MAX_BYTES + 1),
                )
            elif args.action == "inspect":
                result = inspect(conn, args.org, args.job)
            else:
                result = unreferenced_sources(
                    conn, LocalBlobStore(Path(os.environ["FLOWDESK_SOURCE_ROOT"]))
                )
        print(json.dumps(result, default=str, sort_keys=True))
    except Exception as exc:
        raise SystemExit(f"Knowledge operator failed ({type(exc).__name__})") from None


if __name__ == "__main__":
    main()
