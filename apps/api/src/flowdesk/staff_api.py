"""Staff login, sessions, and organization membership management."""

import asyncio
import hashlib
import hmac
import secrets
from typing import Annotated, Literal
from uuid import UUID, uuid4

import psycopg
from fastapi import APIRouter, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from psycopg_pool import PoolTimeout, TooManyRequests
from pydantic import BaseModel, ConfigDict, Field
from redis.exceptions import RedisError
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Receive, Scope, Send

from .knowledge_limits import UPLOAD_PATH
from .staff_db import MEMBERS, actor_for, has_support_access, tenant_transaction, transaction
from .staff_security import (
    PASSWORDS,
    StaffError,
    forbidden,
    normalize_email,
    rate_limit,
    token_digest,
    unauthorized,
    verify_password,
)
from .support_policy import ROLE_CAPABILITIES
from .support_policy import Capability as SupportCapability

Role = Literal["administrator", "support"]
Grant = Literal["members:read"]
Capability = Literal["workspace:read", "members:read", "members:manage"]
MemberStatus = Literal["active", "revoked"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class ErrorDetails(BaseModel):
    code: str
    message: str
    request_id: str


class ErrorEnvelope(BaseModel):
    error: ErrorDetails


class Login(Input):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=128, repr=False)


class Csrf(BaseModel):
    csrf_token: str


class StaffSession(Csrf):
    user_id: UUID
    email: str


class Organization(BaseModel):
    org_id: UUID
    slug: str
    name: str
    timezone: str
    member_id: UUID
    role: Role
    capabilities: list[Capability]
    permission_revision: int


class Workspace(Organization):
    support_capabilities: list[SupportCapability]


class Organizations(BaseModel):
    items: list[Organization]


class Membership(BaseModel):
    id: UUID
    user_id: UUID
    role: Role
    grants: list[Grant]
    status: MemberStatus
    permission_revision: int


class RosterMember(Membership):
    assignment_eligible: bool | None


class MembershipPage(BaseModel):
    items: list[RosterMember]
    next_cursor: UUID | None


class MemberGrant(Input):
    role: Role
    grants: list[Grant] = Field(default_factory=list, max_length=1)


class MemberCreate(MemberGrant):
    user_id: UUID


class MemberEdit(MemberGrant):
    status: MemberStatus
    permission_revision: int = Field(ge=1, le=9_223_372_036_854_775_807)


def failure(request_id: str, error: StaffError) -> JSONResponse:
    headers = {"Cache-Control": "no-store", "X-Request-ID": request_id}
    if error.retry_after is not None:
        headers["Retry-After"] = str(error.retry_after)
    payload = ErrorEnvelope(
        error=ErrorDetails(code=error.code, message=error.message, request_id=request_id)
    )
    return JSONResponse(payload.model_dump(), status_code=error.status, headers=headers)


class StaffBoundary:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send):
        if scope["type"] != "http" or not scope["path"].startswith("/api/v1/"):
            await self.app(scope, receive, send)
            return
        request_id = str(uuid4())
        scope.setdefault("state", {})["request_id"] = request_id
        raw_upload = scope["method"] == "POST" and UPLOAD_PATH.fullmatch(scope["path"])
        if raw_upload and scope.get("raw_path", b"") != scope["path"].encode("ascii"):
            await failure(request_id, StaffError(404, "not_found", "Resource not found."))(
                scope, receive, send
            )
            return
        if scope["method"] in {"POST", "PATCH", "DELETE"} and not raw_upload:
            body = bytearray()
            try:
                async with asyncio.timeout(4):
                    while True:
                        message = await receive()
                        if message["type"] == "http.disconnect":
                            return
                        chunk = message.get("body", b"")
                        if len(body) + len(chunk) > 4096:
                            raise StaffError(
                                413, "body_too_large", "Request body exceeds 4096 bytes."
                            )
                        body.extend(chunk)
                        if not message.get("more_body"):
                            break
            except StaffError as exc:
                await failure(request_id, exc)(scope, receive, send)
                return
            except TimeoutError:
                await failure(
                    request_id,
                    StaffError(408, "body_timeout", "Request body took too long to arrive."),
                )(scope, receive, send)
                return
            original_receive = receive
            replayed = False

            async def receive():
                nonlocal replayed
                if replayed:
                    return await original_receive()
                replayed = True
                return {"type": "http.request", "body": bytes(body), "more_body": False}

        async def send_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store"
                headers["X-Request-ID"] = request_id
            await send(message)

        await self.app(scope, receive, send_headers)


