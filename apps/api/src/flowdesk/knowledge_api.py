"""Staff-only knowledge management over a bounded single-file upload protocol."""

import asyncio
import base64
import json
import logging
import os
import re
import time
import unicodedata
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request, Response
from psycopg.types.json import Jsonb
from pydantic import (
    AwareDatetime,
    BaseModel,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)
from starlette.requests import ClientDisconnect

from .knowledge_limits import UPLOAD_PATH
from .knowledge_parse import FORMATS, PDF, has_pdf_signature
from .knowledge_source import LocalBlobStore, SourceError, digest
from .staff_api import ErrorEnvelope, Input, Org, require_session_csrf, session_token
from .staff_db import tenant_transaction
from .staff_security import StaffError, forbidden, token_digest
from .support_api import LOCATION, WRITE, page
from .support_cursor import Cursor
from .support_models import Page, Pagination

logger = logging.getLogger(__name__)
SCHEMA = "flowdesk_knowledge"
DOCUMENTS = "/orgs/{org}/knowledge/documents"
DOCUMENT = DOCUMENTS + "/{document_id}"
VERSIONS = DOCUMENT + "/versions"
VERSION = VERSIONS + "/{version_id}"
JOB = "/orgs/{org}/jobs/{job_id}"
router = APIRouter(
    prefix="/api/v1",
    responses={
        code: {"model": ErrorEnvelope}
        for code in (400, 401, 403, 404, 408, 409, 413, 415, 422, 429, 503)
    },
)
UPLOAD = WRITE | {
    "requestBody": {
        "required": True,
        "content": {
            mime: {"schema": {"type": "string", "format": "binary"}} for mime, _ in FORMATS.values()
        },
    }
}
Capability = Literal[
    "knowledge:read",
    "knowledge:inspect",
    "knowledge:upload",
    "knowledge:publish",
    "knowledge:withdraw",
    "knowledge:jobs",
]
RetryKey = Annotated[
    str, Header(alias="Idempotency-Key", pattern=r"^[a-f0-9-]{36}$", min_length=36, max_length=36)
]
MetadataHeader = Annotated[
    str,
    Header(
        alias="X-Knowledge-Metadata",
        min_length=1,
        max_length=2048,
        description="Unpadded base64url UTF-8 JSON upload metadata",
    ),
]


class UploadMetadata(Input):
    title: str = Field(min_length=1, max_length=160)
    filename: str = Field(min_length=1, max_length=160)
    scope: Literal["shipping", "returns", "general"]
    locale: str = Field(pattern=r"^[a-z]{2}(?:-[A-Z]{2})?$", max_length=5)
    effective_from: AwareDatetime
    effective_until: AwareDatetime | None = None
    conflict_key: str | None = Field(default=None, pattern=r"^[a-z0-9][a-z0-9-]{0,62}$")

    @field_validator("title", "filename")
    @classmethod
    def safe_label(cls, value, info):
        value = unicodedata.normalize("NFC", value.strip())
        if not value or any(unicodedata.category(char).startswith("C") for char in value):
            raise ValueError("invalid display label")
        if info.field_name == "filename" and (
            value.startswith(".") or re.search(r'[/\\:"<>|?*]', value)
        ):
            raise ValueError("expected display basename")
        return value

    @model_validator(mode="after")
    def effective_interval(self):
        try:
            self.effective_from = self.effective_from.astimezone(UTC)
            if self.effective_until is not None:
                self.effective_until = self.effective_until.astimezone(UTC)
        except OverflowError:
            raise ValueError("invalid effective interval") from None
        if self.effective_until is not None and self.effective_until <= self.effective_from:
            raise ValueError("invalid effective interval")
        return self

    @field_validator("effective_from", "effective_until", mode="before")
    @classmethod
    def offset_timestamp(cls, value):
        if value is not None and (
            not isinstance(value, str)
            or not re.fullmatch(
                r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|[+-]\d{2}:\d{2})", value
            )
        ):
            raise ValueError("expected an offset ISO timestamp")
        return value


