"""Typed support commands and data returned by CP02-C."""

import re
import unicodedata
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, Field, StrictStr, field_validator, model_validator

from . import support_db as repo
from .staff_api import Input
from .staff_security import normalize_email

Alias = Annotated[StrictStr, Field(max_length=120)]
Subject = Annotated[StrictStr, Field(min_length=1, max_length=240)]
MessageBody = Annotated[StrictStr, Field(min_length=1, max_length=2800)]


def minor_units(value: object) -> object:
    return str(value) if type(value) is int else value


Minor = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]*)$"), BeforeValidator(minor_units)]


def clean(value: str) -> str:
    value = unicodedata.normalize("NFC", value.replace("\r\n", "\n").replace("\r", "\n")).strip()
    if not value or "\0" in value or any(0xD800 <= ord(char) <= 0xDFFF for char in value):
        raise ValueError("invalid or empty text")
    return value


def order_number(value: str) -> str:
    value = value.strip().upper()
    if len(value) > 48 or not re.fullmatch(r"[A-Z0-9]+(?:-[A-Z0-9]+)*", value, re.ASCII):
        raise ValueError("invalid order number")
    return value


class Intake(Input):
    name: Alias | None = None
    email: Annotated[StrictStr, Field(max_length=254)]
    order_number: Annotated[StrictStr, Field(max_length=48)] | None = None
    subject: Subject
    message: MessageBody

    @field_validator("name", "subject", "message")
    @classmethod
    def clean_text(cls, value):
        return None if value is None else clean(value)

    @field_validator("email")
    @classmethod
    def contact(cls, value):
        return normalize_email(value)

    @field_validator("order_number")
    @classmethod
    def order_claim(cls, value):
        return None if value is None else order_number(value)


class Accepted(BaseModel):
    status: Literal["accepted"] = "accepted"


class TicketCreate(Input):
    subject: Subject
    customer_id: UUID | None = None
    priority: repo.TicketPriority = "normal"

    _subject = field_validator("subject")(clean)


class TicketEdit(Input):
    status: repo.TicketStatus | None = None
    priority: repo.TicketPriority | None = None

    @model_validator(mode="after")
    def one_transition(self):
        if len(self.model_fields_set) != 1 or (self.status is None) == (self.priority is None):
            raise ValueError("provide one non-null status or priority")
        return self


class Assignment(Input):
    assignee_id: UUID | None


class MessageCreate(Input):
    body: MessageBody

    _body = field_validator("body")(clean)


class NoteCreate(Input):
    body: Annotated[StrictStr, Field(min_length=1, max_length=2000)]

    _body = field_validator("body")(clean)


class TicketView(repo.Ticket):
    identity_state: Literal["unverified", "staff_linked"]


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None


class TicketQuery(Input):
    status: repo.TicketStatus | None = None
    priority: repo.TicketPriority | None = None
    assignee_id: UUID | None = None
    unassigned: bool = False
    limit: int = Field(default=30, ge=1, le=100)
    cursor: str | None = Field(default=None, max_length=768)

    @model_validator(mode="after")
    def compatible_filters(self):
        if self.assignee_id is not None and self.unassigned:
            raise ValueError("assignee_id and unassigned cannot be combined")
        return self


class Pagination(Input):
    limit: int = Field(default=30, ge=1, le=100)
    cursor: str | None = Field(default=None, max_length=768)


class ContactQuery(Pagination):
    email: str | None = Field(default=None, max_length=254)

    @field_validator("email")
    @classmethod
    def normalize_contact(cls, value):
        return None if value is None else normalize_email(value)


class OrderQuery(Pagination):
    order_number: str | None = Field(default=None, max_length=48)
    customer_id: UUID | None = None

    @field_validator("order_number")
    @classmethod
    def normalize_order(cls, value):
        return None if value is None else order_number(value)


class CustomerClaim(BaseModel):
    name: str | None
    contact: str
    order_number: str | None
    verification: Literal["unverified"] = "unverified"


class MessageView(repo.Message):
    claim: CustomerClaim | None = None
    delivery: Literal["not_attempted", "inbound_record"]


class OrderView(BaseModel):
    id: UUID
    customer_id: UUID
    order_number: str
    currency: str
    currency_exponent: int
    total_minor: Minor
    status: str
    created_at: datetime
    evidence: Literal["internal_only"] = "internal_only"


class ItemView(BaseModel):
    id: UUID
    line_number: int
    sku: str
    description: str
    quantity: int
    unit_minor: Minor


class OrderDetail(OrderView):
    items: list[ItemView]
    fulfillments: list[repo.Fulfillment]
    items_truncated: bool
    fulfillments_truncated: bool
