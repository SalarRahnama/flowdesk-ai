"""Application services for staff support and submit-only public intake."""

import asyncio
import hashlib
import json
import re
from contextlib import asynccontextmanager
from uuid import uuid4

from . import support_db as repo
from . import support_queries as queries
from .staff_db import transaction
from .staff_security import StaffError, forbidden, unauthorized
from .support_models import OrderDetail
from .support_policy import ROLE_CAPABILITIES
from .support_policy import Capability as Capability

INTAKE_LIMIT = """
local function hit(key)
    local n = redis.call('INCR', key)
    if n == 1 then redis.call('EXPIRE', key, 60) end
    return n
end
if hit(KEYS[1]) > 120 then return math.max(1, redis.call('TTL', KEYS[1])) end
if #KEYS == 2 and hit(KEYS[2]) > 20 then return math.max(1, redis.call('TTL', KEYS[2])) end
return 0
"""


@asynccontextmanager
async def staff_scope(pool, digest, slug, capability: Capability, *, write=False):
    if digest is None:
        raise unauthorized()
    try:
        async with repo.support_transaction(pool, digest, slug) as scope:
            if capability not in ROLE_CAPABILITIES.get(
                scope.role, ()
            ) or not await repo.has_support_access(scope):
                raise forbidden()
            if write:
                await repo.fence_support_authority(scope)
            yield scope
    except repo.AuthorityChanged:
        raise forbidden() from None


def not_found():
    return StaffError(404, "not_found", "Support resource not found.")


async def ticket_required(scope, ticket_id):
    ticket = await repo.get_ticket(scope, ticket_id)
    if ticket is None:
        raise not_found()
    return ticket


async def staff_create_ticket(scope, data):
    if data.customer_id is not None and await repo.get_customer(scope, data.customer_id) is None:
        raise not_found()
    return await queries.write_ticket(scope, data.subject, data.customer_id, data.priority)


def ticket_etag(scope, view):
    # The scoped identity and complete response are covered, including owner-side changes.
    digest = hashlib.sha256(scope.org_id.bytes + view.model_dump_json().encode("utf-8")).hexdigest()
    return f'"ticket-{view.revision}-{digest}"'


async def staff_transition(scope, ticket_id, header, change):
    if header is None:
        raise StaffError(428, "precondition_required", "Send the current ticket ETag in If-Match.")
    if not re.fullmatch(r'"ticket-[1-9][0-9]{0,18}-[a-f0-9]{64}"', header):
        raise StaffError(400, "invalid_precondition", "Expected one strong ticket ETag.")
    current = await ticket_required(scope, ticket_id)
    if ticket_etag(scope, queries.ticket_view(current)) != header:
        raise StaffError(412, "stale_ticket", "Ticket changed. Refresh its current state.")
    try:
        result = await repo.transition_ticket(
            scope, ticket_id, current.revision, change, expected_snapshot=current
        )
    except repo.RevisionConflict:
        raise StaffError(
            412, "stale_ticket", "Ticket changed. Refresh its current state."
        ) from None
    except ValueError:
        raise StaffError(
            422, "invalid_transition", "Ticket transition or assignee is invalid."
        ) from None
    if result is None:
        raise not_found()
    return queries.ticket_view(result)


async def staff_append(scope, ticket_id, body, *, note):
    await ticket_required(scope, ticket_id)
    if note:
        return await queries.write_note(scope, ticket_id, body)
    return await queries.write_message(scope, ticket_id, body)


async def order_details(scope, order_id):
    order = await queries.get_order(scope, order_id)
    if order is None:
        raise not_found()
    items = await repo.order_items(scope, order_id, 51)
    shipments = await repo.fulfillments(scope, order_id, 51)
    return OrderDetail(
        **order.model_dump(),
        items=[item.model_dump() for item in items[:50]],
        fulfillments=shipments[:50],
        items_truncated=len(items) > 50,
        fulfillments_truncated=len(shipments) > 50,
    )


async def submit_public(state, org: str, retry_key: str, data):
    # Scope hashes do not include contact data and are separate from staff login throttling.
    key = f"{state.namespace}:intake"
    canonical = json.dumps(
        {"v": 1, **data.model_dump()}, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    digest = hashlib.sha256(canonical).digest()
    retry_digest = hashlib.sha256(retry_key.encode("ascii")).hexdigest()
    try:
        async with asyncio.timeout(4):
            async with transaction(state.staff_pool) as conn:
                eligibility = await (
                    await conn.execute(
                        "SELECT flowdesk_support.enabled_intake_org(%s) AS org_id", (org,)
                    )
                ).fetchone()
            org_id = eligibility["org_id"]
            keys = [f"{key}:unknown"]
            if org_id is not None:
                org_key = state.staff.signature("public-intake-rate", str(org_id))
                keys = [f"{key}:all", f"{key}:{org_key}"]
            wait = await state.redis.eval(INTAKE_LIMIT, len(keys), *keys)
            if wait:
                raise StaffError(429, "rate_limited", "Too many submissions.", int(wait))
            if org_id is None:
                raise StaffError(404, "intake_unavailable", "This intake is unavailable.")
            async with transaction(state.staff_pool) as conn:
                row = await (
                    await conn.execute(
                        "SELECT flowdesk_support.submit_intake("
                        "%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) AS outcome",
                        (
                            org,
                            retry_digest,
                            digest,
                            uuid4(),
                            uuid4(),
                            uuid4(),
                            data.subject,
                            data.message,
                            data.name,
                            data.email,
                            data.order_number,
                        ),
                    )
                ).fetchone()
    except TimeoutError:
        raise StaffError(503, "intake_unavailable", "Intake is temporarily unavailable.") from None
    match row["outcome"]:
        case "accepted":
            return
        case "conflict":
            raise StaffError(409, "intake_conflict", "This submission key has already been used.")
        case _:
            raise StaffError(404, "intake_unavailable", "This intake is unavailable.")
