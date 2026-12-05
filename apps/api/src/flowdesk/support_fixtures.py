"""Explicit, non-destructive seed for the fictional CP02-B shops."""

import argparse
import json
import os
from collections import defaultdict
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert

from . import support_schema as schema
from .identity_schema import organizations
from .migrate import REVISION, SUPPORT_REVISION, owner_engine
from .settings import DB_MIGRATOR, DB_NAME, DB_OWNER, Settings
from .staff_operator import fixture_id

FIXTURE_VERSION = "support-v1"
START = datetime(2026, 1, 1, 9, tzinfo=UTC)
CASES = (
    "Delivered order resolved",
    "Delayed shipment awaiting clarification",
    "Awaiting fulfillment",
    "Multiple items in delivery",
    "Split shipment",
    "Unknown order number",
    "Ambiguous contact",
    "Damaged item complaint",
    "Missing package complaint",
    "Return inquiry",
    "Refund inquiry",
    "Unassigned support request",
    "Assigned order follow-up",
    "Pending clarification",
    "Closed support request",
    "Internal handoff",
    "Delivery timing question",
    "Tracking exception follow-up",
    "Address-free shipping question",
    "Customer identity not established",
)
PRODUCTS = ("Canvas desk mat", "Cork stand", "Paper organizer", "Travel pouch")
B_ONLY = {1000: 1900, 2000: 2900, 3000: 3900}


class FixtureConflict(ValueError):
    """Existing synthetic IDs have drifted and need explicit review."""


def build_fixture(org_index: int):
    rows = defaultdict(list)
    org_id = fixture_id(org_index)
    is_b = org_index == 102
    suffix = "B" if is_b else "A"

    def resource(base: int, index: int, last: int):
        return fixture_id(B_ONLY[base] if is_b and index == last else base + index)

    def add(table, id_, **attrs):
        rows[table].append({"org_id": org_id, "id": id_, **attrs})

    for i in range(15):
        stamp = START + timedelta(minutes=i)
        email = (
            f"ambiguous@shop-{suffix.lower()}.example"
            if i in (0, 1)
            else f"customer-{i:02d}@shop-{suffix.lower()}.example"
        )
        add(
            schema.customers,
            resource(1000, i, 14),
            display_name=f"Demo customer {suffix}{i + 1:02d}",
            contact_email=None if i == 14 else email,
            contact_status="unverified",
            contact_verified_at=None,
            status="archived" if i == 13 else "active",
            created_at=stamp,
            updated_at=stamp,
        )

    for i in range(25):
        order_id = resource(2000, i, 24)
        stamp = START + timedelta(days=1, minutes=i)
        order_status = "fulfilled" if i == 0 or i > 5 else "processing"
        line_count = 3 if i == 3 else 2
        line_sum = sum((700 + i * 31 + j * 200) * (1 + j % 2) for j in range(line_count))
        add(
            schema.orders,
            order_id,
            customer_id=resource(1000, i % 15, 14),
            order_number=f"SIM-{1000 + i}",
            currency="EUR" if is_b else "USD",
            currency_exponent=2,
            total_minor=line_sum + 350,
            status=order_status,
            created_at=stamp,
            updated_at=stamp,
        )
        for j in range(line_count):
            product = (i + j) % len(PRODUCTS)
            add(
                schema.items,
                fixture_id(5000 + i * 4 + j),
                order_id=order_id,
                line_number=j + 1,
                sku=f"DEMO-SKU-{product + 1:02d}",
                description=PRODUCTS[product],
                quantity=1 + j % 2,
                unit_minor=700 + i * 31 + j * 200,
            )
        for j in range(0 if i == 2 else 2 if i == 4 else 1):
            shipment_state = {
                0: "delivered",
                1: "delayed",
                4: "in_transit",
                5: "pending",
                17: "exception",
            }.get(i, "shipped")
            if i == 4 and j == 0:
                shipment_state = "delivered"
            pending = shipment_state == "pending"
            observed = stamp + timedelta(hours=5, minutes=j)
            add(
                schema.fulfillments,
                fixture_id(7000 + i * 2 + j),
                order_id=order_id,
                carrier=None if pending else f"Fictional Parcel Lab {suffix}",
                tracking_ref=None if pending else f"SIM-ONLY-{suffix}-{i:04d}-{j + 1:02d}",
                status=shipment_state,
                observed_at=observed,
                created_at=observed,
                updated_at=observed + timedelta(minutes=5),
            )

    for i, subject in enumerate(CASES):
        ticket_id = resource(3000, i, 19)
        stamp = START + timedelta(days=2, hours=i)
        status = "closed" if i in (0, 14) else "pending" if i in (1, 13) else "open"
        priority = "high" if i in (1, 7, 8) else "normal"
        assigned = i in (1, 7, 8, 12, 13, 14, 15, 17)
        staff = fixture_id(302) if assigned else None
        customer_id = None if i in (5, 6, 19) else resource(1000, i % 15, 14)
        admin = fixture_id(301)
        history = [("created", None, {})]
        if assigned:
            history.append(("assignment_changed", admin, {"from": None, "to": str(staff)}))
        if priority != "normal":
            history.append(("priority_changed", admin, {"from": "normal", "to": priority}))
        if status != "open":
            history.append(("status_changed", admin, {"from": "open", "to": status}))
        add(
            schema.tickets,
            ticket_id,
            customer_id=customer_id,
            assignee_id=staff,
            subject=f"{subject} [{suffix}]",
            status=status,
            priority=priority,
            revision=len(history),
            created_at=stamp,
            updated_at=stamp + timedelta(minutes=15 * (len(history) - 1)),
        )
        for j, (kind, actor, change) in enumerate(history):
            add(
                schema.events,
                fixture_id(10000 + i * 8 + j),
                ticket_id=ticket_id,
                actor_id=actor,
                event_type=kind,
                ticket_revision=j + 1,
                change=change,
                created_at=stamp + timedelta(minutes=15 * j),
            )

        claim = {
            5: "I do not have an order number. I may have typed SIM-9999 by mistake.",
            6: f"My claimed email is ambiguous@shop-{suffix.lower()}.example.",
            19: "I have no confirmed account or order reference.",
        }.get(i, f"My synthetic order reference is SIM-{1000 + i}.")
        conversation = [
            ("inbound", f"{subject}. {claim}"),
            ("outbound", "We recorded your request for staff review in this local demo."),
            ("inbound", "Please follow up when the support team has reviewed the details."),
        ]
        if i < 4:
            conversation.append(("outbound", "This local reply has no external delivery receipt."))
        for j, (direction, body) in enumerate(conversation):
            add(
                schema.messages,
                fixture_id(8000 + i * 4 + j),
                ticket_id=ticket_id,
                author_id=admin if direction == "outbound" else None,
                direction=direction,
                source="staff_local" if direction == "outbound" else "fixture",
                body=body,
                ingest_key=None,
                request_digest=None,
                created_at=stamp + timedelta(minutes=j * 3),
            )
        if i < 12:
            add(
                schema.notes,
                fixture_id(9000 + i),
                ticket_id=ticket_id,
                author_id=admin,
                body=f"Internal demo note for {subject.lower()}. "
                "Verify any customer claim before disclosure.",
                created_at=stamp + timedelta(minutes=8),
            )
    return rows


