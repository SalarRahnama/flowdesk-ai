"""Password, cookie, CSRF, and login throttling policy."""

import hashlib
import hmac
import os
import re
import secrets
import time
from dataclasses import dataclass
from typing import Literal
from urllib.parse import urlsplit

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from redis.asyncio import Redis

PASSWORDS = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=1)
EMAIL = re.compile(r"[A-Za-z0-9.!#$%&'*+/=?^_{}|~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")
SLUG = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


class StaffError(Exception):
    def __init__(self, status: int, code: str, message: str, retry_after: int | None = None):
        self.status = status
        self.code = code
        self.message = message
        self.retry_after = retry_after


def unauthorized() -> StaffError:
    return StaffError(401, "unauthenticated", "Authentication required or credentials invalid.")


def forbidden() -> StaffError:
    return StaffError(403, "forbidden", "This action is not permitted.")


def normalize_email(email: str) -> str:
    value = email.strip()
    if len(value) > 254 or not EMAIL.fullmatch(value):
        raise ValueError("invalid staff email")
    return value.lower()


def verify_password(verifier: str, password: str) -> bool:
    try:
        return PASSWORDS.verify(verifier, password)
    except (VerificationError, InvalidHashError):
        return False


def token_digest(token: str | None) -> bytes | None:
    if token and TOKEN.fullmatch(token):
        return hashlib.sha256(token.encode("ascii")).digest()
    return None


@dataclass(frozen=True, repr=False)
class StaffSettings:
    mode: Literal["production", "development", "test"]
    origin: str
    csrf_key: bytes
    idle: int = 1800
    absolute: int = 43_200
    limit_window: int = 300

    def __post_init__(self):
        origin = urlsplit(self.origin)
        try:
            expected_host = origin.hostname
            port = origin.port
        except ValueError:
            raise ValueError("invalid origin") from None
        if (
            self.mode not in {"production", "development", "test"}
            or len(self.csrf_key) != 32
            or not expected_host
            or origin.username is not None
            or self.origin != f"{origin.scheme}://{origin.netloc}"
            or origin.netloc != expected_host + (f":{port}" if port is not None else "")
            or (self.mode == "production" and (origin.scheme != "https" or port == 443))
            or (
                self.mode != "production"
                and (origin.scheme != "http" or expected_host != "127.0.0.1" or port in (None, 80))
            )
            or not 1 <= self.idle <= self.absolute <= 86400
            or not 1 <= self.limit_window <= 3600
        ):
            raise ValueError("unsafe staff configuration")

    @classmethod
    def from_env(cls):
        return cls(
            mode=os.environ["FLOWDESK_AUTH_MODE"],
            origin=os.environ["FLOWDESK_PUBLIC_ORIGIN"],
            csrf_key=bytes.fromhex(os.environ["FLOWDESK_CSRF_KEY"]),
            idle=int(os.getenv("FLOWDESK_SESSION_IDLE_SECONDS", "1800")),
            absolute=int(os.getenv("FLOWDESK_SESSION_ABSOLUTE_SECONDS", "43200")),
            limit_window=int(os.getenv("FLOWDESK_LOGIN_WINDOW_SECONDS", "300")),
        )

    @property
    def secure(self):
        return self.mode == "production"

    @property
    def session_cookie(self):
        return "__Host-flowdesk" if self.secure else "flowdesk_dev"

    @property
    def prelogin_cookie(self):
        return "__Host-flowdesk-prelogin" if self.secure else "flowdesk_dev_prelogin"

    def signature(self, purpose: str, value: str) -> str:
        return hmac.digest(self.csrf_key, f"{purpose}:{value}".encode(), "sha256").hex()

    def prelogin(self) -> str:
        payload = f"{int(time.time())}.{secrets.token_urlsafe(24)}"
        return f"{payload}.{self.signature('prelogin', payload)}"

    def valid_prelogin(self, cookie: str | None, header: str | None) -> bool:
        if (
            not cookie
            or not header
            or not re.fullmatch(r"\d{1,12}\.[\w-]{32}\.[0-9a-f]{64}", cookie, re.ASCII)
        ):
            return False
        issued, _, signature = cookie.split(".")
        payload = cookie.rsplit(".", 1)[0]
        return (
            0 <= time.time() - int(issued) <= 300
            and hmac.compare_digest(signature, self.signature("prelogin", payload))
            and hmac.compare_digest(cookie.encode(), header.encode())
        )


# Reserve an attempt before Argon2. Check the aggregate key first to cap account-key fan-out.
LOGIN_LIMIT = """
local function hit(key)
    local n = redis.call('INCR', key)
    if n == 1 then redis.call('EXPIRE', key, ARGV[1]) end
    return n
end
if hit(KEYS[1]) > 60 then return math.max(1, redis.call('TTL', KEYS[1])) end
if hit(KEYS[2]) > 5 then return math.max(1, redis.call('TTL', KEYS[2])) end
return 0
"""


async def rate_limit(redis: Redis, settings: StaffSettings, namespace: str, email: str):
    prefix = f"{namespace}:login"
    account = settings.signature("rate", email)
    wait = await redis.eval(
        LOGIN_LIMIT, 2, f"{prefix}:all", f"{prefix}:{account}", settings.limit_window
    )
    if wait:
        raise StaffError(429, "rate_limited", "Too many sign-in attempts.", int(wait))
