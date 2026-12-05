"""Metadata for the CP02-B support and commerce tables."""

import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB, UUID

from .identity_schema import memberships, organizations, times, timestamp

SCHEMA = "flowdesk_support"
metadata = sa.MetaData(schema=SCHEMA)


def tenant_key():
    return (
        sa.Column("org_id", UUID, sa.ForeignKey(organizations.c.id), primary_key=True),
        sa.Column("id", UUID, primary_key=True),
    )


def tenant_reference(column, parent):
    return sa.ForeignKeyConstraint(["org_id", column], [parent.c.org_id, parent.c.id])


def created_at():
    return sa.Column("created_at", timestamp, nullable=False, server_default=sa.func.now())


customers = sa.Table(
    "customers",
    metadata,
    *tenant_key(),
    sa.Column("display_name", sa.String(160), nullable=False),
    sa.Column("contact_email", sa.String(254)),
    sa.Column("contact_status", sa.String(12), nullable=False, server_default="unverified"),
    sa.Column("contact_verified_at", timestamp),
    sa.Column("status", sa.String(12), nullable=False, server_default="active"),
    *times(),
    sa.CheckConstraint("length(btrim(display_name)) > 0", name="customer_display_name"),
    sa.CheckConstraint(
        'contact_email = lower(contact_email COLLATE "C") '
        "AND contact_email ~ '^[!-?A-~]+@[^@[:space:]]+$'",
        name="customer_normalized_contact",
    ),
    sa.CheckConstraint(
        "(contact_status = 'unverified' AND contact_verified_at IS NULL) OR "
        "(contact_status = 'verified' AND contact_email IS NOT NULL AND "
        "contact_verified_at IS NOT NULL AND contact_verified_at <= updated_at)",
        name="customer_contact_verification",
    ),
    sa.CheckConstraint("status IN ('active', 'archived')", name="customer_status"),
)
sa.Index("customers_contact", customers.c.org_id, customers.c.contact_email, customers.c.id)

tickets = sa.Table(
    "tickets",
    metadata,
    *tenant_key(),
    sa.Column("customer_id", UUID),
    sa.Column("assignee_id", UUID),
    sa.Column("subject", sa.String(240), nullable=False),
    sa.Column("status", sa.String(12), nullable=False, server_default="open"),
    sa.Column("priority", sa.String(12), nullable=False, server_default="normal"),
    sa.Column("revision", sa.BigInteger, nullable=False, server_default="1"),
    *times(),
    tenant_reference("customer_id", customers),
    tenant_reference("assignee_id", memberships),
    sa.CheckConstraint("length(btrim(subject)) > 0", name="ticket_subject"),
    sa.CheckConstraint("status IN ('open', 'pending', 'closed')", name="ticket_status"),
    sa.CheckConstraint("priority IN ('low', 'normal', 'high', 'urgent')", name="ticket_priority"),
    sa.CheckConstraint("revision >= 1", name="ticket_revision"),
)
sa.Index("tickets_recent", tickets.c.org_id, tickets.c.updated_at.desc(), tickets.c.id.desc())
sa.Index(
    "tickets_status_recent",
    tickets.c.org_id,
    tickets.c.status,
    tickets.c.updated_at.desc(),
    tickets.c.id.desc(),
)
sa.Index(
    "tickets_priority_recent",
    tickets.c.org_id,
    tickets.c.priority,
    tickets.c.updated_at.desc(),
    tickets.c.id.desc(),
)
sa.Index(
    "tickets_assignee_recent",
    tickets.c.org_id,
    tickets.c.assignee_id,
    tickets.c.status,
    tickets.c.updated_at.desc(),
    tickets.c.id.desc(),
)
sa.Index("tickets_customer", tickets.c.org_id, tickets.c.customer_id)

