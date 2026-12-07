"""Exercise infrastructure, identity and support in a uniquely labeled test project."""

import argparse
import json
import os
import secrets
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen
from uuid import uuid4

from knowledge_b_integration import KnowledgeB
from knowledge_integration import KnowledgeExperiments
from knowledge_workspace_integration import KnowledgeBrowser
from retrieval_integration import RetrievalSmoke

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ROOT / "infra/docker/compose.yaml"
CP01_BASELINE = "39decbd6d4ddb64163e06cbf424de003f91a585c"
RECOVERY_SECONDS = 180
SERVICES = {"api", "web", "worker", "db", "redis", "bootstrap", "migrate", "parser"}


class SmokeError(RuntimeError):
    pass


def require(condition, description):
    if not condition:
        raise SmokeError(description)


def wait_for(description, check, timeout=30):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        result = check()
        if result:
            return result
        time.sleep(0.35)
    raise SmokeError(f"timed out waiting for {description}")


def http(base, path):
    started = time.monotonic()
    try:
        try:
            with urlopen(f"{base}{path}", timeout=5) as response:
                status, body = response.status, json.load(response)
        except HTTPError as exc:
            status, body = exc.code, json.load(exc)
    except URLError:
        return None
    return {
        "status": status,
        "body": body,
        "duration_ms": round((time.monotonic() - started) * 1000),
    }


