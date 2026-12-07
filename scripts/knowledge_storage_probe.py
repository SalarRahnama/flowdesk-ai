"""Verify source integrity and orphan reporting in an owned disposable volume."""

import json
import os
import sys
import time
from pathlib import Path
from uuid import UUID

from sqlalchemy import text

from flowdesk.knowledge_operator import STORAGE_MAINTENANCE_LOCK, unreferenced_sources
from flowdesk.knowledge_source import MAX_UPLOAD_BYTES, LocalBlobStore, SourceError
from flowdesk.migrate import owner_engine
from flowdesk.settings import Settings

assert os.getenv("FLOWDESK_AUTH_MODE") == "test" and "-cp01-" in Settings.from_env().queue_namespace
version = UUID(sys.argv[1])
store = LocalBlobStore(Path(os.environ["FLOWDESK_SOURCE_ROOT"]), MAX_UPLOAD_BYTES)
db = owner_engine()
if len(sys.argv) == 3 and sys.argv[2] in {"hide", "restore"}:
    with db.begin() as writer:
        writer.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
        writer.execute(
            text("SELECT pg_advisory_xact_lock(:key)"), {"key": STORAGE_MAINTENANCE_LOCK}
        )
        key = writer.scalar(
            text(
                "SELECT blob_key FROM flowdesk_knowledge.knowledge_document_versions WHERE id=:id"
            ),
            {"id": version},
        )
        assert key is not None
        parked = f".{key}.part"
        origin, target = (key, parked) if sys.argv[2] == "hide" else (parked, key)
        with store.directory() as directory:
            os.link(
                origin, target, src_dir_fd=directory, dst_dir_fd=directory, follow_symlinks=False
            )
            os.unlink(origin, dir_fd=directory)
    raise SystemExit(0)
with db.begin() as writer:
    writer.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
    writer.execute(
        text("SELECT pg_advisory_xact_lock_shared(:key)"), {"key": STORAGE_MAINTENANCE_LOCK}
    )
    org, key, checksum = writer.execute(
        text("""SELECT org_id,blob_key,source_checksum
             FROM flowdesk_knowledge.knowledge_document_versions WHERE id=:id"""),
        {"id": version},
    ).one()
    orphan, orphan_checksum = store.put(org, b"Synthetic rolled back acceptance")
    with db.begin() as cleaner:
        cleaner.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
        try:
            unreferenced_sources(cleaner, store)
        except RuntimeError as error:
            assert str(error) == "source maintenance is busy"
        else:
            raise AssertionError("Orphan report raced with a source writer")
    assert store.read(org, key, checksum)
    for tenant, expected_sum, code in (
        (UUID(int=102), orphan_checksum, "invalid_blob_key"),
        (org, "0" * 64, "source_integrity"),
    ):
        try:
            store.read(tenant, orphan, expected_sum)
        except SourceError as error:
            assert error.code == code
        else:
            raise AssertionError("Invalid source reference accepted")
with db.begin() as cleaner:
    cleaner.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
    assert orphan not in unreferenced_sources(cleaner, store)
    cutoff = time.time() - 90_000
    with store.directory() as directory:
        for item in (key, orphan):
            os.utime(item, (cutoff, cutoff), dir_fd=directory, follow_symlinks=False)
    candidates = unreferenced_sources(cleaner, store)
    assert orphan in candidates and key not in candidates
    assert store.read(org, key, checksum)
print(
    json.dumps(
        {
            "maintenance_writer_fence": True,
            "old_orphan_reported": True,
            "fresh_blob_grace": True,
            "referenced_blob_excluded": True,
            "foreign_and_bad_checksum_denied": True,
        }
    )
)
