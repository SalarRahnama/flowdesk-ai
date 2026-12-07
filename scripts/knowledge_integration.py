"""Verify CP03-A against PostgreSQL, Redis and the real Compose worker."""

import json
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

SCHEMA = "flowdesk_knowledge"
FIXTURE = "Shipping guide\n\nOrders ship in three days.\n\nStaff review transit delays.\n"
EXPECTED = ("Shipping guide", "Orders ship in three days.", "Staff review transit delays.")
ROOT = Path(__file__).resolve().parents[1]


class KnowledgeExperiments:
    def __init__(self, project, wait_for, require):
        self.p = project
        self.wait_for = wait_for
        self.require = require
        self.probe = (ROOT / "scripts/knowledge_probe.py").read_text(encoding="utf-8")

    def sql(self, source):
        return self.p.compose(
            "exec",
            "-T",
            "db",
            "psql",
            "-X",
            "-U",
            "flowdesk_bootstrap",
            "-d",
            "flowdesk",
            "-v",
            "ON_ERROR_STOP=1",
            "-Atq",
            "-c",
            source,
        )

    def accept(self, mode="hold", org="shop-a", operation=None):
        key = str(operation or uuid4())
        raw = self.p.compose(
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "migrate",
            "python",
            "-c",
            self.probe,
            mode,
            org,
            key,
            input_text=FIXTURE,
            allowed=(47,) if mode == "producer_exit" else (0,),
        )
        return json.loads(raw)

    def simple_accept(self, org, key):
        return json.loads(
            self.p.compose(
                "run",
                "--rm",
                "--no-deps",
                "-T",
                "migrate",
                "python",
                "-m",
                "flowdesk.knowledge_operator",
                "accept",
                org,
                str(UUID(int=301)),
                str(key),
                "Synthetic qualification policy",
                "--scope",
                "shipping",
                input_text=FIXTURE,
            )
        )

    def clock(self):
        return time.monotonic()

    def state(self, job):
        job = UUID(str(job))
        value = self.sql(f"""SELECT row_to_json(s) FROM (
            SELECT j.id,o.slug AS organization,j.state,j.phase,j.attempts,j.generation,
                   j.publication_attempts,
                   j.due_at,j.created_at,j.updated_at,j.lease_until,j.last_claimed_at,j.deadline_at,
                   j.lease_until <= clock_timestamp() AS lease_expired,
                   j.failure_code,j.terminal_receipt,
                   v.processing_state,v.publication_state,
                   (SELECT count(*) FROM {SCHEMA}.knowledge_chunks c
                    WHERE (c.org_id,c.version_id)=(j.org_id,j.version_id)) AS chunk_count,
                   (SELECT encode(sha256(convert_to(string_agg(
                       concat_ws(':',ordinal,source_start,source_end,checksum,embedding::text),
                       ',' ORDER BY ordinal),'UTF8')),'hex') FROM {SCHEMA}.knowledge_chunks c
                    WHERE (c.org_id,c.version_id)=(j.org_id,j.version_id)) AS output_digest
            FROM {SCHEMA}.durable_jobs j JOIN {SCHEMA}.knowledge_document_versions v
                ON (v.org_id,v.id)=(j.org_id,j.version_id)
            JOIN flowdesk_identity_data.organizations o ON o.id=j.org_id WHERE j.id='{job}'
        ) s""")
        return json.loads(value) if value else None

    def reaches(self, job, test, description, timeout=35):
        def find():
            state = self.state(job)
            return state if state and test(state) else None

        return self.wait_for(description, find, timeout)

    def redis(self, *args):
        return self.p.compose("exec", "-T", "redis", "redis-cli", "--raw", *args)

    def key(self, job, tail):
        return f"{self.p.name}:knowledge:test:{UUID(str(job))}:{tail}"

    def scenario(self, job, name):
        self.require(
            self.redis("SET", self.key(job, "scenario"), name, "EX", "180") == "OK",
            "scenario setup",
        )

    def release(self, job, generation, phase):
        self.redis("SET", self.key(job, f"{generation}:release"), phase, "EX", "180")

    def marker(self, job, generation, phase):
        value = self.wait_for(
            f"knowledge barrier {phase} generation {generation}",
            lambda: self.redis("GET", self.key(job, f"{generation}:{phase}")),
            30,
        )
        return json.loads(value)

    def wake(self, job):
        self.sql(
            f"UPDATE {SCHEMA}.durable_jobs SET next_publish_at=clock_timestamp() "
            f"WHERE id='{UUID(str(job))}'"
        )

    def notify(self, job, n=1):
        return json.loads(
            self.p.compose(
                "exec",
                "-T",
                "worker",
                "python",
                "-c",
                "import json,sys; from flowdesk.worker import ingest_knowledge; "
                "print(json.dumps([ingest_knowledge.send(sys.argv[1]).message_id "
                "for _ in range(int(sys.argv[2]))]))",
                str(UUID(str(job))),
                str(n),
            )
        )

    def deliveries(self, job):
        return [
            json.loads(line)
            for line in self.redis("LRANGE", self.key(job, "deliveries"), "0", "-1").splitlines()
        ]

    def completed(self, job, attempts=1):
        result = self.reaches(job, lambda s: s["state"] == "complete", "durable completion")
        receipt = result["terminal_receipt"]
        self.require(
            (
                result["attempts"],
                result["generation"],
                result["chunk_count"],
                result["processing_state"],
                result["publication_state"],
                result["organization"],
            )
            == (attempts, attempts, len(EXPECTED), "staged", "unpublished", result["organization"]),
            "completion state mismatch",
        )
        self.require(
            receipt["job_id"] == str(job)
            and receipt["chunk_count"] == len(EXPECTED)
            and receipt["profile"] == "offline-sha256-unit-v1"
            and receipt["output_digest"] == result["output_digest"],
            "durable receipt mismatch",
        )
        return result

    def dead(self, job, attempts, reason):
        result = self.reaches(job, lambda s: s["state"] == "dead", "durable dead outcome")
        self.require(
            (
                result["attempts"],
                result["generation"],
                result["failure_code"],
                result["chunk_count"],
                result["processing_state"],
                result["publication_state"],
            )
            == (attempts, attempts, reason, 0, "failed", "unpublished"),
            "dead outcome mismatch",
        )
        self.require(
            result["terminal_receipt"]["job_id"] == str(job)
            and result["terminal_receipt"]["reason"] == reason,
            "dead receipt mismatch",
        )
        return result

    def emit(self, experiment, initial, final, start, **observed):
        self.p.log(
            kind="knowledge_experiment",
            experiment=experiment,
            initial=initial,
            final=final,
            elapsed_ms=round((self.clock() - start) * 1000),
            outcome="passed",
            **observed,
        )

    def interrupt(self, signal="SIGKILL"):
        prior = self.p.check_ownership("worker")["State"]["StartedAt"]
        self.p.compose("kill", "-s", signal, "worker")
        state = self.p.check_ownership("worker")["State"]
        self.require(state["ExitCode"] == 137 and not state["Running"], "expected worker SIGKILL")
        self.p.compose("start", "worker")
        self.require(
            self.p.check_ownership("worker")["State"]["StartedAt"] != prior, "worker restart"
        )
        return state["ExitCode"]

    def run(self):
        self.success_and_acceptance()
        self.delivery_and_claim()
        self.retry_and_dependencies()
        self.completion_and_shutdown()
        self.privileges()
        return self

    def privileges(self):
        source = (ROOT / "scripts/knowledge_privileges.py").read_text(encoding="utf-8")
        a, b = self.comparison
        posture = json.loads(
            self.p.compose(
                "run",
                "--rm",
                "--no-deps",
                "-T",
                "migrate",
                "python",
                "-c",
                source,
                "owner",
                a["document_id"],
                a["version_id"],
                b["document_id"],
                b["version_id"],
                a["job_id"],
            )
        )
        job = self.accept()["job_id"]
        logins = json.loads(
            self.p.compose(
                "exec",
                "-T",
                "worker",
                "python",
                "-c",
                source,
                "worker",
                job,
            )
        )
        self.require(self.state(job)["attempts"] == 0, "rolled-back qualification claim persisted")
        self.p.compose(
            "exec",
            "-T",
            "worker",
            "python",
            "-c",
            "import sys; from flowdesk.worker import ingest_knowledge; "
            "ingest_knowledge.send_with_options(args=(sys.argv[1],), org_id=sys.argv[2])",
            job,
            str(UUID(int=102)),
        )
        self.require(
            self.completed(job)["organization"] == "shop-a",
            "broker supplied tenant became authority",
        )
        self.p.log(kind="knowledge_privileges", **posture, **logins, broker_scope_ignored=True)

    def success_and_acceptance(self):
        start = self.clock()
        operation = uuid4()
        accepted = self.simple_accept("shop-a", operation)
        job = accepted["job_id"]
        result = self.completed(job)
        self.require(
            self.simple_accept("shop-a", operation) == accepted, "logical accept replay mismatch"
        )
        comparison = self.simple_accept("shop-b", operation)
        self.require(
            self.completed(comparison["job_id"])["organization"] == "shop-b", "B source binding"
        )
        rows = json.loads(
            self.sql(f"""SELECT json_agg(row_to_json(c) ORDER BY ordinal) FROM
            (SELECT ordinal,source_start, source_end, content, checksum, embedding::text AS vector,
            extensions.vector_dims(embedding) AS dimension,
            embedding OPERATOR(extensions.<->) embedding AS self_distance
            FROM {SCHEMA}.knowledge_chunks WHERE version_id='{UUID(accepted["version_id"])}') c""")
        )
        for row, expected in zip(rows, EXPECTED, strict=True):
            self.require(
                FIXTURE[row["source_start"] : row["source_end"]] == row["content"] == expected
                and row["dimension"] == 16
                and row["self_distance"] == 0,
                "stored chunk evidence",
            )
        self.comparison = (accepted, comparison)
        self.emit(
            "J01",
            {"state": "pending", "operation": str(operation)},
            result,
            start,
            vector_dimensions=16,
            chunks=len(rows),
            separate_org_same_operation=True,
        )

        start = self.clock()
        ids = self.accept("rollback")
        absent = self.sql(f"""SELECT count(*) FROM (
            SELECT id FROM {SCHEMA}.knowledge_documents WHERE id='{UUID(ids["document_id"])}'
            UNION ALL SELECT id FROM {SCHEMA}.knowledge_document_versions
                WHERE id='{UUID(ids["version_id"])}'
            UNION ALL SELECT id FROM {SCHEMA}.durable_jobs WHERE id='{UUID(ids["job_id"])}') s""")
        self.require(absent == "0", "partial acceptance survived rollback")
        self.emit(
            "J02",
            {"state": "transaction_open", "organization": "shop-a", **ids},
            {"state": "absent", "accepted_rows": 0},
            start,
            sqlstate="22012",
        )

        start = self.clock()
        job = self.accept("producer_exit")["job_id"]
        done = self.completed(job)
        self.require(done["publication_attempts"] >= 1, "sweeper did not rediscover committed work")
        self.emit(
            "J03", {"state": "pending", "producer_exit": 47}, done, start, manual_notifications=0
        )

    def delivery_and_claim(self):
        start = self.clock()
        job = self.accept()["job_id"]
        self.scenario(job, "duplicates")
        original = self.state(job)
        ids = self.notify(job, 3)
        result = self.completed(job)
        self.wait_for("all duplicate deliveries", lambda: len(self.deliveries(job)) >= 3)
        self.require(
            set(ids).issubset({d["message_id"] for d in self.deliveries(job)}),
            "duplicate messages did not reach actual actors",
        )
        self.require(
            self.state(job)["terminal_receipt"] == result["terminal_receipt"],
            "duplicate changed receipt",
        )
        self.emit("J04", original, result, start, notifications=len(ids))

        start = self.clock()
        job = self.accept()["job_id"]
        self.scenario(job, "compete")
        before = self.state(job)
        self.notify(job, 2)
        self.marker(job, 1, "claimed")
        self.marker(job, 0, "claim_denied")
        self.require(
            len({d["thread"] for d in self.deliveries(job)}) >= 2, "second executor missing"
        )
        held = self.state(job)
        self.require(
            (held["state"], held["generation"], held["attempts"]) == ("leased", 1, 1),
            "concurrent lease",
        )
        self.release(job, 1, "claimed")
        self.emit(
            "J05",
            before,
            self.completed(job),
            start,
            active_generation=1,
            competing_claim_denied=True,
        )

        start = self.clock()
        job = self.accept()["job_id"]
        self.scenario(job, "kill_claim")
        self.wake(job)
        barrier = self.marker(job, 1, "claimed")
        before = self.state(job)
        self.require(
            before["chunk_count"] == 0 and before["terminal_receipt"] is None, "pre-kill effect"
        )
        exit_code = self.interrupt()
        self.emit(
            "J06", before, self.completed(job, 2), start, exit_code=exit_code, barrier=barrier
        )

        start = self.clock()
        job = self.accept()["job_id"]
        self.scenario(job, "fence")
        self.wake(job)
        first = self.marker(job, 1, "claimed")
        before = self.state(job)
        second = self.marker(job, 2, "claimed")
        self.release(job, 1, "claimed")
        self.marker(job, 1, "stale")
        held = self.state(job)
        self.require(
            (held["generation"], held["chunk_count"], held["terminal_receipt"]) == (2, 0, None),
            "stale generation changed persisted effects",
        )
        self.release(job, 2, "claimed")
        self.emit(
            "J07",
            before,
            self.completed(job, 2),
            start,
            first_claim=first,
            recovered_claim=second,
            stale_rejected=True,
        )

    def retry_and_dependencies(self):
        start = self.clock()
        job = self.accept()["job_id"]
        self.scenario(job, "transient")
        self.notify(job)
        pending = self.reaches(
            job, lambda s: s["state"] == "pending" and s["attempts"] == 1, "persisted retry due"
        )
        result = self.completed(job, 2)
        self.require(
            datetime.fromisoformat(result["last_claimed_at"])
            >= datetime.fromisoformat(pending["due_at"]),
            "retry ran before persisted due time",
        )
        self.emit("J08", pending, result, start, retry_delay_seconds=2)

        start = self.clock()
        job = self.accept("invalid")["job_id"]
        before = self.state(job)
        self.notify(job)
        self.emit("J09", before, self.dead(job, 1, "invalid_utf8"), start)

        start = self.clock()
        job = self.accept()["job_id"]
        self.scenario(job, "exhaust")
        before = self.state(job)
        self.notify(job)
        result = self.dead(job, 3, "storage_unavailable")
        previous = len(self.deliveries(job))
        self.notify(job)
        self.wait_for("dead job redelivery", lambda: len(self.deliveries(job)) > previous)
        self.require(
            self.state(job)["terminal_receipt"] == result["terminal_receipt"],
            "dead outcome changed",
        )
        self.emit("J10", before, result, start, attempt_budget=3)

        start = self.clock()
        redis = self.p.check_ownership("redis")["Id"]
        self.p.compose("stop", "--timeout", "5", "redis")
        try:
            self.require(
                not self.p.check_ownership("redis")["State"]["Running"], "Redis did not stop"
            )
            job = self.simple_accept("shop-a", uuid4())["job_id"]
            pending = self.state(job)
            self.require(
                (pending["state"], pending["attempts"], pending["chunk_count"])
                == ("pending", 0, 0),
                "expected committed work during Redis outage",
            )
        finally:
            self.p.compose("start", "redis")
        self.require(self.p.check_ownership("redis")["Id"] == redis, "Redis container was replaced")
        self.emit("J11", pending, self.completed(job), start, redis_restarted=True)

    def completion_and_shutdown(self):
        start = self.clock()
        job = self.accept()["job_id"]
        self.scenario(job, "rollback")
        self.notify(job)
        self.marker(job, 1, "precommit")
        pending = self.state(job)
        self.require(
            (pending["chunk_count"], pending["processing_state"], pending["terminal_receipt"])
            == (0, "pending", None),
            "uncommitted completion visible",
        )
        self.release(job, 1, "precommit")
        self.marker(job, 1, "rolled_back")
        after = self.state(job)
        self.require(
            (after["chunk_count"], after["processing_state"], after["terminal_receipt"])
            == (0, "pending", None),
            "effect survived rollback",
        )
        self.wake(job)
        self.emit("J12", pending, self.completed(job, 2), start, rolled_back=after)

        start = self.clock()
        job = self.accept()["job_id"]
        self.scenario(job, "ack")
        (message,) = self.notify(job)
        barrier = self.marker(job, 1, "committed")
        before = self.completed(job)
        exit_code = self.interrupt()

        def redelivered():
            return [d for d in self.deliveries(job) if d["message_id"] == message][1:]

        deliveries = self.wait_for("same Redis delivery after committed receipt", redelivered, 100)
        after = self.state(job)
        self.require(before == after, "ack loss changed committed job or domain output")
        self.emit(
            "J13",
            before,
            after,
            start,
            exit_code=exit_code,
            barrier=barrier,
            original_message=message,
            redeliveries=len(deliveries),
        )

        start = self.clock()
        job = self.accept()["job_id"]
        self.scenario(job, "graceful")
        self.notify(job)
        self.marker(job, 1, "claimed")
        before = self.state(job)
        self.p.check_ownership("worker")
        with ThreadPoolExecutor(max_workers=1) as pool:
            stopping = pool.submit(self.p.compose, "stop", "--timeout", "32", "worker", timeout=42)
            self.reaches(
                job, lambda s: s["lease_expired"], "lease expiry while shutdown drains", 20
            )
            self.release(job, 1, "claimed")
            stopping.result()
        elapsed = round((self.clock() - start) * 1000)
        exit_code = self.p.check_ownership("worker")["State"]["ExitCode"]
        self.require(
            exit_code == 0 and elapsed < 32_000 and self.state(job)["chunk_count"] == 0,
            "graceful shutdown produced unexpected effect",
        )
        self.p.compose("start", "worker")
        self.wake(job)
        self.emit(
            "J14", before, self.completed(job, 2), start, exit_code=exit_code, shutdown_ms=elapsed
        )

        start = self.clock()
        accepted = self.accept()
        job = accepted["job_id"]
        before = self.state(job)
        self.p.compose(
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "migrate",
            "python",
            "-c",
            self.probe,
            "corrupt",
            accepted["version_id"],
        )
        self.notify(job)
        self.emit("J15", before, self.dead(job, 1, "source_integrity"), start)