class Project:
    def __init__(self, evidence):
        self.name = f"flowdesk-cp01-{uuid4().hex[:12]}"
        self.secrets = [secrets.token_hex(32) for _ in range(6)]
        self.fixture_password = secrets.token_urlsafe(27)
        self.secrets.append(self.fixture_password)
        self.env = os.environ | {
            "POSTGRES_PASSWORD": self.secrets[0],
            "FLOWDESK_DATABASE_PASSWORD": self.secrets[1],
            "FLOWDESK_MIGRATION_PASSWORD": self.secrets[2],
            "FLOWDESK_CSRF_KEY": self.secrets[3],
            "FLOWDESK_WORKER_PASSWORD": self.secrets[4],
            "FLOWDESK_SCHEDULER_PASSWORD": self.secrets[5],
            "FLOWDESK_AUTH_MODE": "test",
            "FLOWDESK_LOGIN_WINDOW_SECONDS": "3",
            "FLOWDESK_KNOWLEDGE_FILE_BYTES": "10485760",
            "FLOWDESK_KNOWLEDGE_ACTIVE": "4",
            "FLOWDESK_KNOWLEDGE_PENDING": "4",
            "FLOWDESK_KNOWLEDGE_VERSIONS": "64",
            "FLOWDESK_KNOWLEDGE_STORAGE": "67108864",
            "FLOWDESK_KNOWLEDGE_ATTEMPTS": "3",
            "FLOWDESK_KNOWLEDGE_DEADLINE": "300",
            "FLOWDESK_KNOWLEDGE_WORKER_THREADS": "2",
            "FLOWDESK_KNOWLEDGE_PARSE_CHARS": "1000000",
        }
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            self.port = sock.getsockname()[1]
        self.env["FLOWDESK_WEB_HOST_PORT"] = str(self.port)
        self.evidence = evidence
        self.base = f"http://127.0.0.1:{self.port}"
        self.started_cleanup_scope = False

    def log(self, **payload):
        record = {"project": self.name, **payload}
        value = json.dumps(record, sort_keys=True)
        print(value, flush=True)
        with self.evidence.open("a", encoding="utf-8") as file:
            file.write(value + "\n")

    def command(self, *args, timeout=90, allowed=(0,), input_text=None):
        result = subprocess.run(
            args,
            cwd=ROOT,
            env=self.env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            input=input_text,
            timeout=timeout,
            check=False,
        )
        if result.returncode not in allowed:
            output = result.stdout + result.stderr
            for secret in self.secrets:
                output = output.replace(secret, "[redacted]")
            raise SmokeError(f"{' '.join(args[:7])}: exit {result.returncode}\n{output[-6000:]}")
        return result.stdout.strip()

    def compose(self, *args, timeout=90, allowed=(0,), input_text=None):
        return self.command(
            "docker",
            "compose",
            "-p",
            self.name,
            "-f",
            str(COMPOSE),
            *args,
            timeout=timeout,
            allowed=allowed,
            input_text=input_text,
        )

    def services(self):
        return self.compose("ps", "--all", "--format", "{{.Service}} {{.State}} {{.Health}}")

    def members(self, resource_type):
        operation = (
            ("container", "ls", "-aq")
            if resource_type == "container"
            else (resource_type, "ls", "-q")
        )
        return self.command(
            "docker",
            *operation,
            "--filter",
            f"label=com.docker.compose.project={self.name}",
        ).splitlines()

    def images(self):
        return self.command(
            "docker",
            "image",
            "ls",
            "--filter",
            f"label=com.docker.compose.project={self.name}",
            "--format",
            "{{.Repository}}:{{.Tag}}",
        ).splitlines()

    def check_ownership(self, service):
        require(service in SERVICES, "unrecognized Compose service")
        ids = self.compose("ps", "-aq", service).splitlines()
        require(len(ids) == 1, f"expected one {service} container")
        info = json.loads(self.command("docker", "container", "inspect", ids[0]))[0]
        labels = info["Config"]["Labels"]
        require(
            labels.get("com.docker.compose.project") == self.name
            and labels.get("com.docker.compose.service") == service,
            f"ownership check failed for {service}",
        )
        return info

    def verify_safe_project(self):
        require(
            self.command("git", "-C", str(ROOT), "rev-parse", "--show-toplevel") == ROOT.as_posix(),
            "run the smoke test in the FlowDesk repository",
        )
        require(COMPOSE.is_file(), "FlowDesk Compose definition missing")
        require(
            self.command("docker", "info", "--format", "{{.OSType}}") == "linux",
            "Linux Docker server required",
        )
        for kind in ("container", "network", "volume"):
            require(not self.members(kind), f"isolated project already owns a {kind}")
        require(not self.images(), "isolated project already owns a build image")

    def cleanup(self):
        if not self.started_cleanup_scope:
            return
        for kind in ("container", "network", "volume"):
            for resource in self.members(kind):
                info = json.loads(self.command("docker", kind, "inspect", resource))[0]
                labels = info["Config"]["Labels"] if kind == "container" else info["Labels"]
                require(
                    labels.get("com.docker.compose.project") == self.name,
                    "cleanup ownership mismatch",
                )
        self.compose("down", "--volumes", "--timeout", "32", timeout=100)
        for kind in ("container", "network", "volume"):
            require(not self.members(kind), f"test {kind} remained after cleanup")
        allowed = {f"{self.name}-api:cp01", f"{self.name}-db:latest", f"{self.name}-web:latest"}
        for image in self.images():
            require(image in allowed, "unexpected project image tag")
            info = json.loads(self.command("docker", "image", "inspect", image))[0]
            require(
                info["Config"]["Labels"].get("com.docker.compose.project") == self.name,
                "test image ownership mismatch",
            )
            self.command("docker", "image", "rm", image)
        require(not self.images(), "test image tag remained after cleanup")
        self.log(kind="cleanup", outcome="passed")

    def probe(self, *args):
        return json.loads(
            self.compose("exec", "-T", "api", "python", "-m", "flowdesk.probe", *args)
        )

    def observe(self, stage, ready, database="available", redis="available"):
        expected = 200 if ready else 503

        def read():
            state = {
                "direct_live": self.probe("live"),
                "direct_ready": self.probe("ready"),
                "proxy_live": http(self.base, "/api/health/live"),
                "proxy_ready": http(self.base, "/api/health/ready"),
            }
            if not all(state.values()):
                return None
            if [r["status"] for r in state.values()] != [200, expected, 200, expected]:
                return None
            dep = {
                "status": "ready" if ready else "unavailable",
                "database": database,
                "redis": redis,
            }
            if state["direct_ready"]["body"] != dep or state["proxy_ready"]["body"] != dep:
                return None
            require(
                max(
                    state["direct_ready"]["duration_ms"],
                    state["proxy_ready"]["duration_ms"],
                )
                < 3200,
                "readiness response exceeded the transport deadline",
            )
            return state

        state = wait_for(stage, read, 45)
        self.log(kind="http", stage=stage, **state)
        node = self.env.get("FLOWDESK_NODE", "node")
        browser = self.command(
            node,
            str(ROOT / "apps/web/scripts/browser-smoke.mjs"),
            self.base,
            database,
            redis,
            timeout=35,
        )
        self.log(kind="browser", stage=stage, **json.loads(browser))

    def enqueue(self, job, mode):
        result = self.probe("enqueue", job, mode)
        require(
            result.get("message_id") and result["job_id"] == job,
            "invalid broker acknowledgement",
        )
        return result["message_id"]

    def job(self, job_id):
        return self.probe("job", job_id)

    def await_job(self, job, condition, description, timeout=30):
        def read():
            state = self.job(job)
            return state if condition(state) else None

        return wait_for(description, read, timeout)

    def finish_job(self, mode, job, messages, state, expected_count, **extra):
        require(
            len(state["attempts"]) == expected_count,
            f"{mode}: unexpected attempt count",
        )
        if mode == "permanent":
            require(state["receipt"] is None, "permanent failure wrote a receipt")
        else:
            receipt = state["receipt"]
            require(
                receipt and receipt["job_id"] == job and receipt["status"] == "succeeded",
                f"{mode}: no matching worker receipt",
            )
        self.log(kind="job", mode=mode, **state, messages=messages, outcome="passed", **extra)

    def simple_success(self, outcome="success"):
        job = str(uuid4())
        message = self.enqueue(job, "success")
        state = self.await_job(job, lambda s: s["receipt"], outcome)
        self.finish_job(outcome, job, [message], state, 1)

    def retries(self):
        job = str(uuid4())
        message = self.enqueue(job, "transient")
        state = self.await_job(job, lambda s: s["receipt"], "transient retry")
        require(len(state["attempts"]) == 2, "expected exactly two transient attempts")
        interval = state["attempts"][1]["at_ms"] - state["failure"]["at_ms"]
        require(
            state["failure"]["kind"] == "transient" and interval >= 2000,
            "retry delay too short",
        )
        self.finish_job(
            "transient",
            job,
            [message],
            state,
            2,
            delay_ms=interval,
            configured_delay_ms=2500,
        )

        job = str(uuid4())
        message = self.enqueue(job, "permanent")
        self.await_job(job, lambda s: s["failure"], "permanent failure")
        time.sleep(5.5)
        state = self.job(job)
        require(state["failure"]["kind"] == "permanent", "permanent failure misclassified")
        self.finish_job("permanent", job, [message], state, 1, observation_ms=5500)

    def interrupt(self, phase):
        job = str(uuid4())
        message = self.enqueue(job, phase)
        blocked = self.await_job(
            job, lambda s: s["barrier"] == {"phase": phase, "attempt": 1}, phase
        )
        require(len(blocked["attempts"]) == 1, f"{phase}: actor was already redelivered")
        require(
            bool(blocked["receipt"]) == (phase == "after_receipt"),
            "receipt barrier mismatch",
        )
        worker = self.check_ownership("worker")
        broker = self.check_ownership("redis")["Id"]
        started = time.monotonic()
        self.compose("kill", "-s", "SIGKILL", "worker")
        require(
            self.check_ownership("worker")["State"]["ExitCode"] == 137,
            "worker not killed abruptly",
        )
        self.compose("start", "worker")
        state = self.await_job(
            job,
            lambda s: len(s["attempts"]) >= 2 and s["receipt"],
            f"{phase} redelivery without a new submission",
            RECOVERY_SECONDS,
        )
        require(
            self.check_ownership("redis")["Id"] == broker,
            "Redis was replaced during worker recovery",
        )
        require(
            self.check_ownership("worker")["State"]["StartedAt"] != worker["State"]["StartedAt"],
            "worker did not restart",
        )
        if phase == "after_receipt":
            require(
                state["receipt"] == blocked["receipt"],
                "redelivery changed the original receipt",
            )
        else:
            require(
                state["receipt"]["attempt"] == 2,
                "receipt was not written by the redelivery",
            )
        self.finish_job(
            phase,
            job,
            [message],
            state,
            2,
            recovery_ms=round((time.monotonic() - started) * 1000),
            barrier_before_kill=blocked["barrier"],
            receipt_before_kill=blocked["receipt"],
        )

    def duplicate_and_graceful(self):
        job = str(uuid4())
        first = self.enqueue(job, "success")
        original = self.await_job(job, lambda s: s["receipt"], "first receipt")["receipt"]
        second = self.enqueue(job, "success")
        state = self.await_job(job, lambda s: len(s["attempts"]) >= 2, "duplicate job delivery")
        require(
            first != second and state["receipt"] == original,
            "duplicate altered the logical receipt",
        )
        self.finish_job("duplicate", job, [first, second], state, 2)

        job = str(uuid4())
        message = self.enqueue(job, "graceful")
        blocked = self.await_job(job, lambda s: s["barrier"], "graceful actor barrier")
        require(
            blocked["receipt"] is None and blocked["barrier"]["phase"] == "graceful",
            "invalid graceful test barrier",
        )
        self.check_ownership("worker")
        started = time.monotonic()
        self.compose("stop", "--timeout", "32", "worker", timeout=45)
        elapsed = round((time.monotonic() - started) * 1000)
        stopped = self.check_ownership("worker")["State"]
        state = self.job(job)
        require(
            stopped["ExitCode"] == 0 and elapsed < 32_000,
            "worker did not stop gracefully",
        )
        self.finish_job(
            "graceful",
            job,
            [message],
            state,
            1,
            stop_ms=elapsed,
            exit_code=stopped["ExitCode"],
        )
        self.compose("start", "worker")

    def outage(self, service):
        intake = (
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "migrate",
            "python",
            "-m",
            "flowdesk.staff_operator",
            "intake",
            "shop-a",
        )
        if service == "redis":
            self.compose(*intake, "enable")
        before = self.check_ownership("api")["State"]["StartedAt"]
        worker_before = self.check_ownership("worker")["State"]["StartedAt"]
        self.observe(f"{service}_normal", ready=True)
        self.check_ownership(service)
        self.compose("stop", service)
        self.observe(
            f"{service}_outage",
            ready=False,
            database="unavailable" if service == "db" else "available",
            redis="unavailable" if service == "redis" else "available",
        )
        if service == "redis":
            with urlopen(self.base + "/api/v1/auth/csrf", timeout=5) as response:
                token = json.load(response)["csrf_token"]
                cookie = response.headers["Set-Cookie"].split(";", 1)[0]
            request = Request(
                self.base + "/api/v1/auth/login",
                data=b'{"email":"throttle@flowdesk.test","password":"synthetic"}',
                headers={
                    "Content-Type": "application/json",
                    "Origin": self.base,
                    "Cookie": cookie,
                    "X-CSRF-Token": token,
                },
            )
            try:
                with urlopen(request, timeout=7) as response:
                    status = response.status
            except HTTPError as exc:
                with exc:
                    status = exc.code
            require(status == 503, "login was not fail-closed during the Redis outage")
            self.log(kind="login_limiter_outage", status=status)
            request = Request(
                self.base + "/api/v1/intake/shop-a",
                data=b'{"email":"outage@flowdesk.test","subject":"Outage","message":"Probe"}',
                headers={"Content-Type": "application/json", "Idempotency-Key": str(uuid4())},
            )
            try:
                with urlopen(request, timeout=7) as response:
                    status = response.status
            except HTTPError as exc:
                with exc:
                    status = exc.code
            require(status == 503, "intake was not fail-closed during the Redis outage")
            self.log(kind="intake_limiter_outage", status=status)
        self.check_ownership(service)
        self.compose("start", service)
        self.observe(f"{service}_recovered", ready=True)
        require(
            self.check_ownership("api")["State"]["StartedAt"] == before,
            "API restarted during outage",
        )
        if service == "db":
            self.log(kind="database_recovered", **self.probe("database"))
        else:
            self.compose(*intake, "disable")
            require(
                self.check_ownership("worker")["State"]["StartedAt"] == worker_before,
                "worker restarted during Redis outage",
            )
            self.simple_success("redis_reconnect")

    def verify_migrations(self):
        run = ("run", "--rm", "--no-deps", "-T", "migrate")
        self.compose("up", "--no-build", "--wait", "--wait-timeout", "65", "db")
        original_db = self.check_ownership("db")["Id"]
        cp01_source = self.command(
            "git",
            "-C",
            str(ROOT),
            "show",
            f"{CP01_BASELINE}:apps/api/src/flowdesk/bootstrap.py",
        )
        self.compose(
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "bootstrap",
            "python",
            "-c",
            "__package__ = 'flowdesk'\n" + cp01_source,
        )
        self.compose(
            *run,
            "python",
            "-c",
            "import psycopg; from flowdesk.settings import Settings; "
            "conn = psycopg.connect(**Settings.from_env().db_options()); "
            "assert conn.execute(\"SELECT to_regnamespace('flowdesk_identity_data'), "
            "to_regrole('flowdesk_migrator')\").fetchone() == (None, None); conn.close()",
        )
        self.compose("up", "--no-build", "--wait", "--wait-timeout", "65", "bootstrap")
        self.compose(
            *run,
            "python",
            "-c",
            "import asyncio; from flowdesk.health import database_evidence; "
            "from flowdesk.settings import Settings; "
            "assert asyncio.run(database_evidence(Settings.from_env()))['distance'] == 4",
        )
        self.compose(*run, "python", "-m", "flowdesk.migrate", "upgrade")
        self.compose(*run, "python", "-m", "flowdesk.migrate", "upgrade")
        self.compose(*run, "python", "-m", "flowdesk.migrate", "downgrade-empty")
        self.compose(*run, "python", "-m", "flowdesk.migrate", "upgrade-identity-test")
        self.compose(
            *run,
            "python",
            "-m",
            "flowdesk.staff_operator",
            "seed",
            "--test-password-stdin",
            input_text=self.fixture_password + "\n",
        )
        snapshot_probe = (ROOT / "scripts/support_upgrade.py").read_text(encoding="utf-8")
        before = json.loads(
            self.compose(
                *run,
                "python",
                "-c",
                snapshot_probe,
                "create",
                input_text=self.fixture_password + "\n",
            )
        )
        self.compose(*run, "python", "-m", "flowdesk.migrate", "upgrade")
        self.compose(*run, "python", "-m", "flowdesk.migrate", "upgrade")
        self.compose(*run, "python", "-m", "flowdesk.migrate", "downgrade-to-identity-empty")
        self.compose(*run, "python", "-m", "flowdesk.migrate", "upgrade")
        after = json.loads(self.compose(*run, "python", "-c", snapshot_probe, "compare"))
        require(before == after, "CP02-A identity or session changed during migration")
        require(
            original_db == self.check_ownership("db")["Id"], "upgrade replaced the CP01 database"
        )
        self.log(
            kind="identity_migrations",
            cp01_vector_before=True,
            upgraded=True,
            repeated=True,
            empty_downgrade_and_restore=True,
            populated_cp02a_upgrade=True,
            preserved_identity_rows=before["counts"],
        )

    def identity(self):
        run = ("run", "--rm", "--no-deps", "-T", "migrate")
        self.compose(
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "-e",
            "FLOWDESK_AUTH_MODE=production",
            "migrate",
            "python",
            "-m",
            "flowdesk.staff_operator",
            "seed",
            allowed=(1,),
        )
        password = self.fixture_password
        for _ in range(2):
            self.compose(
                *run,
                "python",
                "-m",
                "flowdesk.staff_operator",
                "seed",
                "--test-password-stdin",
                input_text=password + "\n",
            )
        # A nonempty downgrade must refuse without modifying the schema.
        self.compose(*run, "python", "-m", "flowdesk.migrate", "downgrade-empty", allowed=(1,))
        self.log(kind="identity_migration_nonempty", rejected=True)

        node = self.env.get("FLOWDESK_NODE", "node")
        screenshot = self.evidence.with_name(f"{self.evidence.stem}-staff.png")
        browser = self.command(
            node,
            str(ROOT / "apps/web/scripts/identity-smoke.mjs"),
            self.base,
            str(screenshot),
            timeout=85,
            input_text=password + "\n",
        )
        self.log(kind="identity_browser", **json.loads(browser))
        source = (ROOT / "scripts/identity_integration.py").read_text(encoding="utf-8")
        result = self.compose(
            *run,
            "python",
            "-c",
            source,
            self.base,
            timeout=160,
            input_text=password + "\n",
        )
        self.log(kind="identity_tests", output=result)

    def support(self):
        run = ("run", "--rm", "--no-deps", "-T", "migrate")
        self.compose(
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "-e",
            "FLOWDESK_AUTH_MODE=production",
            "migrate",
            "python",
            "-m",
            "flowdesk.support_fixtures",
            "seed",
            allowed=(1,),
        )
        migration = (*run, "python", "-m", "flowdesk.migrate")
        snapshot = (
            *run,
            "python",
            "-c",
            (ROOT / "scripts/intake_upgrade.py").read_text(encoding="utf-8"),
        )
        self.compose(*migration, "downgrade-to-support-test")
        first = json.loads(self.compose(*run, "python", "-m", "flowdesk.support_fixtures", "seed"))
        before = json.loads(self.compose(*snapshot, "before"))
        self.compose(*migration, "upgrade")
        self.compose(*migration, "upgrade")
        require(
            before == json.loads(self.compose(*snapshot, "after")), "CP02-B data changed on upgrade"
        )
        self.compose(*migration, "downgrade-to-support-test")
        require(
            before == json.loads(self.compose(*snapshot, "before")),
            "CP02-B data changed on downgrade",
        )
        self.compose(*migration, "upgrade")
        require(
            before == json.loads(self.compose(*snapshot, "after")),
            "CP02-B data changed on re-upgrade",
        )
        self.log(
            kind="intake_migration",
            populated_upgrade=True,
            repeated=True,
            downgrade_restored=True,
            preserved_rows=before["counts"],
        )
        repeated = json.loads(
            self.compose(*run, "python", "-m", "flowdesk.support_fixtures", "seed")
        )
        require(first == repeated, "support fixture repeat inventory changed")
        self.compose(
            *run, "python", "-m", "flowdesk.migrate", "downgrade-to-identity-empty", allowed=(1,)
        )
        self.log(
            kind="support_fixtures",
            repeated=True,
            production_rejected=True,
            populated_downgrade_rejected=True,
            **first,
        )
        source = (ROOT / "scripts/support_integration.py").read_text(encoding="utf-8")
        # Feed test code through stdin to avoid platform-specific command-line length limits.
        result = self.compose(*run, "python", "-u", "-", timeout=160, input_text=source)
        self.log(kind="support_tests", output=result)

    def business(self):
        run = ("run", "--rm", "--no-deps", "-T", "migrate")
        for org in ("shop-a", "shop-b"):
            self.compose(*run, "python", "-m", "flowdesk.staff_operator", "intake", org, "enable")
        source = (ROOT / "scripts/support_api_integration.py").read_text(encoding="utf-8")
        result = self.compose(
            *run,
            "python",
            "-u",
            "-c",
            "import sys; password = sys.stdin.readline().rstrip(); "
            "exec(compile(sys.stdin.read(), 'support_api_integration.py', 'exec'), "
            "{'__name__': '__main__', 'SMOKE_PASSWORD': password})",
            self.base,
            timeout=190,
            input_text=self.fixture_password + "\n" + source,
        )
        self.log(kind="business_api_tests", output=result)
        for org in ("shop-a", "shop-b"):
            self.compose(*run, "python", "-m", "flowdesk.staff_operator", "intake", org, "disable")
        self.compose(
            *run, "python", "-m", "flowdesk.migrate", "downgrade-to-support-test", allowed=(1,)
        )
        self.log(kind="intake_populated_downgrade", rejected=True)

    def qualify_populated_upgrade(self):
        run = ("run", "--rm", "--no-deps", "-T", "migrate", "python")
        migration = (*run, "-m", "flowdesk.migrate")
        snapshot = (*run, "-c", (ROOT / "scripts/intake_upgrade.py").read_text(encoding="utf-8"))
        db = self.check_ownership("db")["Id"]
        before = json.loads(self.compose(*snapshot, "qualified"))
        self.compose(*migration, "downgrade-to-qualified-support-test")
        require(
            before == json.loads(self.compose(*snapshot, "cp02e")),
            "Knowledge rollback changed CP02 rows",
        )
        self.compose(*migration, "upgrade")
        require(
            before == json.loads(self.compose(*snapshot, "qualified")),
            "Knowledge upgrade changed CP02 rows",
        )
        self.log(
            kind="cp03a_populated_upgrade", preserved_rows=before["counts"], database_unchanged=True
        )
        self.compose(*migration, "downgrade-to-intake-test")
        require(
            before == json.loads(self.compose(*snapshot, "intake")), "CP02-C rollback changed rows"
        )
        for _ in range(2):
            self.compose(*migration, "upgrade")
            require(
                before == json.loads(self.compose(*snapshot, "qualified")),
                "CP02-E upgrade changed rows",
            )
        require(self.check_ownership("db")["Id"] == db, "CP02-E upgrade replaced the database")
        self.log(kind="cp02e_populated_upgrade", preserved_rows=before["counts"], repeated=True)

        probe = KnowledgeExperiments(self, wait_for, require)
        self.compose(*migration, "downgrade-to-knowledge-txt-test")
        previous = probe.simple_accept("shop-a", uuid4())
        probe.completed(previous["job_id"])
        snapshot_string = """SELECT concat_ws('|',
            (SELECT md5(string_agg(to_jsonb(d)::text,',' ORDER BY d.id))
              FROM (SELECT id,org_id,title,policy_scope,state,created_at,updated_at
                    FROM flowdesk_knowledge.knowledge_documents) AS d),
            (SELECT md5(string_agg(to_jsonb(v)::text,',' ORDER BY v.id))
              FROM (SELECT id,org_id,document_id,version_number,mime_type,source_checksum,blob_key,
                           source_bytes,locale,effective_from,effective_until,parser_revision,
                           processing_state,publication_state,embedding_profile,created_at,processed_at
                    FROM flowdesk_knowledge.knowledge_document_versions) AS v),
            (SELECT md5(string_agg(to_jsonb(c)::text,',' ORDER BY c.ordinal))
              FROM (SELECT id,org_id,version_id,ordinal,source_start,source_end,source_heading,
                           content,checksum,embedding,parser_revision,embedding_profile
                    FROM flowdesk_knowledge.knowledge_chunks) AS c),
            (SELECT md5(string_agg(to_jsonb(j)::text,',' ORDER BY j.id))
              FROM (SELECT id,org_id,version_id,kind,payload_version,operation_key,state,phase,
                           due_at,lease_until,terminal_receipt,generation,created_at,updated_at
                    FROM flowdesk_knowledge.durable_jobs) AS j));"""
        prior = probe.sql(snapshot_string)
        require(
            len(prior.split("|")) == 4, "Expected all four populated historical knowledge entities"
        )
        self.observe("cp03a_revision_incompatible", ready=False, database="unavailable")
        self.compose(*migration, "upgrade-knowledge-ingest-test")
        require(probe.sql(snapshot_string) == prior, "CP03-B migration changed CP03-A rows")
        modern = json.loads(self.compose(*run, "-c", probe.probe, "modern"))
        result = probe.reaches(
            modern["job_id"], lambda row: row["state"] == "complete", "CP03-B modern fixture"
        )
        modern_snapshot = """SELECT concat_ws('|',
          (SELECT md5(string_agg((to_jsonb(d)-'conflict_key')::text,',' ORDER BY d.id))
           FROM flowdesk_knowledge.knowledge_documents d),
          (SELECT md5(string_agg(to_jsonb(v)::text,',' ORDER BY v.id))
           FROM flowdesk_knowledge.knowledge_document_versions v),
          (SELECT md5(string_agg(to_jsonb(c)::text,',' ORDER BY c.id))
           FROM flowdesk_knowledge.knowledge_chunks c),
          (SELECT md5(string_agg((to_jsonb(j)-'target_profile')::text,',' ORDER BY j.id))
           FROM flowdesk_knowledge.durable_jobs j));"""
        captured = probe.sql(modern_snapshot)
        require(
            result["chunk_count"] > 0 and result["terminal_receipt"], "historical receipt missing"
        )
        self.observe("cp03b_revision_incompatible", ready=False, database="unavailable")
        for _ in range(2):
            self.compose(*migration, "upgrade")
            require(
                probe.sql(modern_snapshot) == captured, "CP03-C migration changed knowledge rows"
            )
        require(
            before == json.loads(self.compose(*snapshot, "qualified")), "CP03-C changed CP02 rows"
        )
        require(self.check_ownership("db")["Id"] == db, "CP03-C upgrade replaced PostgreSQL")
        self.observe("cp03d_revision_restored_from_cp03b", ready=True)
        self.log(
            kind="cp03c_populated_upgrade",
            knowledge_entities=4,
            cp02_entities=12,
            legacy_job=previous["job_id"],
            modern_job=modern["job_id"],
            repeated=True,
            unchanged=True,
        )
        candidate = probe.sql(modern_snapshot)
        self.compose(*migration, "downgrade-to-knowledge-retrieval-test")
        require(probe.sql(modern_snapshot) == candidate, "CP03-D projection rollback changed rows")
        self.observe("cp03c_revision_incompatible", ready=False, database="unavailable")
        self.compose(*migration, "upgrade")
        require(probe.sql(modern_snapshot) == candidate, "CP03-D projection upgrade changed rows")
        self.observe("cp03d_revision_restored", ready=True)
        self.log(kind="cp03d_populated_upgrade", document_rows_unchanged=True)

    def workspace(self):
        run = ("run", "--rm", "--no-deps", "-T", "migrate", "python")
        toggle = (*run, "-m", "flowdesk.staff_operator", "intake", "shop-a")
        self.compose(*toggle, "enable")
        node = self.env.get("FLOWDESK_NODE", "node")
        screenshot_dir = self.evidence.with_name(f"{self.evidence.stem}-workspace")
        try:
            browser = json.loads(
                self.command(
                    node,
                    str(ROOT / "apps/web/scripts/workspace-smoke.mjs"),
                    self.base,
                    str(screenshot_dir),
                    timeout=235,
                    input_text=self.fixture_password + "\n",
                )
            )
            sql = (ROOT / "scripts/workspace_verify.py").read_text(encoding="utf-8")
            verified = json.loads(
                self.compose(*run, "-c", sql, input_text=json.dumps(browser), timeout=30)
            )
            self.log(
                kind="workspace_browser",
                browser=browser["browser"],
                checks=browser["checks"],
                screenshots=browser["screenshots"],
                final_state=verified,
            )
            engines = self.env.get("FLOWDESK_QUALIFICATION_BROWSERS", "chromium")
            qualified = self.command(
                node,
                str(ROOT / "apps/web/scripts/qualification-browser.mjs"),
                self.base,
                engines,
                timeout=235,
                input_text=self.fixture_password + "\n",
            )
            self.log(kind="qualification_browsers", results=json.loads(qualified))
            samples = self.command(
                "docker",
                "stats",
                "--no-stream",
                "--format",
                "{{.CPUPerc}} {{.MemUsage}}",
                *(
                    self.check_ownership(service)["Id"]
                    for service in ("web", "api", "worker", "db", "redis")
                ),
            ).splitlines()
            self.log(
                kind="resource_sample",
                services=dict(zip(("web", "api", "worker", "db", "redis"), samples, strict=True)),
            )
        finally:
            self.compose(*toggle, "disable")

    def run(self, rebuild):
        self.verify_safe_project()
        self.started_cleanup_scope = True
        self.compose("config", "--quiet")
        build_started = time.monotonic()
        args = ["build", "--no-cache"] if rebuild else ["build"]
        self.compose(*args, timeout=1200)
        self.log(
            kind="build",
            no_cache=rebuild,
            duration_ms=round((time.monotonic() - build_started) * 1000),
        )
        self.verify_migrations()
        self.compose("up", "--no-build", "--wait", "--wait-timeout", "180", timeout=200)
        for service in sorted(SERVICES):
            info = self.check_ownership(service)
            state = info["State"]
            health = state.get("Health", {}).get("Status")
            if service in {"bootstrap", "migrate"}:
                require(
                    state["Status"] == "exited" and state["ExitCode"] == 0,
                    f"{service} failed",
                )
            else:
                require(state["Running"] and health == "healthy", f"{service} unhealthy")
            bindings = info["HostConfig"]["PortBindings"] or {}
            if service == "web":
                require(
                    set(bindings) == {"3000/tcp"}
                    and bindings["3000/tcp"]
                    == [{"HostIp": "127.0.0.1", "HostPort": str(self.port)}],
                    "unexpected web binding",
                )
            else:
                require(not bindings, f"{service} exposed a host port")
            if service in {"api", "worker", "web", "parser"}:
                require(
                    info["Config"]["User"] not in {"", "0", "root"},
                    "unexpected root runtime",
                )
            if service in {"api", "worker"}:
                names = {entry.partition("=")[0] for entry in info["Config"]["Env"]}
                require(
                    not names
                    & {
                        "FLOWDESK_MIGRATION_PASSWORD",
                        "FLOWDESK_BOOTSTRAP_PASSWORD",
                        "POSTGRES_PASSWORD",
                    },
                    "privileged credential reached runtime",
                )
            self.log(
                kind="service",
                service=service,
                state=state["Status"],
                health=health,
                exit_code=state["ExitCode"],
                image=info["Image"],
                user=info["Config"]["User"],
            )
        self.log(
            kind="bootstrap_repeat",
            result=self.compose("run", "--rm", "--no-deps", "bootstrap"),
        )
        self.log(
            kind="runtime_versions",
            python=self.compose("exec", "-T", "api", "python", "--version"),
            node=self.compose("exec", "-T", "web", "node", "--version"),
            redis=self.compose("exec", "-T", "redis", "redis-server", "--version"),
        )
        self.log(kind="database", **self.probe("database"))
        self.log(kind="redis", **self.probe("redis"))
        self.observe("startup", ready=True)
        self.simple_success()
        self.retries()
        self.interrupt("before_receipt")
        self.interrupt("after_receipt")
        self.duplicate_and_graceful()
        self.outage("db")
        self.outage("redis")
        self.identity()
        self.support()
        self.business()
        self.qualify_populated_upgrade()
        self.workspace()
        KnowledgeExperiments(self, wait_for, require).run()
        KnowledgeB(self, wait_for, require).run()
        RetrievalSmoke(self, wait_for, require).run()
        KnowledgeBrowser(self, wait_for, require).offline()
        self.compose(
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "migrate",
            "python",
            "-m",
            "flowdesk.migrate",
            "downgrade-to-knowledge-ingest-test",
            allowed=(1,),
        )
        self.log(kind="retrieval_populated_downgrade", rejected=True)
        self.compose(
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "migrate",
            "python",
            "-m",
            "flowdesk.migrate",
            "downgrade-to-qualified-support-test",
            allowed=(1,),
        )
        self.log(kind="knowledge_populated_downgrade", rejected=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--cached-build", action="store_true", help="reuse build cache for iteration"
    )
    args = parser.parse_args()
    evidence_dir = ROOT / ".artifacts"
    evidence_dir.mkdir(exist_ok=True)
    evidence = evidence_dir / f"smoke-{uuid4().hex[:12]}.jsonl"
    project = Project(evidence)
    failed = False
    try:
        project.run(rebuild=not args.cached_build)
    except (SmokeError, OSError, subprocess.SubprocessError, ValueError, AssertionError) as exc:
        failed = True
        project.log(kind="error", error=str(exc))
        if project.started_cleanup_scope:
            try:
                project.log(kind="diagnostic", state=project.services())
            except (SmokeError, OSError, subprocess.SubprocessError):
                print("service status unavailable", file=sys.stderr)
    finally:
        try:
            project.cleanup()
        except (SmokeError, OSError, subprocess.SubprocessError, ValueError) as exc:
            failed = True
            project.log(kind="cleanup", outcome="failed", error=str(exc))
    print(f"Evidence: {evidence}")
    raise SystemExit(1 if failed else 0)


if __name__ == "__main__":
    main()
