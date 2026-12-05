"""CP02-C HTTP boundary for submit-only intake and internal staff support."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Header, Query, Request, Response

from . import support_db as repo
from . import support_queries as queries
from . import support_service as service
from .staff_api import ErrorEnvelope, Org, require_session_csrf, session_token
from .staff_security import StaffError, forbidden, token_digest
from .support_cursor import Cursor
from .support_models import (
    Accepted,
    Assignment,
    ContactQuery,
    Intake,
    MessageCreate,
    MessageView,
    NoteCreate,
    OrderDetail,
    OrderQuery,
    OrderView,
    Page,
    Pagination,
    TicketCreate,
    TicketEdit,
    TicketQuery,
    TicketView,
)

ERRORS = {code: {"model": ErrorEnvelope} for code in (400, 401, 403, 404, 408, 413, 422, 503)}
base = "/orgs/{org}"
ticket_path = base + "/tickets/{ticket_id}"
router = APIRouter(prefix="/api/v1", responses=ERRORS)
public_router = APIRouter(
    prefix="/api/v1",
    responses={
        code: {"model": ErrorEnvelope} for code in (400, 403, 404, 408, 409, 413, 422, 429, 503)
    },
)
CSRF = {"name": "X-CSRF-Token", "in": "header", "required": True, "schema": {"type": "string"}}
ORIGIN = {"name": "Origin", "in": "header", "required": True, "schema": {"type": "string"}}
MATCH = {"name": "If-Match", "in": "header", "required": True, "schema": {"type": "string"}}
WRITE = {"parameters": [CSRF, ORIGIN]}
CONDITIONAL = {"parameters": [CSRF, ORIGIN, MATCH]}
ETAG = {
    "ETag": {"description": "Strong validator for this scoped ticket", "schema": {"type": "string"}}
}
LOCATION = {
    "Location": {"description": "Relative staff resource path", "schema": {"type": "string"}}
}
TICKET_ERRORS = {code: {"model": ErrorEnvelope} for code in (412, 428)}

RetryKey = Annotated[
    str,
    Header(
        alias="Idempotency-Key",
        max_length=36,
        pattern=(r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$"),
        description="Use one canonical lowercase UUIDv4 per submission and reuse it on retry.",
    ),
]


def staff(request: Request, org: str, permission: service.Capability, *, write=False, fence=True):
    digest = require_session_csrf(request) if write else token_digest(session_token(request))
    return service.staff_scope(
        request.app.state.staff_pool, digest, org, permission, write=write and fence
    )


def cursor_for(request: Request, scope, endpoint, sort, query):
    filters = query.model_dump(mode="json", exclude={"cursor", "limit"})
    return Cursor(request.app.state.staff, scope.org_id, endpoint, sort, filters)


def page(items, limit, cursor, key):
    visible = items[:limit]
    return Page(
        items=visible,
        next_cursor=(
            cursor.encode(key(visible[-1]), visible[-1].id) if len(items) > limit else None
        ),
    )


def if_match(request: Request):
    values = request.headers.getlist("if-match")
    if len(values) > 1:
        raise StaffError(400, "invalid_precondition", "Expected one strong ticket ETag.")
    return values[0] if values else None


@public_router.post(
    "/intake/{org}",
    operation_id="supportIntake",
    responses={
        429: {"model": ErrorEnvelope, "headers": {"Retry-After": {"schema": {"type": "integer"}}}}
    },
)
async def intake(org: Org, data: Intake, key: RetryKey, request: Request) -> Accepted:
    if request.headers.getlist("idempotency-key") != [key]:
        raise StaffError(400, "invalid_intake_key", "Expected one submission key.")
    origins = request.headers.getlist("origin")
    if origins and origins != [request.app.state.staff.origin]:
        raise forbidden()
    await service.submit_public(request.app.state, org, key, data)
    return Accepted()


@router.get(base + "/tickets", operation_id="supportTickets")
async def tickets(
    org: Org, query: Annotated[TicketQuery, Query()], request: Request
) -> Page[TicketView]:
    async with staff(request, org, service.Capability.TICKETS_READ) as scope:
        cursor = cursor_for(request, scope, "tickets", "updated_at,id:desc", query)
        found = await queries.ticket_page(scope, query, cursor.time_key(query.cursor))
        return page(found, query.limit, cursor, lambda item: item.updated_at)


@router.post(
    base + "/tickets",
    operation_id="supportCreateTicket",
    status_code=201,
    openapi_extra=WRITE,
    responses={201: {"headers": LOCATION | ETAG}},
)
async def create_ticket(
    org: Org, data: TicketCreate, request: Request, response: Response
) -> TicketView:
    async with staff(request, org, service.Capability.TICKETS_CREATE, write=True) as scope:
        ticket = await service.staff_create_ticket(scope, data)
        response.headers["Location"] = f"/api/v1/orgs/{org}/tickets/{ticket.id}"
        response.headers["ETag"] = service.ticket_etag(scope, ticket)
    return ticket


@router.get(ticket_path, operation_id="supportTicket", responses={200: {"headers": ETAG}})
async def ticket(org: Org, ticket_id: UUID, request: Request, response: Response) -> TicketView:
    async with staff(request, org, service.Capability.TICKETS_READ) as scope:
        current = queries.ticket_view(await service.ticket_required(scope, ticket_id))
        response.headers["ETag"] = service.ticket_etag(scope, current)
        return current


@router.patch(
    ticket_path,
    operation_id="supportUpdateTicket",
    openapi_extra=CONDITIONAL,
    responses={200: {"headers": ETAG}} | TICKET_ERRORS,
)
async def update_ticket(
    org: Org, ticket_id: UUID, data: TicketEdit, request: Request, response: Response
) -> TicketView:
    async with staff(
        request, org, service.Capability.TICKETS_UPDATE, write=True, fence=False
    ) as scope:
        change = (
            repo.StatusChange(status=data.status)
            if data.status is not None
            else repo.PriorityChange(priority=data.priority)
        )
        current = await service.staff_transition(scope, ticket_id, if_match(request), change)
        response.headers["ETag"] = service.ticket_etag(scope, current)
    return current


@router.post(
    ticket_path + "/assignments",
    operation_id="supportAssignTicket",
    openapi_extra=CONDITIONAL,
    responses={200: {"headers": ETAG}} | TICKET_ERRORS,
)
async def assign_ticket(
    org: Org, ticket_id: UUID, data: Assignment, request: Request, response: Response
) -> TicketView:
    async with staff(
        request, org, service.Capability.TICKETS_ASSIGN, write=True, fence=False
    ) as scope:
        current = await service.staff_transition(
            scope, ticket_id, if_match(request), repo.AssignmentChange(assignee_id=data.assignee_id)
        )
        response.headers["ETag"] = service.ticket_etag(scope, current)
    return current


async def history(org, ticket_id, query, request, kind, capability):
    async with staff(request, org, capability) as scope:
        await service.ticket_required(scope, ticket_id)
        events = kind == "events"
        sort = "revision,id:asc" if events else "created_at,id:asc"
        cursor = cursor_for(request, scope, f"{kind}/{ticket_id}", sort, query)
        after = cursor.revision_key(query.cursor) if events else cursor.time_key(query.cursor)
        found = await queries.timeline(scope, ticket_id, kind, query.limit, after)
        return page(
            found,
            query.limit,
            cursor,
            lambda item: item.ticket_revision if events else item.created_at,
        )


@router.get(ticket_path + "/messages", operation_id="supportMessages")
async def messages(
    org: Org, ticket_id: UUID, query: Annotated[Pagination, Query()], request: Request
) -> Page[MessageView]:
    return await history(
        org, ticket_id, query, request, "messages", service.Capability.MESSAGES_READ
    )


@router.post(
    ticket_path + "/messages",
    operation_id="supportRecordReply",
    status_code=201,
    openapi_extra=WRITE,
)
async def local_reply(
    org: Org, ticket_id: UUID, data: MessageCreate, request: Request
) -> MessageView:
    async with staff(request, org, service.Capability.MESSAGES_WRITE, write=True) as scope:
        return await service.staff_append(scope, ticket_id, data.body, note=False)


@router.get(ticket_path + "/notes", operation_id="supportNotes")
async def notes(
    org: Org, ticket_id: UUID, query: Annotated[Pagination, Query()], request: Request
) -> Page[repo.Note]:
    return await history(org, ticket_id, query, request, "notes", service.Capability.NOTES_READ)


@router.post(
    ticket_path + "/notes", operation_id="supportAddNote", status_code=201, openapi_extra=WRITE
)
async def note(org: Org, ticket_id: UUID, data: NoteCreate, request: Request) -> repo.Note:
    async with staff(request, org, service.Capability.NOTES_WRITE, write=True) as scope:
        return await service.staff_append(scope, ticket_id, data.body, note=True)


@router.get(ticket_path + "/events", operation_id="supportEvents")
async def events(
    org: Org, ticket_id: UUID, query: Annotated[Pagination, Query()], request: Request
) -> Page[repo.Event]:
    return await history(org, ticket_id, query, request, "events", service.Capability.EVENTS_READ)


@router.get(base + "/customers", operation_id="supportCustomers")
async def customers(
    org: Org, query: Annotated[ContactQuery, Query()], request: Request
) -> Page[repo.Customer]:
    async with staff(request, org, service.Capability.CUSTOMERS_READ) as scope:
        cursor = cursor_for(request, scope, "customers", "id:asc", query)
        point = cursor.decode(query.cursor)
        found = await queries.customer_page(
            scope, query.email, query.limit, point[1] if point else None
        )
        return page(found, query.limit, cursor, lambda item: item.id)


@router.get(base + "/customers/{customer_id}", operation_id="supportCustomer")
async def customer(org: Org, customer_id: UUID, request: Request) -> repo.Customer:
    async with staff(request, org, service.Capability.CUSTOMERS_READ) as scope:
        result = await repo.get_customer(scope, customer_id)
        if result is None:
            raise service.not_found()
        return result


@router.get(base + "/orders", operation_id="supportOrders")
async def orders(
    org: Org, query: Annotated[OrderQuery, Query()], request: Request
) -> Page[OrderView]:
    async with staff(request, org, service.Capability.ORDERS_READ) as scope:
        cursor = cursor_for(request, scope, "orders", "created_at,id:desc", query)
        found = await queries.orders_page(scope, query, cursor.time_key(query.cursor))
        return page(found, query.limit, cursor, lambda item: item.created_at)


@router.get(base + "/orders/{order_id}", operation_id="supportOrder")
async def order(org: Org, order_id: UUID, request: Request) -> OrderDetail:
    async with staff(request, org, service.Capability.ORDERS_READ) as scope:
        return await service.order_details(scope, order_id)
