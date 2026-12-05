"""Verify CP03-B over the real same-origin application, database, storage and worker."""

import base64
import hashlib
import json
import re
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from http.cookies import SimpleCookie
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

from knowledge_fixture_pdf import pdf_fixture
from knowledge_integration import ROOT, SCHEMA, KnowledgeExperiments

CORPUS = ROOT / "scripts/fixtures/knowledge"
TXT = (CORPUS / "shop-a-shipping.txt").read_bytes()
OTHER = (CORPUS / "shop-b-shipping.txt").read_bytes()
REPLACEMENT = (CORPUS / "shop-a-shipping-replacement.txt").read_bytes()
MD = (CORPUS / "shop-a-returns.md").read_bytes()
PDF = pdf_fixture(json.loads((CORPUS / "refund-and-cancellation-pages.json").read_text()))
DOCS = "/knowledge/documents"
MEDIA = {"txt": "text/plain", "md": "text/markdown", "pdf": "application/pdf"}
MAX_UPLOAD = 10 * 1024 * 1024


class StaffClient:
    def __init__(self, base, password, actor):
        self.base = base
        self.cookies = {}
        self.csrf = None
        self.csrf = self.call("GET", "/auth/csrf", expected=200)[0]["csrf_token"]
        login = {"email": f"{actor}@flowdesk.test", "password": password}
        self.csrf = self.call(
            "POST",
            "/auth/login",
            json.dumps(login).encode(),
            {"Content-Type": "application/json"},
            expected=200,
        )[0]["csrf_token"]

    def call(self, method, path, body=None, headers=None, *, expected=None, discard=False):
        proof = {"X-CSRF-Token": self.csrf} if self.csrf else {}
        forwarded = {"Origin": self.base, **proof, **(headers or {})}
        if self.cookies:
            forwarded["Cookie"] = "; ".join(f"{key}={value}" for key, value in self.cookies.items())
        request = Request(self.base + "/api/v1" + path, data=body, headers=forwarded, method=method)
        try:
            response = urlopen(request, timeout=20)
        except HTTPError as error:
            response = error
        with response:
            for item in response.headers.get_all("Set-Cookie", []):
                for name, value in SimpleCookie(item).items():
                    self.cookies[name] = value.value
            data = response.read() if not discard else b""
            payload = json.loads(data) if data else None
            if expected is not None:
                options = (expected,) if isinstance(expected, int) else expected
                assert response.status in options, (
                    method,
                    path.split("?")[0],
                    options,
                    response.status,
                    (payload or {}).get("error", {}).get("code"),
                )
            assert response.headers["Cache-Control"] == "no-store"
            assert response.headers["X-Request-ID"]
            return payload, response.headers, response.status

    def upload(
        self,
        key,
        content,
        extension="txt",
        *,
        org="shop-a",
        document=None,
        meta=None,
        headers=None,
        expected=202,
        discard=False,
    ):
        address = f"/orgs/{org}" + DOCS
        if document:
            address += f"/{UUID(document)}/versions"
        data = {
            "title": "Synthetic policy",
            "scope": "shipping",
            "locale": "en",
            "effective_from": "2026-01-01T00:00:00Z",
            "filename": f"policy.{extension}",
        }
        data.update(meta or {})
        encoded = base64.urlsafe_b64encode(json.dumps(data).encode()).decode().rstrip("=")
        return self.call(
            "POST",
            address,
            content,
            {
                "X-Knowledge-Metadata": encoded,
                "Content-Type": MEDIA.get(extension, "text/plain"),
                "Idempotency-Key": str(key),
                **(headers or {}),
            },
            expected=expected,
            discard=discard,
        )


