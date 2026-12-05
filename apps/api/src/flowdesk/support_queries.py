"""Parameterized CP02-C repositories on the existing support scope."""

from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from psycopg import sql

from . import support_db as repo
from .support_models import (
    CustomerClaim,
    MessageView,
    OrderQuery,
    OrderView,
    TicketQuery,
    TicketView,
)

TimeKey = tuple[datetime, UUID]
HistoryKey = tuple[datetime | int, UUID]
History = Literal["messages", "notes", "events"]
ORDER_FIELDS = """
    id, customer_id, order_number, currency, currency_exponent, total_minor, status, created_at
"""


def ticket_view(ticket: repo.Ticket) -> TicketView:
    return TicketView(
        **ticket.model_dump(), identity_state="staff_linked" if ticket.customer_id else "unverified"
    )


async def ticket_page(scope: repo.SupportScope, query: TicketQuery, after: TimeKey | None):
    cursor_at, cursor_id = after or (None, None)
    result = await scope.conn.execute(
        sql.SQL("""
            SELECT {} FROM flowdesk_support.tickets
            WHERE org_id = %s AND (%s::text IS NULL OR status = %s)
              AND (%s::text IS NULL OR priority = %s)
              AND (%s::uuid IS NULL OR assignee_id = %s)
              AND (NOT %s OR assignee_id IS NULL)
              AND (%s::timestamptz IS NULL OR (updated_at, id) < (%s, %s))
            ORDER BY updated_at DESC, id DESC LIMIT %s
        """).format(repo.TICKET_FIELDS),
        (
            scope.org_id,
            query.status,
            query.status,
            query.priority,
            query.priority,
            query.assignee_id,
            query.assignee_id,
            query.unassigned,
            cursor_at,
            cursor_at,
            cursor_id,
            query.limit + 1,
        ),
    )
    return [ticket_view(repo.Ticket(**row)) for row in await result.fetchall()]


async def write_ticket(scope: repo.SupportScope, subject: str, customer_id, priority):
    result = await scope.conn.execute(
        sql.SQL("""
            INSERT INTO flowdesk_support.tickets (org_id, id, subject, customer_id, priority)
            VALUES (%s, %s, %s, %s, %s) RETURNING {}
        """).format(repo.TICKET_FIELDS),
        (scope.org_id, uuid4(), subject, customer_id, priority),
    )
    ticket = repo.Ticket(**await result.fetchone())
    await scope.conn.execute(
        """INSERT INTO flowdesk_support.ticket_events
           (org_id, id, ticket_id, actor_id, event_type, ticket_revision, change)
           VALUES (%s, %s, %s, %s, 'created', 1, '{}'::jsonb)""",
        (scope.org_id, uuid4(), ticket.id, scope.member_id),
    )
    return ticket_view(ticket)


MESSAGE_FIELDS = sql.SQL(
    "id, author_id, direction, source, body, created_at, "
    "claimed_name, claimed_contact, claimed_order_number"
)
NOTE_FIELDS = sql.SQL("id, author_id, body, created_at")
EVENT_FIELDS = sql.SQL("id, actor_id, event_type, ticket_revision, change, created_at")
HISTORIES = {
    "messages": ("ticket_messages", MESSAGE_FIELDS, "created_at", sql.SQL("timestamptz")),
    "notes": ("internal_notes", NOTE_FIELDS, "created_at", sql.SQL("timestamptz")),
    "events": ("ticket_events", EVENT_FIELDS, "ticket_revision", sql.SQL("bigint")),
}


def message_view(row) -> MessageView:
    claim = (
        CustomerClaim(
            name=row["claimed_name"],
            contact=row["claimed_contact"],
            order_number=row["claimed_order_number"],
        )
        if row.get("claimed_contact") is not None
        else None
    )
    return MessageView(
        **row,
        claim=claim,
        delivery="not_attempted" if row["direction"] == "outbound" else "inbound_record",
    )