def install_staff(app):
    app.add_middleware(StaffBoundary)

    async def staff_error(request: Request, error: StaffError):
        return failure(request.state.request_id, error)

    async def validation(request: Request, _: RequestValidationError):
        return failure(
            getattr(request.state, "request_id", str(uuid4())),
            StaffError(422, "invalid_request", "Request did not meet the API contract."),
        )

    async def unavailable(request: Request, _: Exception):
        return failure(
            request.state.request_id,
            StaffError(503, "identity_unavailable", "Identity service is temporarily unavailable."),
        )

    app.add_exception_handler(StaffError, staff_error)
    app.add_exception_handler(RequestValidationError, validation)
    for problem in (psycopg.Error, PoolTimeout, TooManyRequests, RedisError):
        app.add_exception_handler(problem, unavailable)
    app.include_router(router)


router = APIRouter(
    prefix="/api/v1",
    responses={
        401: {"model": ErrorEnvelope},
        403: {"model": ErrorEnvelope},
        404: {"model": ErrorEnvelope},
        413: {"model": ErrorEnvelope},
        422: {"model": ErrorEnvelope},
        503: {"model": ErrorEnvelope},
    },
)


def origin_check(request: Request):
    if request.headers.getlist("origin") != [request.app.state.staff.origin]:
        raise forbidden()


def session_token(request: Request):
    return request.cookies.get(request.app.state.staff.session_cookie)


def require_session_csrf(request: Request):
    origin_check(request)
    raw = session_token(request)
    if token_digest(raw) is None:
        raise unauthorized()
    values = request.headers.getlist("x-csrf-token")
    expected = request.app.state.staff.signature("session", raw)
    if len(values) != 1 or not hmac.compare_digest(expected.encode(), values[0].encode()):
        raise forbidden()
    return token_digest(raw)


def set_cookie(response: Response, cfg, key: str, value: str, max_age: int):
    response.set_cookie(
        key, value, max_age=max_age, path="/", secure=cfg.secure, httponly=True, samesite="lax"
    )


def session_payload(cfg, actor, raw: str):
    return StaffSession(**actor, csrf_token=cfg.signature("session", raw))


@router.get("/auth/csrf", operation_id="authCsrf")
async def prelogin_csrf(request: Request, response: Response) -> Csrf:
    cfg = request.app.state.staff
    proof = cfg.prelogin()
    set_cookie(response, cfg, cfg.prelogin_cookie, proof, 300)
    return Csrf(csrf_token=proof)


