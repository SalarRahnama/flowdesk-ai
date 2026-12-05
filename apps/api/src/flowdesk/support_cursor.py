"""Versioned, filter-bound support keyset cursors."""

import base64
import hmac
import json
import re
from datetime import UTC, datetime
from uuid import UUID

from .staff_security import StaffError


def invalid():
    return StaffError(400, "invalid_cursor", "Pagination cursor is invalid for this request.")


class Cursor:
    def __init__(self, config, org_id: UUID, route: str, sort: str, filters: dict):
        self.config = config
        scope = json.dumps(
            [str(org_id), route, sort, filters], sort_keys=True, separators=(",", ":")
        )
        self.scope = config.signature("support-cursor-scope-v1", scope)

    def decode(self, raw: str | None) -> tuple[str, UUID] | None:
        if raw is None:
            return None
        try:
            if len(raw) > 768 or not re.fullmatch(r"[A-Za-z0-9_-]+\.[a-f0-9]{64}", raw):
                raise ValueError
            encoded, signature = raw.split(".")
            if not hmac.compare_digest(
                signature, self.config.signature("support-cursor-v1", encoded)
            ):
                raise ValueError
            version, scope, key, id_ = json.loads(
                base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4))
            )
            if version != 1 or scope != self.scope or not isinstance(key, str):
                raise ValueError
            return key, UUID(id_)
        except (ValueError, TypeError, UnicodeError, AttributeError):
            raise invalid() from None

    def time_key(self, raw: str | None):
        point = self.decode(raw)
        if point is None:
            return None
        try:
            stamp = datetime.fromisoformat(point[0])
            if stamp.utcoffset() is None:
                raise ValueError
            return stamp.astimezone(UTC), point[1]
        except ValueError:
            raise invalid() from None

    def revision_key(self, raw: str | None):
        point = self.decode(raw)
        if point is None:
            return None
        if not re.fullmatch(r"[1-9][0-9]{0,18}", point[0]) or int(point[0]) > 2**63 - 1:
            raise invalid()
        return int(point[0]), point[1]

    def encode(self, key: datetime | int | UUID, id_: UUID) -> str:
        value = key.astimezone(UTC).isoformat() if isinstance(key, datetime) else str(key)
        payload = json.dumps([1, self.scope, value, str(id_)], separators=(",", ":")).encode()
        encoded = base64.urlsafe_b64encode(payload).decode("ascii").rstrip("=")
        return encoded + "." + self.config.signature("support-cursor-v1", encoded)
