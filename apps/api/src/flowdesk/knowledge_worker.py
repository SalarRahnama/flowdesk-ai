"""Execute a fenced ingestion lease and redispatch durable PostgreSQL work."""

import json
import logging
import os
import re
import time
from collections.abc import Callable
from dataclasses import asdict
from threading import Event, Thread, get_ident
from uuid import UUID

import psycopg
from dramatiq.middleware import CurrentMessage, Middleware
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from redis.exceptions import RedisError

from .knowledge_source import (
    PARSER,
    PROFILE,
    DeterministicEmbedding,
    LocalBlobStore,
    SourceError,
    chunks,
)
from .settings import Settings

logger = logging.getLogger(__name__)
SCHEMA = "flowdesk_knowledge"


def connect(settings: Settings, *, scheduler: bool = False):
    options = settings.db_options() | {
        "user": "flowdesk_scheduler" if scheduler else "flowdesk_worker",
        "options": "-c statement_timeout=3000 -c lock_timeout=1500 -c timezone=UTC",
    }
    if scheduler:
        options["password"] = os.environ["FLOWDESK_SCHEDULER_PASSWORD"]
    return psycopg.connect(**options, row_factory=dict_row)


def claim(conn, job_id: UUID):
    return conn.execute(f"SELECT * FROM {SCHEMA}.claim_job(%s)", (job_id,)).fetchone()


def finish(conn, job_id: UUID, generation: int, output):
    return conn.execute(
        f"SELECT {SCHEMA}.finish_job(%s,%s,%s) AS accepted",
        (job_id, generation, Jsonb([asdict(chunk) for chunk in output])),
    ).fetchone()["accepted"]


def fail(conn, job_id: UUID, generation: int, error: SourceError):
    return conn.execute(
        f"SELECT {SCHEMA}.fail_job(%s,%s,%s) AS accepted",
        (job_id, generation, error.code),
    ).fetchone()["accepted"]


def publish_slots(conn) -> list[UUID]:
    return [
        row["job_id"] for row in conn.execute(f"SELECT {SCHEMA}.publish_due() AS job_id").fetchall()
    ]


class Dispatcher(Middleware):
    """One loop per Dramatiq worker process, stopped before joining actor threads."""

    def __init__(self, settings: Settings, send: Callable[[str], object]):
        self.settings = settings
        self.send = send
        self.stop = Event()
        self.thread: Thread | None = None

    def after_worker_boot(self, broker, worker):
        self.thread = Thread(target=self.run, name="knowledge-redispatch", daemon=True)
        self.thread.start()

    def before_worker_shutdown(self, broker, worker):
        self.stop.set()
        if self.thread is not None:
            self.thread.join(timeout=6)

    def run(self):
        while not self.stop.is_set():
            try:
                with connect(self.settings, scheduler=True) as conn:
                    ids = publish_slots(conn)
                for job_id in ids:
                    if self.stop.is_set():
                        break
                    self.send(str(job_id))
                    logger.info("knowledge_notification job=%s", job_id)
            except RedisError:
                logger.warning("knowledge_publication_unavailable")
            except psycopg.Error:
                logger.warning("knowledge_scheduler_database_unavailable")
            self.stop.wait(2)


class QualificationBarrier:
    """Isolated smoke controls. Durable messages always carry one job ID."""

    def __init__(self, settings, redis, job_id):
        self.redis = redis
        self.key = f"{settings.queue_namespace}:knowledge:test:{job_id}"
        self.scenario = None
        if os.environ.get("FLOWDESK_AUTH_MODE") == "test" and re.fullmatch(
            r"flowdesk-cp01-[a-f0-9]{12}", settings.queue_namespace
        ):
            self.scenario = redis.get(f"{self.key}:scenario")
        if self.scenario:
            message = CurrentMessage.get_current_message()
            if message is not None:
                redis.rpush(
                    f"{self.key}:deliveries",
                    json.dumps(
                        {
                            "message_id": message.message_id,
                            "pid": os.getpid(),
                            "thread": get_ident(),
                        }
                    ),
                )
                redis.expire(f"{self.key}:deliveries", 180)

    def mark(self, generation, phase):
        self.redis.set(
            f"{self.key}:{generation}:{phase}",
            json.dumps({"pid": os.getpid(), "generation": generation, "phase": phase}),
            ex=180,
        )

    def wait(self, generation, phase):
        self.mark(generation, phase)
        deadline = time.monotonic() + 23
        while time.monotonic() < deadline:
            if self.redis.get(f"{self.key}:{generation}:release") == phase:
                return
            time.sleep(0.05)


class QualificationRollback(Exception):
    """Abort the real final transaction before its commit."""


def process(settings: Settings, redis, store: LocalBlobStore, job_id: UUID) -> None:
    barrier = QualificationBarrier(settings, redis, job_id)
    with connect(settings) as conn:
        lease = claim(conn, job_id)
    if lease is None:
        if barrier.scenario == "compete":
            barrier.mark(0, "claim_denied")
        return
    generation = lease["generation"]
    started = time.monotonic()
    logger.info("knowledge_claim job=%s generation=%d", job_id, generation)
    if barrier.scenario == "fence" or (
        barrier.scenario in {"kill_claim", "graceful", "compete"} and generation == 1
    ):
        barrier.wait(generation, "claimed")
    try:
        if barrier.scenario == "exhaust" or (barrier.scenario == "transient" and generation == 1):
            raise SourceError("storage_unavailable")
        if (lease["mime_type"], lease["parser_revision"], lease["embedding_profile"]) != (
            "text/plain",
            PARSER,
            PROFILE,
        ):
            raise SourceError("invalid_contract")
        source = store.read(lease["org_id"], lease["blob_key"], lease["source_checksum"])
        if len(source) != lease["source_bytes"]:
            raise SourceError("source_integrity")
        output = chunks(source, DeterministicEmbedding())
    except SourceError as error:
        with connect(settings) as conn:
            recorded = fail(conn, job_id, generation, error)
        logger.info(
            "knowledge_failure job=%s generation=%d class=%s recorded=%s",
            job_id,
            generation,
            error.code,
            recorded,
        )
        return
    try:
        with connect(settings) as conn:
            recorded = finish(conn, job_id, generation, output)
            if recorded and barrier.scenario == "rollback" and generation == 1:
                barrier.wait(generation, "precommit")
                raise QualificationRollback
    except QualificationRollback:
        barrier.mark(generation, "rolled_back")
        return
    if barrier.scenario == "fence":
        barrier.mark(generation, "committed" if recorded else "stale")
    if recorded and barrier.scenario == "ack" and generation == 1:
        barrier.wait(generation, "committed")
    logger.info(
        "knowledge_result job=%s generation=%d recorded=%s duration_ms=%d",
        job_id,
        generation,
        recorded,
        round((time.monotonic() - started) * 1000),
    )