def seed_business(conn):
    actual = conn.execute(text("SELECT current_database(), session_user, current_user")).one()
    if tuple(actual) != (DB_NAME, DB_MIGRATOR, DB_OWNER):
        raise ValueError("unexpected fixture connection")
    conn.execute(text("SELECT pg_advisory_xact_lock(647492601)"))
    installed = conn.scalar(text("SELECT version_num FROM flowdesk_meta.alembic_version"))
    permitted = {REVISION}
    if os.environ.get("FLOWDESK_AUTH_MODE") == "test":
        permitted.add(SUPPORT_REVISION)
    if installed not in permitted:
        raise ValueError("upgrade to the support revision before seeding")
    inventory = {}
    for org_index, slug, label in ((101, "shop-a", "A"), (102, "shop-b", "B")):
        row = conn.execute(
            select(organizations.c.slug, organizations.c.name, organizations.c.status).where(
                organizations.c.id == fixture_id(org_index)
            )
        ).one_or_none()
        if row is None or tuple(row) != (slug, f"Synthetic shop {label}", "active"):
            raise FixtureConflict(f"expected active fictional identity fixtures for {slug}")
        data = build_fixture(org_index)
        inventory[slug] = {}
        for table in schema.metadata.sorted_tables:
            records = data[table]
            added = set(
                conn.execute(
                    insert(table)
                    .values(records)
                    .on_conflict_do_nothing(index_elements=["org_id", "id"])
                    .returning(table.c.id)
                ).scalars()
            )
            for expected in records:
                if expected["id"] in added:
                    continue
                actual_row = (
                    conn.execute(
                        select(table).where(
                            table.c.org_id == expected["org_id"], table.c.id == expected["id"]
                        )
                    )
                    .mappings()
                    .one()
                )
                if any(actual_row[key] != value for key, value in expected.items()):
                    raise FixtureConflict(
                        f"{slug} {table.name} fixture {expected['id']} was modified"
                    )
            inventory[slug][table.name] = len(records)
    return inventory


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("seed",))
    parser.parse_args()
    try:
        if os.environ.get("FLOWDESK_AUTH_MODE") not in {"development", "test"}:
            raise ValueError("synthetic business seed requires development or test mode")
        if Settings.from_env().db_host != "db":
            raise ValueError("synthetic business seed requires the private Compose DB service")
        with owner_engine().begin() as conn:
            conn.execute(text("SET LOCAL ROLE flowdesk_schema_owner"))
            inventory = seed_business(conn)
        print(json.dumps({"version": FIXTURE_VERSION, "fixtures": inventory}, sort_keys=True))
    except FixtureConflict as exc:
        raise SystemExit(f"Support fixture conflict: {exc}") from None
    except Exception as exc:
        raise SystemExit(f"Support fixture rejected ({type(exc).__name__})") from None


if __name__ == "__main__":
    main()
