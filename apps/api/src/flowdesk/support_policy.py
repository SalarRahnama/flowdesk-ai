"""Capabilities shared by support authorization and its staff projection."""

from enum import StrEnum


class Capability(StrEnum):
    TICKETS_READ = "tickets:read"
    TICKETS_CREATE = "tickets:create"
    TICKETS_UPDATE = "tickets:update"
    TICKETS_ASSIGN = "tickets:assign"
    MESSAGES_READ = "messages:read"
    MESSAGES_WRITE = "messages:write"
    NOTES_READ = "notes:read"
    NOTES_WRITE = "notes:write"
    EVENTS_READ = "events:read"
    CUSTOMERS_READ = "customers:read"
    ORDERS_READ = "orders:read"


ROLE_CAPABILITIES = {
    "support": frozenset(Capability) - {Capability.TICKETS_ASSIGN},
    "administrator": frozenset(Capability),
}