class AcceptedUpload(BaseModel):
    document_id: UUID
    version_id: UUID
    job_id: UUID


class KnowledgeVersionSummary(BaseModel):
    id: UUID
    version_number: int
    locale: str
    processing_state: Literal["pending", "staged", "failed"]
    published_at: datetime | None


class KnowledgeDocument(BaseModel):
    id: UUID
    uploader_id: UUID
    title: str
    policy_scope: str
    state: Literal["active", "withdrawn"]
    created_at: datetime
    updated_at: datetime
    withdrawn_at: datetime | None
    withdrawn_by: UUID | None
    current_version: KnowledgeVersionSummary | None
    latest_version: KnowledgeVersionSummary | None


class KnowledgeVersion(BaseModel):
    id: UUID
    document_id: UUID
    version_number: int
    mime_type: str
    source_name: str | None
    source_bytes: int
    source_checksum: str
    locale: str
    effective_from: datetime
    effective_until: datetime | None
    parser_revision: str
    chunk_revision: str
    embedding_profile: str
    processing_state: Literal["pending", "staged", "failed"]
    publication_state: Literal["unpublished", "current", "superseded", "withdrawn"]
    created_at: datetime
    processed_at: datetime | None
    published_at: datetime | None
    published_by: UUID | None
    withdrawn_at: datetime | None
    withdrawn_by: UUID | None
    ingest_job_id: UUID | None
    index_job_id: UUID | None
    semantic_index_ready: bool | None


class KnowledgeChunk(BaseModel):
    id: UUID
    ordinal: int
    source_start: int
    source_end: int
    source_heading: str | None
    source_page: int | None
    content: str
    checksum: str


class JobCompletion(BaseModel):
    chunk_count: int
    output_digest: str
    normalized_checksum: str | None
    normalized_chars: int | None


class IndexCompletion(BaseModel):
    unit_count: int
    source_manifest: str


class KnowledgeJob(BaseModel):
    id: UUID
    version_id: UUID
    document_id: UUID
    state: Literal["pending", "leased", "complete", "dead"]
    phase: Literal["queued", "processing", "retry", "finished"]
    attempts: int
    max_attempts: int
    failure_code: str | None
    created_at: datetime
    updated_at: datetime
    next_eligible_at: datetime | None
    completion: JobCompletion | IndexCompletion | None
    kind: str | None = None
    target_profile: str | None = None


def not_found():
    return StaffError(404, "not_found", "Knowledge resource not found.")


def quota():
    return StaffError(429, "knowledge_quota", "Knowledge upload capacity exceeded.", 5)


def metadata(request, key, header):
    if request.headers.getlist("idempotency-key") != [key] or (
        request.headers.getlist("x-knowledge-metadata") != [header]
    ):
        raise StaffError(
            400, "invalid_upload_headers", "Use one metadata header and submission key."
        )
    try:
        identity = UUID(key)
        if (
            identity.version != 4
            or str(identity) != key
            or not re.fullmatch(r"[a-zA-Z0-9_-]+", header)
        ):
            raise ValueError
        data = UploadMetadata.model_validate_json(
            base64.urlsafe_b64decode(header + "=" * (-len(header) % 4))
        )
        suffix = Path(data.filename).suffix.lower()
    except (ValueError, ValidationError, UnicodeError):
        raise StaffError(
            422, "invalid_upload_metadata", "Knowledge upload metadata is invalid."
        ) from None
    expected = FORMATS.get(suffix)
    if expected is None or request.headers.getlist("content-type") != [expected[0]]:
        raise StaffError(415, "unsupported_document", "File extension and media type must agree.")
    if request.headers.getlist("content-encoding"):
        raise StaffError(
            415, "unsupported_document", "Send the source bytes without content encoding."
        )
    return identity, data, expected


