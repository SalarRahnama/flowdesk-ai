"""Redis transport smoke actor. Receipt keys never represent business effects."""

import json
import logging
import os
import time
from enum import StrEnum
from pathlib import Path
from threading import Event, Thread
from uuid import UUID

import dramatiq
from dramatiq.brokers.redis import RedisBroker
from dramatiq.middleware import CurrentMessage, Middleware
from redis import Redis
from redis.exceptions import RedisError

from .knowledge_source import LocalBlobStore
from .knowledge_worker import Dispatcher, process
from .settings import Settings

TTL = 900
RETRY_DELAY_MS = 2_500
HEARTBEAT_MS = 6_000
MAINTENANCE_CHANCE = 1_000_000
BARRIER_SECONDS = 20
logger = logging.getLogger(__name__)

if os.getenv("FLOWDESK_KNOWLEDGE_WORKER_THREADS", "2") not in {"1", "2"}:
    raise ValueError("Invalid worker thread limit")


class Mode(StrEnum):
    SUCCESS = "success"
    TRANSIENT = "transient"
    PERMANENT = "permanent"
    BEFORE_RECEIPT = "before_receipt"
    AFTER_RECEIPT = "after_receipt"
    GRACEFUL = "graceful"


class PermanentSmokeError(Exception):
    """Intentional non-retryable smoke failure."""


def parse_job(job_id: str, mode: str) -> tuple[str, Mode]:
    try:
        job = UUID(job_id)
        if str(job) != job_id or job.version != 4:
            raise ValueError
        return str(job), Mode(mode)
    except (AttributeError, TypeError, ValueError):
        raise PermanentSmokeError("invalid smoke job") from None


def smoke_client(settings: Settings) -> Redis:
    return Redis.from_url(
        str(settings.redis_url), socket_connect_timeout=1, socket_timeout=1, decode_responses=True
    )


def job_key(settings: Settings, job_id: str) -> str:
    return f"{settings.queue_namespace}:smoke:{job_id}"


class WorkerHeartbeat(Middleware):
    def __init__(self, namespace: str, client: Redis) -> None:
        self.key = f"{namespace}:worker-heartbeat"
        self.client = client
        self.stop = Event()
        self.thread: Thread | None = None

    def after_worker_boot(self, broker, worker) -> None:
        def heartbeat() -> None:
            while not self.stop.is_set():
                try:
                    self.client.set(self.key, str(time.time_ns()), ex=8)
                except RedisError:
                    logger.debug("worker heartbeat awaits Redis")
                self.stop.wait(2)

        self.thread = Thread(target=heartbeat, daemon=True)
        self.thread.start()

    def after_worker_shutdown(self, broker, worker) -> None:
        self.stop.set()
        if self.thread is not None:
            self.thread.join(timeout=2)


settings = Settings.from_env()
client = smoke_client(settings)
broker = RedisBroker(
    url=str(settings.redis_url),
    namespace=settings.queue_namespace,
    maintenance_chance=MAINTENANCE_CHANCE,
    heartbeat_timeout=HEARTBEAT_MS,
    socket_connect_timeout=1,
    socket_timeout=2,
)
broker.add_middleware(WorkerHeartbeat(settings.queue_namespace, client))
broker.add_middleware(CurrentMessage())
dramatiq.set_broker(broker)

RECORD_ATTEMPT = """
local attempt = redis.call('LLEN', KEYS[1]) + 1
local event = cjson.decode(ARGV[1])
event['attempt'] = attempt
redis.call('RPUSH', KEYS[1], cjson.encode(event))
redis.call('EXPIRE', KEYS[1], ARGV[2])
return attempt
"""


def now_ms() -> int:
    return time.time_ns() // 1_000_000


def wait_at_barrier(key: str, phase: str, attempt: int) -> None:
    client.set(f"{key}:barrier", json.dumps({"phase": phase, "attempt": attempt}), ex=TTL)
    deadline = time.monotonic() + BARRIER_SECONDS
    while time.monotonic() < deadline:
        if client.get(f"{key}:release") == phase:
            return
        time.sleep(0.1)
    if phase == "graceful":
        return
    raise PermanentSmokeError("interruption barrier expired")


@dramatiq.actor(
    queue_name="smoke",
    max_retries=2,
    min_backoff=RETRY_DELAY_MS,
    max_backoff=5_000,
    throws=(PermanentSmokeError,),
    time_limit=30_000,
)
def smoke(job_id: str, mode: str) -> None:
    job_id, scenario = parse_job(job_id, mode)
    key = job_key(settings, job_id)
    event = {"pid": os.getpid(), "at_ms": now_ms(), "mode": scenario}
    attempt = int(client.eval(RECORD_ATTEMPT, 1, f"{key}:attempts", json.dumps(event), TTL))

    if scenario == Mode.TRANSIENT and attempt == 1:
        client.set(f"{key}:failure", json.dumps({"kind": "transient", "at_ms": now_ms()}), ex=TTL)
        raise dramatiq.Retry("controlled transient failure", delay=RETRY_DELAY_MS)
    if scenario == Mode.PERMANENT:
        client.set(f"{key}:failure", json.dumps({"kind": "permanent", "at_ms": now_ms()}), ex=TTL)
        raise PermanentSmokeError("controlled permanent failure")

    if attempt == 1 and scenario == Mode.BEFORE_RECEIPT:
        wait_at_barrier(key, "before_receipt", attempt)
    if attempt == 1 and scenario == Mode.GRACEFUL:
        wait_at_barrier(key, "graceful", attempt)

    receipt = {"job_id": job_id, "status": "succeeded", "attempt": attempt, "at_ms": now_ms()}
    written = client.set(f"{key}:receipt", json.dumps(receipt), nx=True, ex=TTL)
    if written and attempt == 1 and scenario == Mode.AFTER_RECEIPT:
        wait_at_barrier(key, "after_receipt", attempt)


@dramatiq.actor(queue_name="knowledge", max_retries=0, time_limit=85_000)
def ingest_knowledge(job_id: str = "", *extra, **metadata) -> None:
    if extra or metadata:
        return
    try:
        identity = UUID(job_id)
        if str(identity) != job_id or identity.version != 4:
            return
    except (AttributeError, TypeError, ValueError):
        return
    try:
        process(
            settings, client, LocalBlobStore(Path(os.environ["FLOWDESK_SOURCE_ROOT"])), identity
        )
    except Exception as error:
        logger.warning(
            "knowledge_attempt_interrupted job=%s type=%s", identity, type(error).__name__
        )


if os.environ.get("FLOWDESK_SOURCE_ROOT") and os.environ.get("FLOWDESK_SCHEDULER_PASSWORD"):
    broker.add_middleware(Dispatcher(settings, ingest_knowledge.send))
