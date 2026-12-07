"""Execute a fenced ingestion lease and redispatch durable PostgreSQL work."""

import json
import logging
import os
import re
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import asdict
from itertools import batched
from threading import Event, Thread, get_ident
from uuid import UUID

import psycopg
from dramatiq.middleware import CurrentMessage, Middleware
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from redis.exceptions import RedisError

from .embedding import SEMANTIC, EmbeddingError, SemanticClient
from .knowledge_parse import PARSERS, build_chunks
from .knowledge_parser import parse
from .knowledge_source import (
    MAX_UPLOAD_BYTES,
    PARSER,
    PROFILE,
    DeterministicEmbedding,
    LocalBlobStore,
    SourceError,
    chunks,
    digest,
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
        (job_id, generation, Jsonb(output)),
    ).fetchone()["accepted"]


def fail(conn, job_id: UUID, generation: int, error: SourceError):
    return conn.execute(
        f"SELECT {SCHEMA}.fail_job(%s,%s,%s) AS accepted",
        (job_id, generation, error.code),
    ).fetchone()["accepted"]


def renew(conn, job_id: UUID, generation: int) -> bool:
    return conn.execute(
        f"SELECT {SCHEMA}.renew_job(%s,%s) AS accepted", (job_id, generation)
    ).fetchone()["accepted"]


@contextmanager
def heartbeat(settings, job_id, generation):
    stop, lost = Event(), Event()

    def run():
        while not stop.wait(4):
            try:
                with connect(settings) as conn:
                    alive = renew(conn, job_id, generation)
            except psycopg.Error:
                alive = False
            logger.info(
                "knowledge_renew job=%s generation=%d accepted=%s", job_id, generation, alive
            )
            if not alive:
                lost.set()
                return

    thread = Thread(target=run, daemon=True)
    thread.start()
    try:
        yield lost
    finally:
        stop.set()
        thread.join(timeout=5)


def process_source(settings, store, lease, job_id, barrier):
    revision = lease["parser_revision"]
    modern = revision in PARSERS
    if (
        lease["embedding_profile"] != PROFILE
        or lease["mime_type"] != (PARSERS[revision] if modern else "text/plain")
        or not (modern or revision == PARSER)
    ):
        raise SourceError("invalid_contract")
    source_key = (lease["org_id"], lease["blob_key"], lease["source_checksum"])
    if modern:
        store = LocalBlobStore(store.root, MAX_UPLOAD_BYTES)
    source = store.read(*source_key)
    if len(source) != lease["source_bytes"]:
        raise SourceError("source_integrity")
    if not modern:
        return [asdict(chunk) for chunk in chunks(source, DeterministicEmbedding())]
    with heartbeat(settings, job_id, lease["generation"]) as lost:
        if barrier.scenario == "long" and lease["generation"] == 1:
            barrier.wait(lease["generation"], "renewing")
        started = time.monotonic()
        pages = parse(revision, source, lost)
        parsed = time.monotonic()
        output = build_chunks(pages, revision, DeterministicEmbedding())
        normalized = "\n\n".join(pages)
        checksum = digest(normalized.encode())
        del source
        store.read(*source_key)
        if lost.is_set():
            raise SourceError("lease_lost")
        logger.info(
            "knowledge_parse job=%s generation=%d parser=%s bytes=%d chars=%d chunks=%d "
            "parse_ms=%d chunk_embed_ms=%d",
            job_id,
            lease["generation"],
            revision,
            lease["source_bytes"],
            len(normalized),
            len(output),
            round((parsed - started) * 1000),
            round((time.monotonic() - parsed) * 1000),
        )
    with connect(settings) as conn:
        if not renew(conn, job_id, lease["generation"]):
            raise SourceError("lease_lost")
    return {
        "chunks": [asdict(chunk) for chunk in output],
        "source_checksum": lease["source_checksum"],
        "normalized_checksum": checksum,
        "normalized_chars": len(normalized),
    }


def index_source(settings, lease, job_id, barrier):
    generation = lease["generation"]
    if lease["embedding_profile"] != SEMANTIC:
        raise SourceError("incompatible_profile")
    with connect(settings) as conn:
        chunks = conn.execute(
            f"SELECT * FROM {SCHEMA}.reindex_input(%s,%s)", (job_id, generation)
        ).fetchall()
    if not chunks or len(chunks) > 128:
        raise SourceError("embedding_input_limit")
    output = []
    with heartbeat(settings, job_id, generation) as lost:
        if barrier.scenario == "index_hold" and generation == 1:
            barrier.wait(generation, "indexing")
        try:
            client = SemanticClient()
            for group in batched(chunks, 4):
                mapped = client.passages([item["content"] for item in group], lost)
                for item, units in zip(group, mapped, strict=True):
                    for unit in units:
                        output.append(
                            {
                                "chunk_id": str(item["chunk_id"]),
                                "source_start": item["source_start"] + unit.start,
                                "source_end": item["source_start"] + unit.end,
                                "tokens": unit.tokens,
                                "vector": json.dumps(
                                    unit.vector, separators=(",", ":"), allow_nan=False
                                ),
                            }
                        )
        except EmbeddingError:
            raise SourceError("lease_lost" if lost.is_set() else "embedding_unavailable") from None
        if lost.is_set():
            raise SourceError("lease_lost")
    with connect(settings) as conn:
        if not renew(conn, job_id, generation):
            raise SourceError("lease_lost")
    if len(output) > 512:
        raise SourceError("embedding_input_limit")
    return output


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
        indexing = lease["parser_revision"] == "semantic-reindex-v1"
        output = (
            index_source(settings, lease, job_id, barrier)
            if indexing
            else process_source(settings, store, lease, job_id, barrier)
        )
        if barrier.scenario == "withdraw_during_parse":
            barrier.wait(generation, "before_finish")
    except SourceError as error:
        if error.code == "lease_lost":
            logger.info("knowledge_lease_lost job=%s generation=%d", job_id, generation)
            return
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
            if indexing:
                recorded = conn.execute(
                    f"SELECT {SCHEMA}.finish_reindex(%s,%s,%s) AS accepted",
                    (job_id, generation, Jsonb(output)),
                ).fetchone()["accepted"]
            else:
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
