import os
from collections.abc import Mapping

from pydantic import BaseModel, ConfigDict, Field, RedisDsn, SecretStr

DB_NAME = "flowdesk"
DB_RUNTIME = "flowdesk_runtime"
DB_BOOTSTRAP = "flowdesk_bootstrap"
DB_OWNER = "flowdesk_schema_owner"
DB_MIGRATOR = "flowdesk_migrator"


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    db_host: str = Field(min_length=1)
    db_port: int = Field(default=5432, gt=0, le=65535)
    db_password: SecretStr = Field(min_length=16)
    redis_url: RedisDsn
    ready_timeout: float = Field(default=2.0, gt=0.1, le=5)
    queue_namespace: str = Field(pattern=r"^flowdesk-[a-z0-9-]{1,48}$")

    @classmethod
    def from_env(cls, env: Mapping[str, str] = os.environ) -> "Settings":
        names = {
            "db_host": "FLOWDESK_DB_HOST",
            "db_port": "FLOWDESK_DB_PORT",
            "db_password": "FLOWDESK_DATABASE_PASSWORD",
            "redis_url": "FLOWDESK_REDIS_URL",
            "ready_timeout": "FLOWDESK_READY_TIMEOUT_SECONDS",
            "queue_namespace": "FLOWDESK_QUEUE_NAMESPACE",
        }
        return cls.model_validate({key: env[var] for key, var in names.items() if var in env})

    def db_options(self) -> dict[str, str | int]:
        return {
            "host": self.db_host,
            "port": self.db_port,
            "dbname": DB_NAME,
            "user": DB_RUNTIME,
            "password": self.db_password.get_secret_value(),
            "connect_timeout": 2,
            "options": "-c statement_timeout=1100 -c timezone=UTC",
        }
