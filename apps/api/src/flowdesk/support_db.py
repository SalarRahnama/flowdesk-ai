"""Internal staff data access for CP02-B. HTTP and resource policy belong to CP02-C."""

from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from psycopg import AsyncConnection, sql
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool
from pydantic import BaseModel

from .staff_db import tenant_transaction

TicketStatus = Literal["open", "pending", "closed"]
TicketPriority = Literal["low", "normal", "high", "urgent"]


class Customer(BaseModel):
    id: UUID
    display_name: str
    contact_status: str
    status: str


class Ticket(BaseModel):
    id: UUID
    customer_id: UUID | None
    assignee_id: UUID | None
    subject: str
    status: TicketStatus
    priority: TicketPriority
    revision: int
    created_at: datetime
    updated_at: datetime


class Message(BaseModel):
    id: UUID
    author_id: UUID | None
    direction: str
    source: str
    body: str
    created_at: datetime


class Note(BaseModel):
    id: UUID
    author_id: UUID
    body: str
    created_at: datetime


class Event(BaseModel):
    id: UUID
    actor_id: UUID | None
    event_type: str
    ticket_revision: int
    change: dict[str, str | None]
    created_at: datetime


class Order(BaseModel):
    id: UUID
    customer_id: UUID
    order_number: str
    currency: str
    currency_exponent: int
    total_minor: int
    status: str


class OrderItem(BaseModel):
    id: UUID
    line_number: int
    sku: str
    description: str
    quantity: int
    unit_minor: int


class Fulfillment(BaseModel):
    id: UUID
    carrier: str | None
    tracking_ref: str | None
    status: str
    observed_at: datetime
    updated_at: datetime


@dataclass(frozen=True)
class SupportScope:
    conn: AsyncConnection = field(repr=False)
    digest: bytes = field(repr=False)
    org_id: UUID
    slug: str
    member_id: UUID
    permission_revision: int
    role: str


@asynccontextmanager
async def support_transaction(pool: AsyncConnectionPool, digest: bytes, slug: str):
    """Acquire one tenant-bound connection. Discard the scope when this context exits."""
    async with tenant_transaction(pool, digest, slug) as (conn, _, org):
        yield SupportScope(
            conn,
            digest,
            org["org_id"],
            slug,
            org["member_id"],
            org["permission_revision"],
            org["role"],
        )


def page_limit(limit: int) -> int:
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    return limit


async def get_customer(scope: SupportScope, customer_id: UUID) -> Customer | None:
    result = await scope.conn.execute(
        """SELECT id, display_name, contact_status, status FROM flowdesk_support.customers
           WHERE org_id = %s AND id = %s""",
        (scope.org_id, customer_id),
    )
    row = await result.fetchone()
    return Customer.model_validate(row) if row is not None else None


async def find_customers(
    scope: SupportScope, normalized_contact: str, limit: int = 50
) -> list[Customer]:
    result = await scope.conn.execute(
        """SELECT id, display_name, contact_status, status FROM flowdesk_support.customers
           WHERE org_id = %s AND contact_email = %s ORDER BY id LIMIT %s""",
        (scope.org_id, normalized_contact, page_limit(limit)),
    )
    return [Customer.model_validate(row) for row in await result.fetchall()]


TICKET_FIELDS = sql.SQL(
    "id, customer_id, assignee_id, subject, status, priority, revision, created_at, updated_at"
)
TICKET_BY_ID = sql.SQL(
    "SELECT {} FROM flowdesk_support.tickets WHERE org_id = %s AND id = %s"
).format(TICKET_FIELDS)


async def get_ticket(scope: SupportScope, ticket_id: UUID) -> Ticket | None:
    result = await scope.conn.execute(TICKET_BY_ID, (scope.org_id, ticket_id))
    row = await result.fetchone()
    return Ticket.model_validate(row) if row is not None else None


async def ticket_messages(scope: SupportScope, ticket_id: UUID, limit: int = 50) -> list[Message]:
    result = await scope.conn.execute(
        """SELECT id, author_id, direction, source, body, created_at
           FROM flowdesk_support.ticket_messages WHERE org_id = %s AND ticket_id = %s
           ORDER BY created_at, id LIMIT %s""",
        (scope.org_id, ticket_id, page_limit(limit)),
    )
    return [Message.model_validate(row) for row in await result.fetchall()]


async def internal_notes(scope: SupportScope, ticket_id: UUID, limit: int = 50) -> list[Note]:
    result = await scope.conn.execute(
        """SELECT id, author_id, body, created_at
           FROM flowdesk_support.internal_notes WHERE org_id = %s AND ticket_id = %s
           ORDER BY created_at, id LIMIT %s""",
        (scope.org_id, ticket_id, page_limit(limit)),
    )
    return [Note.model_validate(row) for row in await result.fetchall()]


async def ticket_events(scope: SupportScope, ticket_id: UUID, limit: int = 50) -> list[Event]:
    result = await scope.conn.execute(
        """SELECT id, actor_id, event_type, ticket_revision, change, created_at
           FROM flowdesk_support.ticket_events WHERE org_id = %s AND ticket_id = %s
           ORDER BY ticket_revision LIMIT %s""",
        (scope.org_id, ticket_id, page_limit(limit)),
    )
    return [Event.model_validate(row) for row in await result.fetchall()]