class KnowledgeB(KnowledgeExperiments):
    def report(self, case, started, **observed):
        self.p.log(
            kind="knowledge_b",
            experiment=case,
            outcome="passed",
            exit_code=0,
            elapsed_ms=round((time.monotonic() - started) * 1000),
            **observed,
        )

    def inspect_output(
        self, accepted, org="shop-a", *, client=None, attempts=1, publication="unpublished"
    ):
        client = client or self.admin
        state = self.reaches(
            accepted["job_id"], lambda row: row["state"] == "complete", "CP03-B staged"
        )
        observed = client.call("GET", f"/orgs/{org}/jobs/{accepted['job_id']}", expected=200)[0]
        version = UUID(accepted["version_id"])
        persisted = json.loads(
            self.sql(f"""SELECT jsonb_build_object(
            'version',jsonb_build_object('document',v.document_id,'source_checksum',v.source_checksum,
                'source_bytes',v.source_bytes,'version_number',v.version_number,'parser',v.parser_revision),
            'manifest',encode(sha256(convert_to(string_agg(
                concat_ws(':',c.ordinal,c.source_start,c.source_end,c.checksum,c.embedding::text) ||
                ':' || jsonb_build_array(c.source_page,c.source_heading,c.chunk_revision)::text,
                ',' ORDER BY c.ordinal),'UTF8')),'hex'),
            'chunks',jsonb_agg(jsonb_build_object(
                'page',c.source_page,'heading',c.source_heading,'text',c.content,'sha',c.checksum,
                'start',c.source_start,'end',c.source_end,'dimension',extensions.vector_dims(c.embedding),
                'norm',extensions.vector_norm(c.embedding)) ORDER BY c.ordinal))
            FROM {SCHEMA}.knowledge_document_versions v JOIN {SCHEMA}.knowledge_chunks c
            ON (c.org_id,c.version_id)=(v.org_id,v.id) WHERE v.id='{version}'
            GROUP BY v.org_id,v.id""")
        )
        assert observed["state"] == "complete" and observed["attempts"] == attempts
        assert state["processing_state"] == "staged" and state["publication_state"] == publication
        assert persisted["manifest"] == observed["completion"]["output_digest"]
        assert persisted["manifest"] == state["terminal_receipt"]["output_digest"]
        for chunk in persisted["chunks"]:
            assert chunk["sha"] == hashlib.sha256(chunk["text"].encode()).hexdigest()
            assert chunk["dimension"] == 16 and abs(chunk["norm"] - 1) < 0.0001
        return persisted, observed

    def await_failure(self, accepted, code, withdrawn=False):
        state = self.reaches(
            accepted["job_id"], lambda row: row["state"] == "dead", code, timeout=45
        )
        assert state["failure_code"] == code and state["chunk_count"] == 0, state["failure_code"]
        assert state["processing_state"] == "failed"
        assert state["terminal_receipt"]["reason"] == code
        assert state["publication_state"] == ("withdrawn" if withdrawn else "unpublished")
        return state

    def publication(self, accepted, expected=204):
        self.admin.call("POST", self.path(accepted) + "/publish", expected=expected)

    @staticmethod
    def path(accepted, version=True):
        path = "/orgs/shop-a" + DOCS + "/" + str(UUID(accepted["document_id"]))
        return path + "/versions/" + str(UUID(accepted["version_id"])) if version else path

    def formats(self):
        results = []
        for case, source, extension in (
            ("B01", TXT, "txt"),
            ("B02", PDF, "pdf"),
            ("B03", MD, "md"),
        ):
            started = time.monotonic()
            accepted, headers, _ = self.admin.upload(uuid4(), source, extension)
            accepted_ms = round((time.monotonic() - started) * 1000)
            assert headers["Location"] == f"/api/v1/orgs/shop-a/jobs/{accepted['job_id']}"
            persisted, job = self.inspect_output(accepted)
            assert persisted["version"]["source_checksum"] == hashlib.sha256(source).hexdigest()
            assert persisted["version"]["source_bytes"] == len(source)
            by_ordinal = persisted["chunks"]
            if extension == "pdf":
                assert [chunk["page"] for chunk in by_ordinal] == [1, 2]
                assert "Refunds at Lantern Finch" in by_ordinal[0]["text"]
                assert "Cancellation restrictions" in by_ordinal[1]["text"]
                assert by_ordinal[1]["start"] >= by_ordinal[0]["end"] + 2
                assert by_ordinal[0]["start"] == 0
                assert by_ordinal[1]["end"] <= job["completion"]["normalized_chars"]
            else:
                normalized = source.decode("utf-8-sig").replace("\r\n", "\n")
                assert (
                    job["completion"]["normalized_checksum"]
                    == hashlib.sha256(normalized.encode()).hexdigest()
                )
                assert all(normalized[c["start"] : c["end"]] == c["text"] for c in by_ordinal)
                if extension == "md":
                    assert [chunk["heading"] for chunk in by_ordinal] == [
                        "Returns at Paper Comet",
                        "Returns at Paper Comet / Damaged parcel",
                    ]
                    assert "1. Keep the packaging." in by_ordinal[1]["text"]
                    assert "# This is literal sample text" in by_ordinal[1]["text"]
            state = self.state(accepted["job_id"])
            created = datetime.fromisoformat(state["created_at"])
            queue_ms = round(
                1000 * (datetime.fromisoformat(state["last_claimed_at"]) - created).total_seconds()
            )
            commit_after_accept_ms = round(
                1000 * (datetime.fromisoformat(state["updated_at"]) - created).total_seconds()
            )
            timings = self.p.compose("logs", "--no-log-prefix", "worker")
            phase = re.search(
                rf"knowledge_parse job={accepted['job_id']} .*parse_ms=(\d+) chunk_embed_ms=(\d+)",
                timings,
            )
            assert phase, "missing structured parser timing"
            self.report(
                case,
                started,
                accepted=accepted,
                upload_ms=accepted_ms,
                source_bytes=len(source),
                completion=job["completion"],
                parser=persisted["version"]["parser"],
                queue_ms=queue_ms,
                commit_after_accept_ms=commit_after_accept_ms,
                parse_ms=int(phase[1]),
                chunk_embed_ms=int(phase[2]),
            )
            results.append((accepted, persisted))
        return results

    def validation(self):
        started = time.monotonic()
        key = uuid4()
        self.admin.upload(key, TXT, "csv", expected=415)
        self.admin.upload(key, TXT, "md", headers={"Content-Type": "text/plain"}, expected=415)
        self.admin.upload(key, TXT, "pdf", expected=415)
        self.admin.upload(key, TXT, meta={"filename": "../policy.txt"}, expected=422)
        self.admin.upload(key, TXT, headers={"Origin": "http://127.0.0.1:1"}, expected=403)
        self.admin.upload(key, TXT, headers={"X-CSRF-Token": "invalid"}, expected=403)
        self.admin.upload(key, b"t" * (MAX_UPLOAD + 1), expected=413)

        def chunked():
            for _ in range(10):
                yield b"t" * (1024 * 1024)
            yield b"t"

        self.admin.upload(key, chunked(), expected=413)
        assert (
            self.sql(f"SELECT count(*) FROM {SCHEMA}.durable_jobs WHERE operation_key='{key}'")
            == "0"
        )
        maximum = self.admin.upload(uuid4(), b"x" + b" " * (MAX_UPLOAD - 1))[0]
        self.await_failure(maximum, "parser_output_limit")
        self.report(
            "B04",
            started,
            maximum_accepted=maximum,
            maximum_bytes=MAX_UPLOAD,
            actual_oversize_denied=True,
            chunked_oversize_denied=True,
            invalid_rows=0,
        )

    def pdf_denials(self):
        started = time.monotonic()
        encrypted = self.p.compose(
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "migrate",
            "python",
            "-c",
            "import base64,io,sys; from pypdf import PdfReader,PdfWriter; "
            "fixture=io.BytesIO(base64.b64decode(sys.stdin.read())); "
            "writer=PdfWriter(clone_from=PdfReader(fixture)); "
            "writer.encrypt('synthetic-fixture',algorithm='RC4-128'); output=io.BytesIO(); "
            "writer.write(output); print(base64.b64encode(output.getvalue()).decode())",
            input_text=base64.b64encode(PDF).decode(),
        )
        cases = {}
        examples = (
            (base64.b64decode(encrypted), "pdf_encrypted"),
            (b"%PDF-1.4\n", "pdf_malformed"),
            (pdf_fixture([""]), "empty_source"),
            (pdf_fixture(["Policy"], open_destination=True), "pdf_active_content"),
            (pdf_fixture(["Policy"] * 101), "pdf_page_limit"),
        )
        for source, code in examples:
            accepted = self.admin.upload(uuid4(), source, "pdf")[0]
            row = self.await_failure(accepted, code)
            cases[code] = {"job_id": accepted["job_id"], "attempts": row["attempts"]}
        image_only = self.admin.upload(uuid4(), pdf_fixture([""], image_only=True), "pdf")[0]
        self.await_failure(image_only, "empty_source")
        cases["image_only"] = {"job_id": image_only["job_id"], "attempts": 1}
        self.report("B05", started, cases=cases)

    def isolation(self):
        started = time.monotonic()
        info = self.p.check_ownership("parser")
        host = info["HostConfig"]
        assert host["NetworkMode"] == "none" and host["ReadonlyRootfs"]
        assert host["Memory"] == 256 * 1024**2 and host["NanoCpus"] == 10**9
        assert host["CapDrop"] == ["ALL"] and host["PidsLimit"] == 16
        assert {item["Destination"] for item in info["Mounts"] if item["Type"] == "volume"} == {
            "/var/lib/flowdesk/parser",
        }
        source = (ROOT / "scripts/knowledge_isolation_probe.py").read_text(encoding="utf-8")
        result = json.loads(
            self.p.compose("exec", "-T", "parser", "python", "-", input_text=source)
        )
        self.report("B06", started, **result)

    def stopped(self, source, scenario, extension="txt"):
        self.p.check_ownership("worker")
        self.p.compose("stop", "worker")
        try:
            accepted = self.admin.upload(uuid4(), source, extension)[0]
            job = accepted["job_id"]
            assert self.state(job)["publication_attempts"] == 0
            self.scenario(job, scenario)
        finally:
            self.p.compose("start", "worker")
        return accepted

    def renewal(self):
        started = time.monotonic()
        accepted = self.stopped(PDF, "long", "pdf")
        job = accepted["job_id"]
        self.marker(job, 1, "renewing")
        claim = self.state(job)
        began = datetime.fromisoformat(claim["last_claimed_at"])
        self.reaches(
            job,
            lambda row: (datetime.fromisoformat(row["updated_at"]) - began).total_seconds() >= 12,
            "renewal past original lease",
            timeout=22,
        )
        self.release(job, 1, "renewing")
        persisted, _ = self.inspect_output(accepted)
        self.report(
            "B07",
            started,
            accepted=accepted,
            original_lease_s=12,
            renewed=True,
            persisted_pages=len(persisted["chunks"]),
            first_attempt=True,
        )

        started = time.monotonic()
        accepted = self.stopped(PDF, "long", "pdf")
        job = accepted["job_id"]
        self.marker(job, 1, "renewing")
        self.reaches(job, lambda row: row["updated_at"] > row["last_claimed_at"], "first renewal")
        self.scenario(job, "fence")
        observed = self.interrupt()
        self.marker(job, 2, "claimed")
        self.require(
            self.sql(
                f"SELECT {SCHEMA}.renew_job('{UUID(job)}',1),"
                f"{SCHEMA}.finish_job('{UUID(job)}',1,'[]')"
            )
            == "f|f",
            "old generation could alter the recovered live attempt",
        )
        self.release(job, 2, "claimed")
        recovered, _ = self.inspect_output(accepted, attempts=2)
        self.report(
            "B08",
            started,
            accepted=accepted,
            worker_exit=observed,
            generation=2,
            manifest=recovered["manifest"],
            stale_renew_and_finish_denied=True,
        )

        started = time.monotonic()
        rolled_back = self.stopped(PDF, "rollback", "pdf")
        job = rolled_back["job_id"]
        self.marker(job, 1, "precommit")
        before = self.state(job)
        assert before["chunk_count"] == 0 and before["terminal_receipt"] is None
        self.release(job, 1, "precommit")
        self.marker(job, 1, "rolled_back")
        self.inspect_output(rolled_back, attempts=2)
        self.report("B08-ROLLBACK", started, accepted=rolled_back, first_generation_effects=0)

        started = time.monotonic()
        held = self.stopped(PDF, "kill_claim", "pdf")
        self.marker(held["job_id"], 1, "claimed")
        expired = self.lock_probe("renew", held["job_id"])
        self.release(held["job_id"], 1, "claimed")
        self.inspect_output(held, attempts=2)
        self.p.compose("stop", "worker")
        try:
            exhausted = self.admin.upload(uuid4(), TXT)[0]
            self.sql(f"""UPDATE {SCHEMA}.durable_jobs
                      SET deadline_at=created_at+interval '1 millisecond'
                      WHERE id='{UUID(exhausted["job_id"])}'""")
        finally:
            self.p.compose("start", "worker")
        row = self.await_failure(exhausted, "deadline")
        assert row["attempts"] == 0
        self.report(
            "B08-EXPIRY",
            started,
            recovered_job=held["job_id"],
            deadline_job=exhausted["job_id"],
            **expired,
        )

        started = time.monotonic()
        accepted = self.stopped(MD, "ack", "md")
        job = accepted["job_id"]
        self.marker(job, 1, "committed")
        original = self.state(job)["terminal_receipt"]
        messages = self.deliveries(job)
        exit_code = self.interrupt()
        self.wait_for(
            "real Redis redelivery after receipt", lambda: len(self.deliveries(job)) >= 2, 45
        )
        assert self.deliveries(job)[-1]["message_id"] == messages[0]["message_id"]
        assert self.state(job)["terminal_receipt"] == original
        self.report(
            "B08-ACK",
            started,
            job_id=job,
            message_id=messages[0]["message_id"],
            receipt_preserved=True,
            worker_exit=exit_code,
        )

    def replay(self):
        started = time.monotonic()
        key = uuid4()
        _, lost, _ = self.admin.upload(key, TXT, discard=True)
        accepted, retry, _ = self.admin.upload(key, TXT)
        assert lost["Location"] == retry["Location"]
        self.inspect_output(accepted)
        self.report("B09", started, accepted=accepted, response_body_discarded=True)

        started = time.monotonic()
        key = uuid4()
        with ThreadPoolExecutor(max_workers=2) as threads:
            a, b = [
                work.result()[0]
                for work in [
                    threads.submit(self.admin.upload, key, TXT),
                    threads.submit(self.admin.upload, key, TXT),
                ]
            ]
        assert a == b
        self.admin.upload(key, REPLACEMENT, expected=409)
        self.admin.upload(key, TXT, meta={"locale": "fr"}, expected=409)
        assert (
            self.sql(f"SELECT count(*) FROM {SCHEMA}.durable_jobs WHERE operation_key='{key}'")
            == "1"
        )
        self.inspect_output(a)
        self.report(
            "B10", started, accepted=a, concurrent_submissions=2, changed_payload_status=409
        )
        return key, a

    def lock_probe(self, action, *arguments, data=None):
        source = (ROOT / "scripts/knowledge_lock_probe.py").read_text(encoding="utf-8")
        return json.loads(
            self.p.compose(
                "run",
                "--rm",
                "--no-deps",
                "-T",
                "migrate",
                "python",
                "-c",
                source,
                action,
                *arguments,
                input_text=json.dumps(data),
            )
        )

    def authority(self, version):
        started = time.monotonic()
        headers = {
            "Origin": self.p.base,
            "X-CSRF-Token": self.admin.csrf,
            "Cookie": "; ".join(f"{key}={value}" for key, value in self.admin.cookies.items()),
        }
        result = self.lock_probe(
            "authority", version["document_id"], version["version_id"], data=headers
        )
        self.report("B11", started, **result)

    def scoped_limits(self, key, a):
        started = time.monotonic()
        agent = StaffClient(self.p.base, self.p.fixture_password, "agent-a")
        agent.upload(uuid4(), TXT, expected=403)
        self.admin.upload(uuid4(), TXT, org="shop-b", expected=404)
        b = self.other.upload(key, OTHER, org="shop-b")[0]
        assert b != a
        self.inspect_output(b, "shop-b", client=self.other)
        self.other.call("GET", "/orgs/shop-b" + DOCS + "/" + a["document_id"], expected=404)
        self.other.upload(uuid4(), OTHER, org="shop-b", document=a["document_id"], expected=404)
        self.p.check_ownership("worker")
        self.p.compose("stop", "worker")
        try:
            pending = [self.admin.upload(uuid4(), TXT)[0] for _ in range(3)]
            with ThreadPoolExecutor(max_workers=2) as threads:
                replies = [
                    future.result()
                    for future in [
                        threads.submit(self.admin.upload, uuid4(), TXT, expected=(202, 429)),
                        threads.submit(self.admin.upload, uuid4(), TXT, expected=(202, 429)),
                    ]
                ]
            assert sorted(reply[2] for reply in replies) == [202, 429]
            pending.extend(reply[0] for reply in replies if reply[2] == 202)
            quota = next(reply for reply in replies if reply[2] == 429)
            assert quota[1]["Retry-After"] == "5"
            independent = self.other.upload(uuid4(), OTHER, org="shop-b")[0]
            assert all(self.state(item["job_id"])["state"] == "pending" for item in pending)
        finally:
            self.p.compose("start", "worker")
        cross = self.inspect_output(independent, "shop-b", client=self.other)[1]
        a_finishes = []
        for item in pending:
            a_finishes.append(self.inspect_output(item)[1]["updated_at"])
        later = sum(
            datetime.fromisoformat(stamp) > datetime.fromisoformat(cross["updated_at"])
            for stamp in a_finishes
        )
        self.report(
            "B12",
            started,
            same_key_independent=b["job_id"],
            quota_status=429,
            shop_a_accepted=4,
            shop_b_accepted=independent["job_id"],
            shop_b_attempts=cross["attempts"],
            shop_a_jobs_finishing_after_shop_b=later,
            foreign_denied=True,
        )

        started = time.monotonic()
        agent.call("GET", f"/orgs/shop-a/jobs/{a['job_id']}", expected=403)
        self.other.call("GET", f"/orgs/shop-b/jobs/{a['job_id']}", expected=404)
        visible = self.admin.call("GET", f"/orgs/shop-a/jobs/{a['job_id']}", expected=200)[0]
        assert not {"source", "blob_key", "terminal_receipt", "lease_until"} & visible.keys()
        assert visible["document_id"] == a["document_id"]
        self.report("B17", started, job_id=a["job_id"], unauthorized_status=403, foreign_status=404)

    def lifecycle(self, original, snapshot):
        started = time.monotonic()
        self.publication(original)
        previous = self.admin.call("GET", self.path(original), expected=200)[0]
        assert previous["publication_state"] == "current" and previous["published_by"]
        replacement = self.admin.upload(uuid4(), REPLACEMENT, document=original["document_id"])[0]
        replacement_data, _ = self.inspect_output(replacement)
        assert replacement_data["version"]["version_number"] == 2
        assert (
            replacement_data["version"]["source_checksum"] != snapshot["version"]["source_checksum"]
        )
        digest = self.sql(
            f"SELECT source_checksum FROM {SCHEMA}.knowledge_document_versions "
            f"WHERE id='{UUID(original['version_id'])}'"
        )
        assert digest == snapshot["version"]["source_checksum"]
        assert self.inspect_output(original, publication="current")[0] == snapshot
        assert self.admin.call("GET", self.path(original), expected=200)[0] == previous
        self.report(
            "B13",
            started,
            original=original,
            replacement=replacement,
            original_checksum=digest,
            previous_publication_preserved=True,
        )

        started = time.monotonic()
        for effective in (
            {"effective_from": "2099-01-01T00:00:00Z"},
            {"effective_until": "2026-01-02T00:00:00Z"},
        ):
            held = self.admin.upload(
                uuid4(), TXT, document=original["document_id"], meta=effective
            )[0]
            self.inspect_output(held)
            self.publication(held, 409)
        failed = self.admin.upload(uuid4(), b" \n")[0]
        self.await_failure(failed, "empty_source")
        self.publication(failed, 409)
        self.publication(replacement)
        assert (
            self.admin.call("GET", self.path(original), expected=200)[0]["publication_state"]
            == "superseded"
        )
        current = self.admin.call("GET", self.path(replacement), expected=200)[0]
        assert current["publication_state"] == "current" and current["published_at"]
        self.report(
            "B14",
            started,
            replacement=replacement,
            failed=failed["job_id"],
            future_and_expired_denied=True,
        )

        started = time.monotonic()
        draft = self.admin.upload(uuid4(), REPLACEMENT, document=original["document_id"])[0]
        self.inspect_output(draft)
        with ThreadPoolExecutor(max_workers=2) as threads:
            publish = threads.submit(self.publication, draft, (204, 409))
            withdraw = threads.submit(
                self.admin.call, "DELETE", self.path(draft, False), expected=204
            )
            publish.result()
            withdraw.result()
        assert (
            self.sql(f"""SELECT count(*) FROM {SCHEMA}.knowledge_document_versions
            WHERE document_id='{UUID(draft["document_id"])}' AND publication_state<>'withdrawn'""")
            == "0"
        )
        self.admin.upload(uuid4(), TXT, document=draft["document_id"], expected=409)
        self.publication(draft, 409)
        self.report("B15", started, document_id=draft["document_id"], final_current_versions=0)

        started = time.monotonic()
        pending = self.stopped(PDF, "withdraw_during_parse", "pdf")
        self.marker(pending["job_id"], 1, "before_finish")
        self.publication(pending, 409)
        self.admin.call("DELETE", self.path(pending, False), expected=204)
        self.release(pending["job_id"], 1, "before_finish")
        final = self.await_failure(pending, "document_withdrawn", withdrawn=True)
        assert final["generation"] == 1
        self.notify(pending["job_id"], 2)
        self.report(
            "B16",
            started,
            accepted=pending,
            receipt=final["terminal_receipt"],
            chunk_count=0,
            duplicate_notifications=2,
        )
        started = time.monotonic()
        suspended = self.stopped(PDF, "withdraw_during_parse", "pdf")
        self.marker(suspended["job_id"], 1, "before_finish")
        self.sql(
            "UPDATE flowdesk_identity_data.organizations SET status='suspended' WHERE slug='shop-a'"
        )
        try:
            self.release(suspended["job_id"], 1, "before_finish")
            row = self.await_failure(suspended, "tenant_ineligible")
            assert row["generation"] == 1
            self.publication(suspended, 404)
        finally:
            self.sql(
                "UPDATE flowdesk_identity_data.organizations "
                "SET status='active' WHERE slug='shop-a'"
            )
        self.report("B16-SUSPENDED", started, accepted=suspended, receipt=row["terminal_receipt"])

    def storage(self):
        started = time.monotonic()
        key = uuid4()
        self.p.check_ownership("api")
        try:
            self.p.compose("exec", "-T", "api", "chmod", "0500", "/var/lib/flowdesk/source")
            failure = self.admin.upload(key, TXT, expected=503)[0]
            assert failure["error"]["code"] == "knowledge_storage_unavailable"
        finally:
            self.p.compose("exec", "-T", "api", "chmod", "0700", "/var/lib/flowdesk/source")
        assert (
            self.sql(f"SELECT count(*) FROM {SCHEMA}.durable_jobs WHERE operation_key='{key}'")
            == "0"
        )
        pending = uuid4()
        metadata = (
            base64.urlsafe_b64encode(
                json.dumps(
                    {
                        "title": "Synthetic interruption",
                        "filename": "policy.txt",
                        "locale": "en",
                        "scope": "general",
                        "effective_from": "2026-01-01T00:00:00Z",
                    }
                ).encode()
            )
            .decode()
            .rstrip("=")
        )
        cookie = "; ".join(f"{key}={value}" for key, value in self.admin.cookies.items())
        with socket.create_connection(("127.0.0.1", self.p.port), timeout=3) as connection:
            lines = [
                f"POST /api/v1/orgs/shop-a{DOCS} HTTP/1.1",
                f"Host: 127.0.0.1:{self.p.port}",
                f"Origin: {self.p.base}",
                f"Cookie: {cookie}",
                f"X-CSRF-Token: {self.admin.csrf}",
                f"Idempotency-Key: {pending}",
                f"X-Knowledge-Metadata: {metadata}",
                "Content-Type: text/plain",
                "Content-Length: 500",
            ]
            connection.sendall(("\r\n".join(lines) + "\r\n\r\nPartial fixture").encode())
            connection.shutdown(socket.SHUT_WR)
        assert (
            self.sql(f"SELECT count(*) FROM {SCHEMA}.durable_jobs WHERE operation_key='{pending}'")
            == "0"
        )
        retry = self.admin.upload(key, TXT)[0]
        self.inspect_output(retry)
        probe = (ROOT / "scripts/knowledge_storage_probe.py").read_text(encoding="utf-8")
        observed = json.loads(
            self.p.compose(
                "run",
                "--rm",
                "--no-deps",
                "-T",
                "migrate",
                "python",
                "-c",
                probe,
                retry["version_id"],
            )
        )
        self.report(
            "B18",
            started,
            storage_failure=503,
            incomplete_upload_commits=0,
            recovered=retry,
            **observed,
        )
        started = time.monotonic()
        self.p.compose("stop", "worker")
        try:
            missing = self.admin.upload(uuid4(), TXT)[0]
            command = (
                "run",
                "--rm",
                "--no-deps",
                "-T",
                "migrate",
                "python",
                "-c",
                probe,
                missing["version_id"],
            )
            self.p.compose(*command, "hide")
        finally:
            self.p.compose("start", "worker")
        try:
            absent = self.await_failure(missing, "source_missing")
            assert absent["attempts"] == 1
        finally:
            self.p.compose(*command, "restore")
        self.report(
            "B18-MISSING",
            started,
            accepted=missing,
            receipt=absent["terminal_receipt"],
            source_restored=True,
        )

    def run(self):
        self.admin = StaffClient(self.p.base, self.p.fixture_password, "admin-a")
        self.other = StaffClient(self.p.base, self.p.fixture_password, "admin-b")
        original, snapshot = self.formats()[0]
        services = ("api", "worker", "parser")
        container_ids = [self.p.check_ownership(service)["Id"] for service in services]
        usage = self.p.command(
            "docker", "stats", "--no-stream", "--format", "{{.ID}}|{{.MemUsage}}", *container_ids
        )
        self.p.log(
            kind="knowledge_b_resource",
            parser_concurrency=1,
            worker_threads=2,
            memory={
                service: next(
                    item.partition("|")[2]
                    for item in usage.splitlines()
                    if container_id.startswith(item.partition("|")[0])
                )
                for service, container_id in zip(services, container_ids, strict=True)
            },
        )
        self.validation()
        self.pdf_denials()
        self.isolation()
        self.renewal()
        key, a = self.replay()
        self.authority(original)
        self.scoped_limits(key, a)
        self.lifecycle(original, snapshot)
        self.storage()
