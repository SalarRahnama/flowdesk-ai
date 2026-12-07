import asyncio
import json
import logging
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Literal

import psycopg
from fastapi import FastAPI, Request, Response
from pydantic import BaseModel, ValidationError
from redis.asyncio import Redis
from starlette.concurrency import run_in_threadpool

from .knowledge_api import router as knowledge_router
from .knowledge_limits import UploadLimits
from .migrate import REVISION
from .retrieval_api import router as retrieval_router
from .settings import Settings
from .staff_api import install_staff
from .staff_db import runtime_pool
from .staff_security import PASSWORDS, StaffSettings
from .support_api import public_router
from .support_api import router as support_router

logger = logging.getLogger("flowdesk")
Dependency = Literal["available", "unavailable"]
Check = Callable[[], Awaitable[None]]

VECTOR_QUERY = """
SELECT current_database(), current_user, current_setting('server_version'), e.extversion,
       '[1,2,3]'::extensions.vector OPERATOR(extensions.<->) '[1,2,7]'::extensions.vector,
       NOT (r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls)
         AND NOT pg_has_role(r.oid, 'flowdesk_schema_owner', 'MEMBER')
         AND NOT has_database_privilege(current_database(), 'CREATE')
         AND NOT has_database_privilege(current_database(), 'TEMP')
         AND NOT has_schema_privilege('extensions', 'CREATE')
         AND NOT has_schema_privilege('public', 'CREATE')
         AND d.datdba = 'flowdesk_schema_owner'::regrole
         AND n.nspowner = 'flowdesk_schema_owner'::regrole
FROM pg_extension e JOIN pg_namespace n ON e.extnamespace = n.oid
JOIN pg_roles r ON r.rolname = current_user
JOIN pg_database d ON d.datname = current_database()
WHERE e.extname = 'vector' AND n.nspname = 'extensions'
"""


class LiveResponse(BaseModel):
    status: Literal["live"] = "live"


class ReadyResponse(BaseModel):
    status: Literal["ready", "unavailable"]
    database: Dependency
    redis: Dependency


def log_event(level: int, code: str, **fields: str) -> None:
    logger.log(level, json.dumps({"event": code, **fields}, separators=(",", ":")))


async def database_evidence(settings: Settings, *, require_identity: bool = False) -> dict:
    async with await psycopg.AsyncConnection.connect(**settings.db_options()) as conn:
        result = await (await conn.execute(VECTOR_QUERY)).fetchone()
        if require_identity:
            revision = await (
                await conn.execute("SELECT flowdesk_api.schema_revision()")
            ).fetchone()
            if revision != (REVISION,):
                raise RuntimeError("identity migration revision mismatch")
    if not result:
        raise RuntimeError("vector extension unavailable")
    db, role, server_version, vector_version, distance, restricted = result
    if db != "flowdesk" or role != "flowdesk_runtime" or distance != 4 or not restricted:
        raise RuntimeError("infrastructure bootstrap mismatch")
    return {
        "database": db,
        "role": role,
        "server_version": server_version,
        "vector_version": vector_version,
        "distance": distance,
        "restricted": restricted,
    }


async def _check(name: str, probe: Check, deadline: float) -> Dependency:
    try:
        async with asyncio.timeout(deadline):
            await probe()
    except Exception as exc:
        log_event(logging.WARNING, "dependency_unavailable", name=name, error=type(exc).__name__)
        return "unavailable"
    return "available"


def create_app(
    settings: Settings | None = None,
    database_check: Check | None = None,
    redis_check: Check | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            config = settings or Settings.from_env()
        except ValidationError:
            log_event(logging.ERROR, "configuration_invalid")
            raise RuntimeError("FlowDesk configuration is missing or invalid") from None
        try:
            staff_config = StaffSettings.from_env()
        except (KeyError, ValueError):
            raise RuntimeError("FlowDesk staff configuration is missing or unsafe") from None
        client: Redis = Redis.from_url(
            str(config.redis_url), socket_connect_timeout=1, socket_timeout=1
        )

        async def check_database() -> None:
            await database_evidence(config, require_identity=True)

        async def check_redis() -> None:
            if not await client.ping():
                raise RuntimeError("broker unavailable")

        app.state.probes = (database_check or check_database, redis_check or check_redis)
        app.state.deadline = config.ready_timeout
        app.state.staff = staff_config
        app.state.redis = client
        app.state.namespace = config.queue_namespace
        app.state.knowledge_limits = UploadLimits.from_env()
        app.state.knowledge_uploads = {}
        app.state.password_slots = asyncio.Semaphore(4)
        app.state.dummy_verifier = await run_in_threadpool(
            PASSWORDS.hash, secrets.token_urlsafe(32)
        )
        pool = runtime_pool(config)
        app.state.staff_pool = pool
        await pool.open()
        log_event(logging.INFO, "api_started")
        try:
            yield
        finally:
            await pool.close()
            await client.aclose()
            log_event(logging.INFO, "api_stopped")

    app = FastAPI(title="FlowDesk Infrastructure", version="0.1.0", lifespan=lifespan)
    install_staff(app)
    app.include_router(public_router)
    app.include_router(support_router)
    app.include_router(knowledge_router)
    app.include_router(retrieval_router)

    @app.get("/health/live", operation_id="healthLive")
    async def live(response: Response) -> LiveResponse:
        response.headers["Cache-Control"] = "no-store"
        return LiveResponse()

    @app.get(
        "/health/ready",
        operation_id="healthReady",
        responses={503: {"model": ReadyResponse, "description": "A required dependency is down"}},
    )
    async def ready(request: Request, response: Response) -> ReadyResponse:
        db_probe, redis_probe = request.app.state.probes
        deadline = request.app.state.deadline
        db, broker = await asyncio.gather(
            _check("database", db_probe, deadline), _check("redis", redis_probe, deadline)
        )
        response.headers["Cache-Control"] = "no-store"
        if db == broker == "available":
            return ReadyResponse(status="ready", database=db, redis=broker)
        response.status_code = 503
        return ReadyResponse(status="unavailable", database=db, redis=broker)

    return app