async def find_order(scope: SupportScope, order_number: str) -> Order | None:
    result = await scope.conn.execute(
        """SELECT id, customer_id, order_number, currency, currency_exponent, total_minor, status
           FROM flowdesk_support.orders WHERE org_id = %s AND order_number = %s""",
        (scope.org_id, order_number),
    )
    row = await result.fetchone()
    return Order.model_validate(row) if row is not None else None


async def order_items(scope: SupportScope, order_id: UUID, limit: int = 50) -> list[OrderItem]:
    result = await scope.conn.execute(
        """SELECT id, line_number, sku, description, quantity, unit_minor
           FROM flowdesk_support.order_items WHERE org_id = %s AND order_id = %s
           ORDER BY line_number LIMIT %s""",
        (scope.org_id, order_id, page_limit(limit)),
    )
    return [OrderItem.model_validate(row) for row in await result.fetchall()]


async def fulfillments(scope: SupportScope, order_id: UUID, limit: int = 50) -> list[Fulfillment]:
    result = await scope.conn.execute(
        """SELECT id, carrier, tracking_ref, status, observed_at, updated_at
           FROM flowdesk_support.fulfillments WHERE org_id = %s AND order_id = %s
           ORDER BY observed_at DESC, id DESC LIMIT %s""",
        (scope.org_id, order_id, page_limit(limit)),
    )
    return [Fulfillment.model_validate(row) for row in await result.fetchall()]


class AuthorityChanged(PermissionError):
    """The staff session or tenant authority changed before dispatch."""


class RevisionConflict(ValueError):
    """The expected ticket revision could not be matched."""


class StatusChange(BaseModel):
    status: TicketStatus


class PriorityChange(BaseModel):
    priority: TicketPriority


class AssignmentChange(BaseModel):
    assignee_id: UUID | None


async def has_support_access(scope: SupportScope) -> bool:
    record = await (
        await scope.conn.execute(
            """SELECT support_enabled FROM flowdesk_identity_data.organization_memberships
               WHERE org_id = %s AND id = %s AND status = 'active'""",
            (scope.org_id, scope.member_id),
        )
    ).fetchone()
    return record is not None and record["support_enabled"]


async def fence_support_authority(scope: SupportScope) -> None:
    authority = await (
        await scope.conn.execute(
            "SELECT * FROM flowdesk_support.lock_actor(%s, %s, %s)",
            (scope.digest, scope.org_id, scope.slug),
        )
    ).fetchone()
    if (
        authority is None
        or authority["member_id"] != scope.member_id
        or authority["permission_revision"] != scope.permission_revision
        or authority["role"] != scope.role
        or not await has_support_access(scope)
    ):
        raise AuthorityChanged("staff authority changed before ticket mutation")


async def transition_ticket(
    scope: SupportScope,
    ticket_id: UUID,
    expected_revision: int,
    change: StatusChange | PriorityChange | AssignmentChange,
) -> Ticket | None:
    """Commit one already-authorized staff transition with its event in the caller's transaction."""
    await fence_support_authority(scope)
    row = await (
        await scope.conn.execute(TICKET_BY_ID + sql.SQL(" FOR UPDATE"), (scope.org_id, ticket_id))
    ).fetchone()
    if row is None:
        return None
    if row["revision"] != expected_revision:
        raise RevisionConflict("ticket revision changed")

    match change:
        case StatusChange(status=value):
            column, event_type = "status", "status_changed"
            if row["status"] == "closed" and value not in {"open", "closed"}:
                raise ValueError("a closed ticket must reopen before pending")
        case PriorityChange(priority=value):
            column, event_type = "priority", "priority_changed"
        case AssignmentChange(assignee_id=value):
            column, event_type = "assignee_id", "assignment_changed"
            if value is not None:
                candidate = await (
                    await scope.conn.execute(
                        "SELECT flowdesk_support.eligible_assignee(%s) AS eligible",
                        (value,),
                    )
                ).fetchone()
                if not candidate["eligible"]:
                    raise ValueError("assignee must be an active enabled organization member")
        case _:
            raise TypeError("expected one supported ticket transition")

    old = row[column]
    if value == old:
        return Ticket.model_validate(row)
    updated = await (
        await scope.conn.execute(
            sql.SQL(
                "UPDATE flowdesk_support.tickets SET {} = %s, revision = revision + 1, "
                "updated_at = greatest(updated_at, statement_timestamp()) "
                "WHERE org_id = %s AND id = %s AND revision = %s RETURNING {}"
            ).format(sql.Identifier(column), TICKET_FIELDS),
            (value, scope.org_id, ticket_id, expected_revision),
        )
    ).fetchone()
    if updated is None:
        raise RevisionConflict("ticket revision changed")
    payload = Jsonb(
        {
            "from": str(old) if isinstance(old, UUID) else old,
            "to": str(value) if isinstance(value, UUID) else value,
        }
    )
    await scope.conn.execute(
        """INSERT INTO flowdesk_support.ticket_events
           (org_id, id, ticket_id, actor_id, event_type, ticket_revision, change)
           VALUES (%s, %s, %s, %s, %s, %s, %s)""",
        (
            scope.org_id,
            uuid4(),
            ticket_id,
            scope.member_id,
            event_type,
            updated["revision"],
            payload,
        ),
    )
    return Ticket.model_validate(updated)