async def receive_upload(stream: AsyncIterator[bytes], limit: int, declared: list[str]) -> bytes:
    if declared and (len(declared) != 1 or not re.fullmatch(r"[0-9]{1,12}", declared[0])):
        raise StaffError(400, "invalid_content_length", "Expected one valid content length.")
    if declared and int(declared[0]) > limit:
        raise StaffError(413, "body_too_large", "Knowledge source exceeds the byte limit.")
    body = bytearray()
    try:
        async with asyncio.timeout(8):
            async for block in stream:
                if len(body) + len(block) > limit:
                    raise StaffError(
                        413, "body_too_large", "Knowledge source exceeds the byte limit."
                    )
                body.extend(block)
    except TimeoutError:
        raise StaffError(408, "body_timeout", "Knowledge source took too long to arrive.") from None
    except ClientDisconnect:
        raise StaffError(400, "upload_interrupted", "Knowledge upload was interrupted.") from None
    if declared and len(body) != int(declared[0]):
        raise StaffError(400, "invalid_content_length", "Content length did not match the body.")
    if not body:
        raise StaffError(422, "empty_source", "Supply a nonempty document.")
    return bytes(body)


def screen_upload(source, revision):
    if revision == PDF:
        if not has_pdf_signature(source):
            raise StaffError(
                415, "invalid_document_signature", "File does not have a supported PDF header."
            )
        return
    # Check format, not structure. Full normalization/extraction happens in the parser container.
    if has_pdf_signature(source) or re.search(rb"[\x00-\x08\x0b-\x0c\x0e-\x1f\x7f]", source):
        raise StaffError(
            415, "invalid_document_signature", "File does not have a supported text encoding."
        )
    try:
        source.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise StaffError(
            415, "invalid_document_signature", "File does not have a supported text encoding."
        ) from None


