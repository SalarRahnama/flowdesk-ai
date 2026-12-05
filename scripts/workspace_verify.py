"""Verify final browser business state through the isolated PostgreSQL owner connection."""

import json
import os
import sys
from uuid import UUID

from sqlalchemy import text

from flowdesk.migrate import owner_engine
from flowdesk.settings import Settings
from flowdesk.staff_operator import fixture_id

assert os.getenv("FLOWDESK_AUTH_MODE") == "test" and "-cp01-" in Settings.from_env().queue_namespace
browser = json.load(sys.stdin)
ticket = UUID(browser["ticketId"])
created = UUID(browser["createdId"])
org = fixture_id(101)
actor = fixture_id(303)
assignee = fixture_id(302)
with owner_engine().begin() as conn:
    conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
    key = {"org": org, "ticket": ticket}
    identity = conn.execute(
        text("""SELECT status, priority, assignee_id, revision, customer_id
        FROM flowdesk_support.tickets WHERE org_id=:org AND id=:ticket AND subject=:subject"""),
        key | {"subject": browser["subject"]},
    ).one()
    assert tuple(identity) == ("pending", "normal", assignee, 3, None)
    assert conn.execute(
        text("SELECT org_id,id FROM flowdesk_support.tickets WHERE subject=:s"),
        {"s": browser["subject"]},
    ).all() == [(org, ticket)]
    messages = conn.execute(
        text("""SELECT direction, source, body, author_id, claimed_contact,
        claimed_order_number, ingest_key IS NOT NULL FROM flowdesk_support.ticket_messages
        WHERE org_id=:org AND ticket_id=:ticket ORDER BY created_at,id"""),
        key,
    ).all()
    assert len(messages) == 2
    assert messages[0][0:2] == ("inbound", "intake")
    assert "<script>" in messages[0].body
    assert messages[0][3:] == (None, "ambiguous@shop-a.example", "SIM-1001", True)
    assert messages[1] == (
        "outbound",
        "staff_local",
        browser["replyText"],
        actor,
        None,
        None,
        False,
    )
    notes = conn.execute(
        text("""SELECT body,author_id FROM flowdesk_support.internal_notes
        WHERE org_id=:org AND ticket_id=:ticket"""),
        key,
    ).all()
    assert notes == [(browser["noteText"], actor)]
    events = conn.execute(
        text("""SELECT event_type, ticket_revision, actor_id
        FROM flowdesk_support.ticket_events WHERE org_id=:org AND ticket_id=:ticket
        ORDER BY ticket_revision"""),
        key,
    ).all()
    assert events == [
        ("created", 1, None),
        ("assignment_changed", 2, actor),
        ("status_changed", 3, actor),
    ]
    assert conn.execute(
        text("""SELECT status,priority,revision FROM flowdesk_support.tickets
        WHERE org_id=:org AND id=:ticket"""),
        {"org": org, "ticket": created},
    ).one() == ("pending", "urgent", 4)

print(
    json.dumps(
        {
            "ticket": str(ticket),
            "organization": "shop-a",
            "initial_status": "open/1",
            "status": "pending",
            "revision": 3,
            "assignee": str(assignee),
            "messages": 2,
            "notes": 1,
            "events": 3,
            "intake_effects": 1,
            "foreign_effects": 0,
            "staff_created_ticket": str(created),
            "staff_created_revision": 4,
            "local_delivery": "not_attempted",
        },
        sort_keys=True,
    )
)
