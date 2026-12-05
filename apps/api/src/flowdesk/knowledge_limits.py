"""Hard upload ceilings and exact raw-body route recognition."""

import os
import re
from dataclasses import dataclass

from .knowledge_source import MAX_UPLOAD_BYTES

UPLOAD_PATH = re.compile(
    r"/api/v1/orgs/[a-z0-9]+(?:-[a-z0-9]+)*/knowledge/documents"
    r"(?:/[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}/versions)?"
)


@dataclass(frozen=True)
class UploadLimits:
    file_bytes: int = MAX_UPLOAD_BYTES
    active: int = 4
    pending: int = 4
    versions: int = 64
    storage: int = 64 * 1024 * 1024
    attempts: int = 3
    deadline: int = 300

    @classmethod
    def from_env(cls):
        bounds = {
            "file_bytes": MAX_UPLOAD_BYTES,
            "active": 4,
            "pending": 16,
            "versions": 512,
            "storage": 512 * 1024 * 1024,
            "attempts": 3,
            "deadline": 300,
        }
        defaults = cls()
        values = {
            name: int(os.getenv(f"FLOWDESK_KNOWLEDGE_{name.upper()}", str(getattr(defaults, name))))
            for name in bounds
        }
        if values["deadline"] < 15 or any(
            not 1 <= values[name] <= limit for name, limit in bounds.items()
        ):
            raise ValueError("invalid knowledge upload limits")
        return cls(**values)

    def durable(self) -> list[int]:
        return [self.pending, self.versions, self.storage, self.attempts, self.deadline]
