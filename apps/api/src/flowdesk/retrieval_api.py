"""Staff policy retrieval and citation revalidation at the tenant effect boundary."""

import asyncio
import json
import math
import os
import re
from datetime import datetime
from pathlib import Path
from threading import BoundedSemaphore
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from .embedding import MAX_QUERY, SEMANTIC, EmbeddingError, provider
from .knowledge_api import SCHEMA, not_found, sql_value, verify_result
from .knowledge_parse import TOKEN
from .knowledge_source import PROFILE, digest
from .staff_api import ErrorEnvelope, Input, Org, require_session_csrf, session_token
from .staff_db import tenant_transaction
from .staff_security import StaffError, forbidden, token_digest
from .support_api import LOCATION, WRITE

ROOT = "/orgs/{org}/knowledge"
router = APIRouter(
    prefix="/api/v1",
    responses={code: {"model": ErrorEnvelope} for code in (401, 403, 404, 409, 422, 429, 503)},
)
SLOTS = BoundedSemaphore(2)
Scope = Literal["shipping", "returns", "general"]
RATE = """
local count = redis.call('INCR', KEYS[1])
if count == 1 then redis.call('EXPIRE', KEYS[1], 60) end
return count
"""


class Applicability(Input):
    scope: Scope
    locale: str = Field(pattern=r"^[a-z]{2}(?:-[A-Z]{2})?$", max_length=5)
    ticket_id: UUID | None = None


class RetrievalRequest(Applicability):
    query: str = Field(min_length=1, max_length=MAX_QUERY)
    limit: int = Field(default=8, ge=1, le=8)
    budget_tokens: int = Field(default=2500, ge=32, le=2500)


class CitationRequest(Applicability):
    profile: str = Field(max_length=65)
    version_id: UUID
    evidence_id: UUID
    checksum: str = Field(pattern=r"^[0-9a-f]{64}$")


class Citation(BaseModel):
    document_id: UUID
    version_id: UUID
    evidence_id: UUID
    title: str
    scope: Scope
    locale: str
    effective_from: datetime
    effective_until: datetime | None
    published_at: datetime
    source_page: int | None
    source_heading: str | None
    source_start: int
    source_end: int
    excerpt: str
    checksum: str
    profile: str
    similarity: float | None = None
    conflict_key: str | None = None


class Retrieval(BaseModel):
    status: Literal[
        "evidence",
        "no_eligible_policy",
        "insufficient_relevance",
        "budget_exhausted",
        "conflict",
    ]
    profile: str
    citations: list[Citation]
    count: int
    budget_limit: int
    budget_used: int
    budget_kind: Literal["model_tokens", "estimated_tokens"]
    truncated: bool


class ProfileSelection(Input):
    mode: Literal["offline", "semantic"]


class ProfileState(BaseModel):
    active_profile: str
    semantic_profile: str = SEMANTIC
    semantic_available: bool
    semantic_qualified: bool


class IndexAccepted(BaseModel):
    job_id: UUID


def qualified_threshold():
    """Read operator-owned evidence from the optional read-only qualification mount."""
    location = os.getenv("FLOWDESK_SEMANTIC_EVIDENCE")
    if not location:
        return None
    try:
        with Path(location).open("rb") as source:
            row = json.loads(source.read(65537))
        threshold = row["threshold"]
        metrics = row["metrics"]
        if (
            row["profile"] == SEMANTIC
            and row["revision"] == 1
            and re.fullmatch(r"[a-f0-9]{64}", row["dataset_sha256"])
            and re.fullmatch(r"[a-f0-9]{64}", row["corpus_sha256"])
            and type(threshold) in (float, int)
            and math.isfinite(threshold)
            and 0 <= threshold <= 1
            and metrics["answerable"] >= 20
            and metrics["unanswerable"] >= 5
            and metrics["hit_at_5"] >= 0.9
            and metrics["recall_at_5"] >= 0.85
            and metrics["abstention"] >= 0.85
            and metrics["citation_resolution"] == 1
            and all(metrics[key] == 0 for key in ("foreign", "stale", "mixed_profile", "failures"))
        ):
            return float(threshold)
    except (OSError, ValueError, UnicodeError, KeyError, TypeError):
        pass
    return None