messages = sa.Table(
    "ticket_messages",
    metadata,
    *tenant_key(),
    sa.Column("ticket_id", UUID, nullable=False),
    sa.Column("author_id", UUID),
    sa.Column("direction", sa.String(12), nullable=False),
    sa.Column("source", sa.String(16), nullable=False),
    sa.Column("body", sa.Text, nullable=False),
    sa.Column("ingest_key", sa.String(128)),
    sa.Column("request_digest", sa.LargeBinary),
    created_at(),
    tenant_reference("ticket_id", tickets),
    tenant_reference("author_id", memberships),
    sa.UniqueConstraint("org_id", "source", "ingest_key", name="message_ingest_unique"),
    sa.CheckConstraint(
        "(direction = 'inbound' AND author_id IS NULL AND source IN ('intake', 'fixture')) OR "
        "(direction = 'outbound' AND author_id IS NOT NULL AND source = 'staff_local')",
        name="message_provenance",
    ),
    sa.CheckConstraint(
        "(ingest_key IS NULL AND request_digest IS NULL) OR "
        "(source = 'intake' AND ingest_key IS NOT NULL AND length(btrim(ingest_key)) > 0 "
        "AND request_digest IS NOT NULL AND octet_length(request_digest) = 32)",
        name="message_ingest_binding",
    ),
    sa.CheckConstraint(
        "length(btrim(body)) > 0 AND octet_length(body) <= 16000", name="message_body"
    ),
)
sa.Index(
    "messages_history",
    messages.c.org_id,
    messages.c.ticket_id,
    messages.c.created_at,
    messages.c.id,
)
sa.Index("messages_author", messages.c.org_id, messages.c.author_id)

notes = sa.Table(
    "internal_notes",
    metadata,
    *tenant_key(),
    sa.Column("ticket_id", UUID, nullable=False),
    sa.Column("author_id", UUID, nullable=False),
    sa.Column("body", sa.Text, nullable=False),
    created_at(),
    tenant_reference("ticket_id", tickets),
    tenant_reference("author_id", memberships),
    sa.CheckConstraint("length(btrim(body)) > 0 AND octet_length(body) <= 8000", name="note_body"),
)
sa.Index("notes_history", notes.c.org_id, notes.c.ticket_id, notes.c.created_at, notes.c.id)
sa.Index("notes_author", notes.c.org_id, notes.c.author_id)

events = sa.Table(
    "ticket_events",
    metadata,
    *tenant_key(),
    sa.Column("ticket_id", UUID, nullable=False),
    sa.Column("actor_id", UUID),
    sa.Column("event_type", sa.String(20), nullable=False),
    sa.Column("ticket_revision", sa.BigInteger, nullable=False),
    sa.Column("change", JSONB, nullable=False),
    created_at(),
    tenant_reference("ticket_id", tickets),
    tenant_reference("actor_id", memberships),
    sa.UniqueConstraint("org_id", "ticket_id", "ticket_revision", name="event_revision_unique"),
    sa.CheckConstraint(
        "jsonb_typeof(change) = 'object' AND octet_length(change::text) <= 512 AND "
        "((event_type = 'created' AND ticket_revision = 1 AND change = '{}'::jsonb) OR "
        "(event_type IN ('status_changed', 'priority_changed', 'assignment_changed') "
        "AND ticket_revision > 1 AND actor_id IS NOT NULL "
        "AND change ? 'from' AND change ? 'to' AND change - 'from' - 'to' = '{}'::jsonb "
        "AND (change->'from') IS DISTINCT FROM (change->'to')))",
        name="event_change",
    ),
    sa.CheckConstraint(
        "(event_type <> 'status_changed' OR "
        "(jsonb_typeof(change->'from') = 'string' AND jsonb_typeof(change->'to') = 'string' "
        "AND change->>'from' IN ('open','pending','closed') "
        "AND change->>'to' IN ('open','pending','closed') "
        "AND (change->>'from' <> 'closed' OR change->>'to' = 'open'))) AND "
        "(event_type <> 'priority_changed' OR "
        "(change->>'from' IN ('low','normal','high','urgent') "
        "AND change->>'to' IN ('low','normal','high','urgent') "
        "AND change->>'from' IS NOT NULL AND change->>'to' IS NOT NULL)) AND "
        "(event_type <> 'assignment_changed' OR "
        "(jsonb_typeof(change->'from') IN ('string','null') "
        "AND jsonb_typeof(change->'to') IN ('string','null') "
        "AND (change->>'from' IS NULL OR "
        "change->>'from' ~ '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$') "
        "AND (change->>'to' IS NULL OR "
        "change->>'to' ~ '^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$')))",
        name="event_change_values",
    ),
)
sa.Index("events_actor", events.c.org_id, events.c.actor_id)