@router.post("/auth/login", operation_id="authLogin", responses={429: {"model": ErrorEnvelope}})
async def login(data: Login, request: Request, response: Response) -> StaffSession:
    origin_check(request)
    state = request.app.state
    cfg = state.staff
    proofs = request.headers.getlist("x-csrf-token")
    if len(proofs) != 1 or not cfg.valid_prelogin(
        request.cookies.get(cfg.prelogin_cookie), proofs[0]
    ):
        raise forbidden()
    try:
        email = normalize_email(data.email)
        if len(data.password.encode()) > 512:
            raise ValueError("oversized password")
    except (ValueError, UnicodeError):
        raise unauthorized() from None
    await rate_limit(state.redis, cfg, state.namespace, email)
    async with transaction(state.staff_pool) as conn:
        candidate = await (
            await conn.execute("SELECT * FROM flowdesk_api.login_verifier(%s)", (email,))
        ).fetchone()
    verifier = candidate["verifier"] if candidate else state.dummy_verifier
    async with state.password_slots:
        verified = await run_in_threadpool(verify_password, verifier, data.password)
        if not verified or candidate is None:
            raise unauthorized()
        updated = (
            await run_in_threadpool(PASSWORDS.hash, data.password)
            if PASSWORDS.check_needs_rehash(verifier)
            else None
        )

    raw = secrets.token_urlsafe(32)
    digest = hashlib.sha256(raw.encode()).digest()
    async with transaction(state.staff_pool) as conn:
        result = await (
            await conn.execute(
                "SELECT flowdesk_api.issue_session(%s,%s,%s,%s,%s,%s,%s,%s) AS issued",
                (
                    candidate["user_id"],
                    verifier,
                    updated,
                    uuid4(),
                    digest,
                    token_digest(session_token(request)),
                    cfg.idle,
                    cfg.absolute,
                ),
            )
        ).fetchone()
        if not result["issued"]:
            raise unauthorized()

    set_cookie(response, cfg, cfg.session_cookie, raw, cfg.absolute)
    set_cookie(response, cfg, cfg.prelogin_cookie, "", 0)
    return session_payload(cfg, {"user_id": candidate["user_id"], "email": email}, raw)


@router.get("/auth/session", operation_id="authSession")
async def current_session(request: Request) -> StaffSession:
    raw = session_token(request)
    digest = token_digest(raw)
    state = request.app.state
    async with transaction(state.staff_pool) as conn:
        actor = await actor_for(conn, digest)
    return session_payload(state.staff, actor, raw)


@router.post("/auth/activity", operation_id="authActivity", status_code=204)
async def renew_activity(request: Request):
    digest = require_session_csrf(request)
    state = request.app.state
    async with transaction(state.staff_pool) as conn:
        await actor_for(conn, digest)
        await conn.execute("SELECT flowdesk_api.touch_session(%s, %s)", (digest, state.staff.idle))


@router.post("/auth/logout", operation_id="authLogout", status_code=204)
async def logout(request: Request, response: Response):
    digest = require_session_csrf(request)
    async with transaction(request.app.state.staff_pool) as conn:
        await actor_for(conn, digest)
        await conn.execute("SELECT flowdesk_api.revoke_session(%s)", (digest,))
    cfg = request.app.state.staff
    set_cookie(response, cfg, cfg.session_cookie, "", 0)


def organization(row) -> Organization:
    capabilities = ["workspace:read"]
    if row["role"] == "administrator":
        capabilities.extend(["members:read", "members:manage"])
    else:
        capabilities.extend(row["grants"])
    return Organization(**row, capabilities=capabilities)


@router.get("/organizations", operation_id="authOrganizations")
async def organizations(request: Request) -> Organizations:
    digest = token_digest(session_token(request))
    async with transaction(request.app.state.staff_pool) as conn:
        await actor_for(conn, digest)
        rows = await (
            await conn.execute("SELECT * FROM flowdesk_api.staff_orgs(%s, NULL)", (digest,))
        ).fetchall()
    return Organizations(items=[organization(row) for row in rows])


def tenant(request: Request, org: str):
    return tenant_transaction(
        request.app.state.staff_pool, token_digest(session_token(request)), org
    )