def limited_embedding(profile, query):
    if not SLOTS.acquire(blocking=False):
        raise EmbeddingError("busy")
    try:
        return provider(profile).query(query)
    finally:
        SLOTS.release()


def unavailable(code):
    return StaffError(503, code, "Policy retrieval is temporarily unavailable.")


async def scope_profile(conn, proof, org, binding, ticket=None):
    profile = await sql_value(conn, f"SELECT {SCHEMA}.active_profile(%s,%s) AS value", (proof, org))
    if profile is None:
        raise forbidden()
    if ticket is not None:
        permitted = await sql_value(
            conn,
            "SELECT EXISTS (SELECT FROM flowdesk_support.tickets "
            "WHERE (org_id,id)=(%s,%s)) AS value",
            (binding["org_id"], ticket),
        )
        if not permitted:
            raise not_found()
    return profile


def citation(item, profile):
    if digest(item["excerpt"].encode()) != item["checksum"] or (
        len(item["excerpt"]) != item["source_end"] - item["source_start"]
    ):
        raise unavailable("evidence_integrity")
    return Citation(profile=profile, **item)


def overlaps(left, right):
    if left["version_id"] != right["version_id"]:
        return False
    shared = min(left["source_end"], right["source_end"]) - max(
        left["source_start"], right["source_start"]
    )
    return shared * 2 >= min(
        left["source_end"] - left["source_start"], right["source_end"] - right["source_start"]
    )


def select_evidence(items, profile, threshold, limit, budget):
    status = "no_eligible_policy" if not items else "insufficient_relevance"
    relevant = [item for item in items if item["similarity"] >= threshold]
    # A lower-ranked group can still appear as evidence. It does not get to
    # displace the strongest result or add below-threshold alternatives.
    leading_group = relevant[0]["conflict_key"] if relevant else None
    alternatives = {}
    if leading_group:
        for item in relevant:
            if item["conflict_key"] == leading_group:
                alternatives.setdefault(item["document_id"], item)
    ordered = list(alternatives.values()) + relevant if len(alternatives) > 1 else relevant
    chosen, used = [], 0
    truncated = len(items) == 64
    for item in ordered:
        if any(overlaps(item, prior) for prior in chosen):
            continue
        count = (
            item["tokens"]
            if profile == SEMANTIC
            else sum(1 for _ in TOKEN.finditer(item["excerpt"]))
        )
        if len(chosen) >= limit or used + count > budget:
            truncated = True
            continue
        chosen.append(item)
        used += count
    compared = {item["document_id"] for item in chosen if item["conflict_key"] == leading_group}
    if leading_group and len(compared) > 1:
        status = "conflict"
    elif chosen:
        status = "evidence"
    elif relevant:
        status = "budget_exhausted"
    return Retrieval(
        status=status,
        profile=profile,
        citations=[citation(item, profile) for item in chosen],
        count=len(chosen),
        budget_limit=budget,
        budget_used=used,
        budget_kind=provider(profile).budget_kind,
        truncated=truncated,
    )


@router.post(ROOT + "/retrievals", operation_id="knowledgeRetrieve", openapi_extra=WRITE)
async def retrieve(org: Org, data: RetrievalRequest, request: Request) -> Retrieval:
    proof = require_session_csrf(request)
    state = request.app.state
    async with tenant_transaction(state.staff_pool, proof, org) as (conn, _, binding):
        profile = await scope_profile(conn, proof, org, binding, data.ticket_id)
        rate_key = f"{state.namespace}:retrieval:{binding['org_id']}:{binding['member_id']}"
    if await state.redis.eval(RATE, 1, rate_key) > 90:
        raise StaffError(429, "retrieval_rate", "Policy retrieval rate exceeded.", 60)
    threshold = qualified_threshold() if profile == SEMANTIC else 0.2
    if threshold is None:
        raise unavailable("profile_unqualified")
    try:
        vector = await asyncio.to_thread(limited_embedding, profile, data.query.strip())
    except EmbeddingError as error:
        if str(error) in {"invalid_text", "query_token_limit"}:
            raise StaffError(
                422, "invalid_query", "The policy query exceeds the input contract."
            ) from None
        if str(error) == "busy":
            raise StaffError(429, "retrieval_busy", "Policy retrieval is busy.", 2) from None
        raise unavailable("embedding_unavailable") from None
    async with tenant_transaction(state.staff_pool, proof, org) as (conn, _, binding):
        if await scope_profile(conn, proof, org, binding, data.ticket_id) != profile:
            raise unavailable("profile_changed")
        result = await sql_value(
            conn,
            f"SELECT {SCHEMA}.rank_evidence(%s,%s,%s,%s,%s,%s) AS value",
            (proof, org, profile, data.scope, data.locale, json.dumps(vector, allow_nan=False)),
        )
        if result["result"] == "denied":
            raise forbidden()
        if result["result"] != "ok":
            raise unavailable(result["result"])
        return select_evidence(result["items"], profile, threshold, data.limit, data.budget_tokens)