def request_hash(tenant, actor, document, data, checksum):
    envelope = [
        2,
        str(tenant),
        str(actor),
        "create" if document is None else "version",
        str(document) if document else None,
        data,
        checksum,
    ]
    return digest(
        json.dumps(envelope, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    )


async def sql_value(conn, query, params):
    return (await (await conn.execute(query, params)).fetchone())["value"]


async def authorize(conn, proof, org, capability: Capability):
    member = await sql_value(
        conn, f"SELECT {SCHEMA}.staff_actor(%s,%s,false) AS value", (proof, org)
    )
    if member is None:
        logger.info("knowledge_authority_denied capability=%s", capability)
        raise forbidden()
    return member


@asynccontextmanager
async def upload_slot(state, tenant):
    active = state.knowledge_uploads
    if sum(active.values()) >= state.knowledge_limits.active or active.get(tenant, 0) >= 2:
        raise quota()
    active[tenant] = active.get(tenant, 0) + 1
    try:
        yield
    finally:
        active[tenant] -= 1
        if not active[tenant]:
            del active[tenant]


async def write_source(store, tenant, source):
    task = asyncio.create_task(asyncio.to_thread(store.put, tenant, source))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        # Keep the transaction's maintenance fence until the already-running write ends.
        await asyncio.gather(task, return_exceptions=True)
        raise


def verify_result(result):
    if result in {"new", "replay", "accepted", "ok"}:
        return
    if result == "denied":
        raise forbidden()
    if result == "missing":
        raise not_found()
    if result == "quota":
        raise quota()
    raise StaffError(409, "knowledge_conflict", "Knowledge state or upload key conflicts.")


async def upload(request, response, org, key, header, document=None):
    started = time.monotonic()
    try:
        state = request.app.state
        if not UPLOAD_PATH.fullmatch(request.url.path):
            raise not_found()
        proof = require_session_csrf(request)
        key, data, (mime, revision) = metadata(request, key, header)
        async with tenant_transaction(state.staff_pool, proof, org) as (conn, _, binding):
            await authorize(conn, proof, org, "knowledge:upload")
            tenant = binding["org_id"]
        async with upload_slot(state, tenant):
            limits = state.knowledge_limits
            source = await receive_upload(
                request.stream(), limits.file_bytes, request.headers.getlist("content-length")
            )
            screen_upload(source, revision)
            checksum = digest(source)
            excluded = {"conflict_key"} if data.conflict_key is None else set()
            payload = data.model_dump(mode="json", exclude=excluded) | {
                "source_bytes": len(source),
                "mime": mime,
                "parser": revision,
            }
            store = LocalBlobStore(Path(os.environ["FLOWDESK_SOURCE_ROOT"]), limits.file_bytes)
            async with tenant_transaction(state.staff_pool, proof, org) as (conn, _, binding):
                if binding["org_id"] != tenant:
                    raise forbidden()
                member = await authorize(conn, proof, org, "knowledge:upload")
                fingerprint = request_hash(tenant, member, document, payload, checksum)
                arguments = (
                    proof,
                    org,
                    document,
                    key,
                    fingerprint,
                    Jsonb(payload),
                    limits.durable(),
                )
                result = await sql_value(
                    conn,
                    f"SELECT {SCHEMA}.prepare_upload(%s,%s,%s,%s,%s,%s,%s) AS value",
                    arguments,
                )
                verify_result(result["result"])
                if result["result"] == "new":
                    blob, verified = await write_source(store, tenant, source)
                    if verified != checksum:
                        raise SourceError("source_integrity")
                    result = await sql_value(
                        conn,
                        f"SELECT {SCHEMA}.accept_upload(%s,%s,%s,%s,%s,%s,%s,%s,%s) AS value",
                        (*arguments, blob, checksum),
                    )
                    verify_result(result["result"])
        accepted = AcceptedUpload.model_validate(result)
    except SourceError as error:
        logger.warning("knowledge_upload_storage_error class=%s", error.code)
        raise StaffError(
            503, "knowledge_storage_unavailable", "Knowledge storage is unavailable."
        ) from None
    except StaffError as error:
        logger.info("knowledge_upload_rejected class=%s", error.code)
        raise
    response.headers["Location"] = f"/api/v1/orgs/{org}/jobs/{accepted.job_id}"
    logger.info(
        "knowledge_upload result=%s job=%s parser=%s bytes=%d duration_ms=%d",
        result["result"],
        accepted.job_id,
        revision,
        len(source),
        round((time.monotonic() - started) * 1000),
    )
    return accepted


@router.post(
    DOCUMENTS,
    operation_id="knowledgeCreateDocument",
    status_code=202,
    openapi_extra=UPLOAD,
    responses={202: {"headers": LOCATION}},
)
async def create(
    org: Org, key: RetryKey, meta: MetadataHeader, request: Request, response: Response
) -> AcceptedUpload:
    return await upload(request, response, org, key, meta)


@router.post(
    VERSIONS,
    operation_id="knowledgeUploadVersion",
    status_code=202,
    openapi_extra=UPLOAD,
    responses={202: {"headers": LOCATION}},
)
async def new_version(
    org: Org,
    document_id: UUID,
    key: RetryKey,
    meta: MetadataHeader,
    request: Request,
    response: Response,
) -> AcceptedUpload:
    return await upload(request, response, org, key, meta, document_id)


async def inventory(
    request,
    org,
    view,
    model,
    document=None,
    identity=None,
    query=None,
    capability: Capability = "knowledge:read",
):
    proof = token_digest(session_token(request))
    async with tenant_transaction(request.app.state.staff_pool, proof, org) as (conn, _, binding):
        await authorize(conn, proof, org, capability)
        cursor = Cursor(
            request.app.state.staff,
            binding["org_id"],
            f"knowledge/{view}",
            "id:asc",
            {"document": str(document), "version": str(identity)},
        )
        after = cursor.decode(query.cursor) if query else None
        rows = await conn.execute(
            f"SELECT {SCHEMA}.workspace_inventory(%s,%s,%s,%s,%s,%s,%s) AS value",
            (
                proof,
                org,
                view,
                document,
                identity,
                after[1] if after else None,
                query.limit + 1 if query else 1,
            ),
        )
        items = [model.model_validate(row["value"]) for row in await rows.fetchall()]
        if query is None:
            if not items:
                raise not_found()
            return items[0]
        if document is not None and not items:
            lookup = await conn.execute(
                f"SELECT {SCHEMA}.read_inventory(%s,%s,%s,%s,%s,NULL,1) AS value",
                (
                    proof,
                    org,
                    "versions" if identity else "documents",
                    document if identity else None,
                    identity or document,
                ),
            )
            if await lookup.fetchone() is None:
                raise not_found()
        return page(items, query.limit, cursor, lambda item: item.id)


@router.get(DOCUMENTS, operation_id="knowledgeDocuments")
async def documents(
    org: Org, query: Annotated[Pagination, Query()], request: Request
) -> Page[KnowledgeDocument]:
    return await inventory(request, org, "documents", KnowledgeDocument, query=query)


@router.get(DOCUMENT, operation_id="knowledgeDocument")
async def document(org: Org, document_id: UUID, request: Request) -> KnowledgeDocument:
    return await inventory(request, org, "documents", KnowledgeDocument, identity=document_id)


@router.get(VERSIONS, operation_id="knowledgeVersions")
async def versions(
    org: Org, document_id: UUID, query: Annotated[Pagination, Query()], request: Request
) -> Page[KnowledgeVersion]:
    return await inventory(request, org, "versions", KnowledgeVersion, document_id, query=query)


@router.get(VERSION, operation_id="knowledgeVersion")
async def version(
    org: Org, document_id: UUID, version_id: UUID, request: Request
) -> KnowledgeVersion:
    return await inventory(request, org, "versions", KnowledgeVersion, document_id, version_id)


@router.get(VERSION + "/chunks", operation_id="knowledgeVersionChunks")
async def preview(
    org: Org,
    document_id: UUID,
    version_id: UUID,
    query: Annotated[Pagination, Query()],
    request: Request,
) -> Page[KnowledgeChunk]:
    return await inventory(
        request, org, "chunks", KnowledgeChunk, document_id, version_id, query, "knowledge:inspect"
    )


@router.get(JOB, operation_id="knowledgeJob")
async def job(org: Org, job_id: UUID, request: Request) -> KnowledgeJob:
    return await inventory(
        request, org, "job", KnowledgeJob, identity=job_id, capability="knowledge:jobs"
    )


async def lifecycle(request, org, document, version=None):
    proof = require_session_csrf(request)
    async with tenant_transaction(request.app.state.staff_pool, proof, org) as (conn, _, _):
        await authorize(conn, proof, org, "knowledge:publish" if version else "knowledge:withdraw")
        verify_result(
            await sql_value(
                conn,
                f"SELECT {SCHEMA}.change_publication(%s,%s,%s,%s) AS value",
                (proof, org, document, version),
            )
        )
    logger.info(
        "knowledge_%s document=%s version=%s",
        "publish" if version else "withdraw",
        document,
        version,
    )


@router.post(
    VERSION + "/publish",
    operation_id="knowledgePublishVersion",
    status_code=204,
    openapi_extra=WRITE,
)
async def publish(org: Org, document_id: UUID, version_id: UUID, request: Request) -> Response:
    await lifecycle(request, org, document_id, version_id)
    return Response(status_code=204)


@router.delete(
    DOCUMENT, operation_id="knowledgeWithdrawDocument", status_code=204, openapi_extra=WRITE
)
async def withdraw(org: Org, document_id: UUID, request: Request) -> Response:
    await lifecycle(request, org, document_id)
    return Response(status_code=204)