async def timeline(
    scope: repo.SupportScope, ticket_id: UUID, kind: History, limit: int, after: HistoryKey | None
):
    table, fields, key, key_type = HISTORIES[kind]
    before_key, before_id = after or (None, None)
    result = await scope.conn.execute(
        sql.SQL("""
            SELECT {fields} FROM {table}
            WHERE org_id = %s AND ticket_id = %s
              AND (%s::{key_type} IS NULL OR ({key}, id) > (%s, %s))
            ORDER BY {key}, id LIMIT %s
        """).format(
            fields=fields,
            table=sql.Identifier("flowdesk_support", table),
            key_type=key_type,
            key=sql.Identifier(key),
        ),
        (scope.org_id, ticket_id, before_key, before_key, before_id, limit + 1),
    )
    rows = await result.fetchall()
    if kind == "messages":
        return [message_view(row) for row in rows]
    if kind == "notes":
        return [repo.Note.model_validate(row) for row in rows]
    return [repo.Event.model_validate(row) for row in rows]


async def write_message(scope: repo.SupportScope, ticket_id: UUID, body: str) -> MessageView:
    row = await (
        await scope.conn.execute(
            """INSERT INTO flowdesk_support.ticket_messages
            (org_id, id, ticket_id, author_id, direction, source, body)
           VALUES (%s, %s, %s, %s, 'outbound', 'staff_local', %s)
           RETURNING id, author_id, direction, source, body, created_at""",
            (scope.org_id, uuid4(), ticket_id, scope.member_id, body),
        )
    ).fetchone()
    return message_view(row)


async def write_note(scope: repo.SupportScope, ticket_id: UUID, body: str) -> repo.Note:
    row = await (
        await scope.conn.execute(
            """INSERT INTO flowdesk_support.internal_notes (org_id, id, ticket_id, author_id, body)
           VALUES (%s, %s, %s, %s, %s) RETURNING id, author_id, body, created_at""",
            (scope.org_id, uuid4(), ticket_id, scope.member_id, body),
        )
    ).fetchone()
    return repo.Note.model_validate(row)


async def customer_page(
    scope: repo.SupportScope, contact: str | None, limit: int, after: UUID | None
):
    result = await scope.conn.execute(
        """SELECT id, display_name, contact_status, status FROM flowdesk_support.customers
           WHERE org_id = %s AND (%s::text IS NULL OR contact_email = %s)
             AND (%s::uuid IS NULL OR id > %s) ORDER BY id LIMIT %s""",
        (scope.org_id, contact, contact, after, after, limit + 1),
    )
    return [repo.Customer.model_validate(row) for row in await result.fetchall()]


async def orders_page(scope: repo.SupportScope, query: OrderQuery, after: TimeKey | None):
    cursor_at, cursor_id = after or (None, None)
    result = await scope.conn.execute(
        sql.SQL("""
            SELECT {} FROM flowdesk_support.orders
            WHERE org_id = %s AND (%s::text IS NULL OR order_number = %s)
              AND (%s::uuid IS NULL OR customer_id = %s)
              AND (%s::timestamptz IS NULL OR (created_at, id) < (%s, %s))
            ORDER BY created_at DESC, id DESC LIMIT %s
        """).format(sql.SQL(ORDER_FIELDS)),
        (
            scope.org_id,
            query.order_number,
            query.order_number,
            query.customer_id,
            query.customer_id,
            cursor_at,
            cursor_at,
            cursor_id,
            query.limit + 1,
        ),
    )
    return [OrderView.model_validate(row) for row in await result.fetchall()]


async def get_order(scope: repo.SupportScope, order_id: UUID) -> OrderView | None:
    result = await scope.conn.execute(
        sql.SQL("SELECT {} FROM flowdesk_support.orders WHERE org_id = %s AND id = %s").format(
            sql.SQL(ORDER_FIELDS)
        ),
        (scope.org_id, order_id),
    )
    row = await result.fetchone()
    return OrderView.model_validate(row) if row is not None else None