@router.post(
    ROOT + "/citations/resolve", operation_id="knowledgeResolveCitation", openapi_extra=WRITE
)
async def resolve(org: Org, data: CitationRequest, request: Request) -> Citation:
    proof = require_session_csrf(request)
    async with tenant_transaction(request.app.state.staff_pool, proof, org) as (conn, _, binding):
        profile = await scope_profile(conn, proof, org, binding, data.ticket_id)
        if profile != data.profile:
            raise not_found()
        result = await sql_value(
            conn,
            f"SELECT {SCHEMA}.resolve_evidence(%s,%s,%s,%s,%s,%s,%s,%s) AS value",
            (
                proof,
                org,
                profile,
                data.scope,
                data.locale,
                data.version_id,
                data.evidence_id,
                data.checksum,
            ),
        )
        verify_result(result["result"])
        return citation(result["item"], profile)


async def semantic_ready():
    try:
        return await asyncio.to_thread(provider(SEMANTIC).ready)
    except EmbeddingError:
        return False


@router.get(ROOT + "/profile", operation_id="knowledgeRetrievalProfile")
async def profile_state(org: Org, request: Request) -> ProfileState:
    proof = token_digest(session_token(request))
    async with tenant_transaction(request.app.state.staff_pool, proof, org) as (conn, _, binding):
        active = await scope_profile(conn, proof, org, binding)
    return ProfileState(
        active_profile=active,
        semantic_available=await semantic_ready(),
        semantic_qualified=qualified_threshold() is not None,
    )


@router.post(
    ROOT + "/profile", operation_id="knowledgeSelectProfile", status_code=204, openapi_extra=WRITE
)
async def select_profile(org: Org, data: ProfileSelection, request: Request) -> Response:
    proof = require_session_csrf(request)
    pool = request.app.state.staff_pool
    async with tenant_transaction(pool, proof, org) as (_, _, binding):
        if binding["role"] != "administrator":
            raise forbidden()
    desired = PROFILE if data.mode == "offline" else SEMANTIC
    if desired == SEMANTIC:
        if qualified_threshold() is None:
            raise StaffError(
                409, "profile_unqualified", "Held-out qualification evidence is required."
            )
        if not await semantic_ready():
            raise unavailable("embedding_unavailable")
    async with tenant_transaction(pool, proof, org) as (conn, _, _):
        result = await sql_value(
            conn, f"SELECT {SCHEMA}.choose_profile(%s,%s,%s) AS value", (proof, org, desired)
        )
        verify_result(result)
    return Response(status_code=204)


@router.post(
    ROOT + "/versions/{version_id}/reindex",
    operation_id="knowledgeReindex",
    status_code=202,
    openapi_extra=WRITE,
    responses={202: {"headers": LOCATION}},
)
async def reindex(
    org: Org, version_id: UUID, request: Request, response: Response
) -> IndexAccepted:
    proof = require_session_csrf(request)
    pool = request.app.state.staff_pool
    async with tenant_transaction(pool, proof, org) as (_, _, binding):
        if binding["role"] != "administrator":
            raise forbidden()
    if not await semantic_ready():
        raise unavailable("embedding_unavailable")
    async with tenant_transaction(pool, proof, org) as (conn, _, _):
        result = await sql_value(
            conn, f"SELECT {SCHEMA}.request_reindex(%s,%s,%s) AS value", (proof, org, version_id)
        )
        verify_result(result["result"])
    accepted = IndexAccepted.model_validate(result)
    response.headers["Location"] = f"/api/v1/orgs/{org}/jobs/{accepted.job_id}"
    return accepted