orders = sa.Table(
    "orders",
    metadata,
    *tenant_key(),
    sa.Column("customer_id", UUID, nullable=False),
    sa.Column("order_number", sa.String(48), nullable=False),
    sa.Column("currency", sa.String(3), nullable=False),
    sa.Column("currency_exponent", sa.SmallInteger, nullable=False),
    sa.Column("total_minor", sa.BigInteger, nullable=False),
    sa.Column("status", sa.String(12), nullable=False),
    *times(),
    tenant_reference("customer_id", customers),
    sa.UniqueConstraint("org_id", "order_number", name="order_number_unique"),
    sa.CheckConstraint("order_number ~ '^[A-Z0-9]+(-[A-Z0-9]+)*$'", name="order_number_format"),
    sa.CheckConstraint(
        "(currency IN ('USD','EUR','GBP','CAD') AND currency_exponent = 2) OR "
        "(currency = 'JPY' AND currency_exponent = 0) OR "
        "(currency = 'KWD' AND currency_exponent = 3)",
        name="order_currency",
    ),
    sa.CheckConstraint("total_minor BETWEEN 0 AND 10000000000000000", name="order_money"),
    sa.CheckConstraint("status IN ('processing','fulfilled','cancelled')", name="order_status"),
)
sa.Index(
    "orders_customer_recent", orders.c.org_id, orders.c.customer_id, orders.c.created_at.desc()
)

items = sa.Table(
    "order_items",
    metadata,
    *tenant_key(),
    sa.Column("order_id", UUID, nullable=False),
    sa.Column("line_number", sa.Integer, nullable=False),
    sa.Column("sku", sa.String(64), nullable=False),
    sa.Column("description", sa.String(200), nullable=False),
    sa.Column("quantity", sa.Integer, nullable=False),
    sa.Column("unit_minor", sa.BigInteger, nullable=False),
    tenant_reference("order_id", orders),
    sa.UniqueConstraint("org_id", "order_id", "line_number", name="order_line_unique"),
    sa.CheckConstraint("line_number BETWEEN 1 AND 10000", name="order_item_line"),
    sa.CheckConstraint("quantity BETWEEN 1 AND 10000", name="order_item_quantity"),
    sa.CheckConstraint("unit_minor BETWEEN 0 AND 10000000000", name="order_item_money"),
    sa.CheckConstraint(
        "length(btrim(sku)) > 0 AND length(btrim(description)) > 0", name="item_snapshot"
    ),
)

fulfillments = sa.Table(
    "fulfillments",
    metadata,
    *tenant_key(),
    sa.Column("order_id", UUID, nullable=False),
    sa.Column("carrier", sa.String(80)),
    sa.Column("tracking_ref", sa.String(100)),
    sa.Column("status", sa.String(16), nullable=False),
    sa.Column("observed_at", timestamp, nullable=False),
    *times(),
    tenant_reference("order_id", orders),
    sa.CheckConstraint(
        "status IN ('pending','shipped','in_transit','delivered','delayed','exception')",
        name="fulfillment_status",
    ),
    sa.CheckConstraint("observed_at <= updated_at", name="fulfillment_observation"),
    sa.CheckConstraint(
        "((carrier IS NULL AND tracking_ref IS NULL) OR "
        "(length(btrim(carrier)) > 0 AND length(btrim(tracking_ref)) > 0 "
        "AND carrier IS NOT NULL AND tracking_ref IS NOT NULL)) "
        "AND (status = 'pending' OR carrier IS NOT NULL)",
        name="fulfillment_tracking",
    ),
)
sa.Index(
    "fulfillments_order_recent",
    fulfillments.c.org_id,
    fulfillments.c.order_id,
    fulfillments.c.observed_at.desc(),
    fulfillments.c.id.desc(),
)
sa.Index(
    "fulfillments_tracking",
    fulfillments.c.org_id,
    fulfillments.c.carrier,
    fulfillments.c.tracking_ref,
)