Org = Annotated[str, Field(min_length=1, max_length=63, pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$")]


@router.get("/orgs/{org}", operation_id="authOrganization")
async def workspace(org: Org, request: Request) -> Workspace:
    async with tenant(request, org) as (conn, _, row):
        active = await has_support_access(conn, row["org_id"], row["member_id"])
        capabilities = sorted(ROLE_CAPABILITIES[row["role"]]) if active else []
        return Workspace(**organization(row).model_dump(), support_capabilities=capabilities)


@router.get("/orgs/{org}/memberships", operation_id="authMemberships")
async def memberships(
    org: Org,
    request: Request,
    after: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> MembershipPage:
    async with tenant(request, org) as (conn, _, row):
        if "members:read" not in organization(row).capabilities:
            raise forbidden()
        may_assign = SupportCapability.TICKETS_ASSIGN in ROLE_CAPABILITIES[row["role"]]
        may_assign = may_assign and await has_support_access(conn, row["org_id"], row["member_id"])
        rows = await (
            await conn.execute(
                "SELECT m.*, CASE WHEN %s THEN flowdesk_support.eligible_assignee(m.id) END "
                "AS assignment_eligible FROM ("
                + MEMBERS
                + " AND (%s::uuid IS NULL OR id > %s) ORDER BY id LIMIT %s) AS m ORDER BY m.id",
                (may_assign, row["org_id"], after, after, limit + 1),
            )
        ).fetchall()
    return MembershipPage(
        items=[RosterMember(**item) for item in rows[:limit]],
        next_cursor=rows[limit - 1]["id"] if len(rows) > limit else None,
    )


async def manage(org: str, request: Request, member_id: UUID, data: MemberCreate | MemberEdit):
    digest = require_session_csrf(request)
    async with tenant(request, org) as (conn, _, row):
        if "members:manage" not in organization(row).capabilities:
            raise forbidden()
        if data.role == "administrator" and data.grants:
            raise StaffError(422, "invalid_grants", "Unexpected capability grant.")
        creating = isinstance(data, MemberCreate)
        result = await (
            await conn.execute(
                "SELECT flowdesk_api.manage_membership(%s,%s,%s,%s,%s,%s,%s) AS outcome",
                (
                    digest,
                    member_id,
                    data.user_id if creating else None,
                    data.role,
                    data.grants,
                    "active" if creating else data.status,
                    None if creating else data.permission_revision,
                ),
            )
        ).fetchone()
        match result["outcome"]:
            case "ok":
                item = await (
                    await conn.execute(MEMBERS + " AND id = %s", (row["org_id"], member_id))
                ).fetchone()
                return Membership(**item)
            case "denied":
                raise forbidden()
            case "missing":
                raise StaffError(
                    404, "not_found", "Membership or eligible staff account not found."
                )
            case "stale":
                raise StaffError(409, "stale_revision", "Membership revision changed.")
            case _:
                raise StaffError(
                    409, "membership_conflict", "Membership change conflicts with current state."
                )


@router.post(
    "/orgs/{org}/memberships",
    operation_id="authAddMembership",
    status_code=201,
    responses={409: {"model": ErrorEnvelope}},
)
async def add_membership(
    org: Org, data: MemberCreate, request: Request, response: Response
) -> Membership:
    member = await manage(org, request, uuid4(), data)
    response.headers["Location"] = f"/api/v1/orgs/{org}/memberships/{member.id}"
    return member


@router.patch(
    "/orgs/{org}/memberships/{member_id}",
    operation_id="authEditMembership",
    responses={409: {"model": ErrorEnvelope}},
)
async def edit_membership(
    org: Org, member_id: UUID, data: MemberEdit, request: Request
) -> Membership:
    return await manage(org, request, member_id, data)


@router.get("/orgs/{org}/memberships/{member_id}", operation_id="authMembership")
async def read_membership(org: Org, member_id: UUID, request: Request) -> Membership:
    async with tenant(request, org) as (conn, _, row):
        if "members:read" not in organization(row).capabilities:
            raise forbidden()
        item = await (
            await conn.execute(MEMBERS + " AND id = %s", (row["org_id"], member_id))
        ).fetchone()
        if item is None:
            raise StaffError(404, "not_found", "Membership not found.")
        return Membership(**item)
