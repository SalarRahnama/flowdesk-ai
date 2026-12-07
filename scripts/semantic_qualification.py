"""Qualify the pinned model and exact retrieval in a disposable Compose project."""

import argparse
import hashlib
import json
import math
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event, Thread
from uuid import UUID, uuid4

from knowledge_b_integration import CORPUS, StaffClient
from knowledge_fixture_pdf import pdf_fixture
from knowledge_integration import ROOT, SCHEMA, KnowledgeExperiments
from retrieval_metrics import reconstruct
from smoke import COMPOSE, Project, require, wait_for

from flowdesk.embedding import CONTRACT, FILES

OFFLINE = "offline-sha256-unit-v1"
PROFILE = "e5-small-onnx-fp32-43f7a60fb8229fc7fbc011d3"
FROZEN_THRESHOLD = 0.802
MODEL_LAUNCH_MIB = 2400
BROWSER_LAUNCH_MIB = 4096
RUNTIME_FLOOR_MIB = 1500
REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
OVERLAY = ROOT / "infra/docker/semantic.yaml"
MODELS = ROOT / ".artifacts" / "model-cache" / REVISION
JSON_HEADERS = {"Content-Type": "application/json"}
BRIDGE = """
import json,sys,time
from threading import Event
from flowdesk.embedding import SemanticClient
op,items=json.load(sys.stdin)
p=SemanticClient()
started=time.monotonic()
result=p.query(items[0]) if op=='query' else p.passages(items,Event())
print(json.dumps({'result':result,'service_ms':round(1000*(time.monotonic()-started))},allow_nan=False))
"""


def memory_mib():
    if os.name == "nt":
        import ctypes

        class Status(ctypes.Structure):
            _fields_ = [
                ("size", ctypes.c_uint32),
                ("load", ctypes.c_uint32),
                ("totals", ctypes.c_uint64 * 7),
            ]

        row = Status()
        row.size = ctypes.sizeof(row)
        require(ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(row)), "host memory probe")
        return row.totals[1] // 1024**2
    fields = Path("/proc/meminfo").read_text().splitlines()
    return int(next(line.split()[1] for line in fields if line.startswith("MemAvailable:"))) // 1024


class SemanticProject(Project):
    def __init__(self, path):
        super().__init__(path / "experiments.jsonl")
        self.path = path
        self.env |= {"FLOWDESK_MODEL_DIR": str(MODELS), "FLOWDESK_SEMANTIC_EVIDENCE_DIR": str(path)}

    def runtime_memory(self):
        available = memory_mib()
        require(
            available >= RUNTIME_FLOOR_MIB, "host free memory fell below the model safety floor"
        )
        return available

    def compose(self, *args, timeout=90, allowed=(0,), input_text=None):
        return self.command(
            "docker",
            "compose",
            "-p",
            self.name,
            "-f",
            str(COMPOSE),
            "-f",
            str(OVERLAY),
            *args,
            timeout=timeout,
            allowed=allowed,
            input_text=input_text,
        )

    def model_container(self):
        ids = self.compose("ps", "-aq", "embedding").splitlines()
        require(len(ids) == 1, "one model container")
        owner = self.command(
            "docker",
            "inspect",
            "--format",
            '{{index .Config.Labels "com.docker.compose.project"}}',
            ids[0],
        )
        require(owner == self.name, "model container ownership")
        return ids[0]

    def images(self):
        return [image for image in super().images() if image != f"{self.name}-embedding:latest"]

    def cleanup(self):
        image = f"{self.name}-embedding:latest"
        exists = self.started_cleanup_scope and image in super().images()
        if exists:
            owner = self.command(
                "docker",
                "image",
                "inspect",
                "--format",
                '{{index .Config.Labels "com.docker.compose.project"}}',
                image,
            )
            require(owner == self.name, "model image ownership")
        super().cleanup()
        if exists:
            self.command("docker", "image", "rm", image)


def percentile(samples, value):
    return sorted(samples)[max(0, math.ceil(len(samples) * value) - 1)]


def timing(samples):
    return {
        "n": len(samples),
        "p50_ms": percentile(samples, 0.5),
        "p95_ms": percentile(samples, 0.95),
    }


def result_ids(case, ranked, threshold, mode):
    matching = [item for item in ranked if item[mode] >= threshold]
    conflict = any(item["conflict_key"] for item in matching)
    if conflict:
        keys = {item["conflict_key"] for item in matching if item["conflict_key"]}
        extras = [item for item in ranked if item["conflict_key"] in keys]
        matching = extras + [item for item in matching if item not in extras]
    result = list(dict.fromkeys(item["source"] for item in matching))
    expected = case["relevant"]
    return result, bool(conflict and len(set(result) & set(expected)) >= 2)


def metrics(executions, threshold, mode):
    positive = [row for row in executions if row["case"]["relevant"]]
    negative = [row for row in executions if not row["case"]["relevant"]]
    scores = {}
    resolved = foreign = stale = citations = failures = conflicts = 0
    for row in executions:
        case = row["case"]
        ranked = row["ranked"]
        result, marked = result_ids(case, ranked, threshold, mode)
        scores[case["id"]] = result
        conflicts += int(marked and case["expect"] == "conflict")
        failures += int(row["failed"])
        for item in ranked:
            if item["source"] in result[:8]:
                citations += 1
                resolved += item["valid"]
                foreign += item["foreign"]
                stale += item["stale"]
    stats = {
        "answerable": len(positive),
        "unanswerable": len(negative),
        "failures": failures,
        "foreign": foreign,
        "stale": stale,
        "mixed_profile": 0,
        "conflicts": conflicts,
        "citations": citations,
        "resolved": resolved,
        "citation_resolution": resolved / citations if citations else 0,
    }
    stats["abstained"] = sum(
        not scores[row["case"]["id"]] and not row["failed"] for row in negative
    )
    stats["abstention"] = stats["abstained"] / len(negative)
    stats["false_positive"] = sum(bool(scores[row["case"]["id"]]) for row in negative) / len(
        negative
    )
    for k in (1, 3, 5, 8):
        found = [set(scores[row["case"]["id"]][:k]) for row in positive]
        expected = [set(row["case"]["relevant"]) for row in positive]
        hits = [len(got & target) for got, target in zip(found, expected, strict=True)]
        stats[f"hit_count_at_{k}"] = sum(bool(n) for n in hits)
        stats[f"hit_at_{k}"] = stats[f"hit_count_at_{k}"] / len(positive)
        stats[f"recall_at_{k}"] = sum(
            n / len(t) for n, t in zip(hits, expected, strict=True)
        ) / len(positive)
        stats[f"precision_at_{k}"] = sum(hits) / (len(positive) * k)
    stats["mrr"] = sum(
        next(
            (
                1 / rank
                for rank, item in enumerate(scores[row["case"]["id"]][:8], 1)
                if item in row["case"]["relevant"]
            ),
            0,
        )
        for row in positive
    ) / len(positive)
    stats["all_required_at_8"] = sum(
        set(row["case"]["required"]) <= set(scores[row["case"]["id"]][:8]) for row in positive
    )
    return stats, scores


class Evaluation(KnowledgeExperiments):
    def __init__(self, project):
        super().__init__(project, wait_for, require)
        self.corpus_file = CORPUS / "retrieval-corpus-v1.json"
        self.labels_file = CORPUS / "retrieval-labels-v1.json"
        self.corpus = json.loads(self.corpus_file.read_bytes())["documents"]
        self.cases = json.loads(self.labels_file.read_bytes())["cases"]
        self.snapshot = {
            "dataset_sha256": hashlib.sha256(self.labels_file.read_bytes()).hexdigest(),
            "corpus_sha256": hashlib.sha256(self.corpus_file.read_bytes()).hexdigest(),
        }
        self.sources = {}

    def event(self, case, **observed):
        self.p.log(kind="retrieval_experiment", case=case, profile=PROFILE, exit_code=0, **observed)

    def bridge(self, operation, texts):
        require(memory_mib() >= 1500, "host memory fell below the inference safety floor")
        start = time.monotonic()
        data = self.p.compose(
            "exec",
            "-T",
            "api",
            "python",
            "-c",
            BRIDGE,
            input_text=json.dumps([operation, texts]),
        )
        value = json.loads(data)
        return value["result"], round((time.monotonic() - start) * 1000), value["service_ms"]

    def canary(self):
        one, elapsed, service = self.bridge("query", ["How soon will my parcel be tracked?"])
        same, _, _ = self.bridge("query", ["How soon will my parcel be tracked?"])
        rows, _, passage_service = self.bridge("passages", ["Tracking opens within 48 hours."])
        require(
            len(one) == 384 and len(rows[0][0][3]) == 384 and one == same, "genuine vector shape"
        )
        require(abs(math.hypot(*one) - 1) < 1e-5, "genuine unit vector")
        self.event(
            "C01",
            dimension=len(one),
            norm=math.hypot(*one),
            elapsed_ms=elapsed,
            query_service_ms=service,
            passage_service_ms=passage_service,
        )
        actual = self.p.command(
            "docker",
            "inspect",
            "--format",
            "{{.HostConfig.NetworkMode}}",
            self.p.model_container(),
        )
        probe = """
import json,os,socket,tempfile
from pathlib import Path
from flowdesk.embedding import EmbeddingError,checked_artifacts
assert set(name for _,name in socket.if_nameindex())=={'lo'}
assert not any('PASSWORD' in name or 'CSRF' in name for name in os.environ)
with tempfile.TemporaryDirectory(dir='/dev/shm') as temp:
    for missing in (True,False):
        if not missing:
            (Path(temp)/'model.onnx').write_bytes(b'wrong artifact')
        try:
            checked_artifacts(Path(temp))
        except EmbeddingError:
            continue
        raise AssertionError('unverified model accepted')
print(json.dumps({'network_denied':True,'unverified_artifacts_rejected':2}))
"""
        require(actual == "none", "inference container inherited an external network")
        result = json.loads(self.p.compose("exec", "-T", "embedding", "python", "-c", probe))
        self.event("C02", **result)
        long_text = ("甲乙丙丁戊己庚辛壬癸" * 230) + " policy exception at the last character"
        sections, duration, service = self.bridge("passages", [long_text])
        parts = sections[0]
        require(len(parts) > 1 and all(0 < part[2] <= 512 for part in parts), "token subdivision")
        require("".join(long_text[x[0] : x[1]] for x in parts) == long_text, "source span lost")
        self.event(
            "C03", units=len(parts), elapsed_ms=duration, service_ms=service, end=parts[-1][1]
        )

    def corpus_ingestion(self):
        records = {row["id"]: row for row in self.corpus}
        rows = [records["expired"], records["obsolete"]]
        rows.extend(item for item in self.corpus if item not in rows)
        expires = datetime.now(UTC) + timedelta(seconds=28)
        for row in rows:
            source = row["text"]
            require(hashlib.sha256(source.encode()).hexdigest() == row["sha256"], "corpus checksum")
            client = self.admin[row["org"]]
            meta = {field: row[field] for field in ("scope", "locale", "title")}
            if row["id"] == "obsolete":
                meta["title"] = records["tracking"]["title"]
            if row["conflict_key"]:
                meta["conflict_key"] = row["conflict_key"]
            if row["id"] == "expired":
                meta["effective_until"] = expires.isoformat()
            if row["id"] == "future":
                meta["effective_from"] = "2099-01-01T00:00:00Z"
            body = pdf_fixture([source]) if row["format"] == "pdf" else source.encode()
            target = self.sources["obsolete"]["document_id"] if row["id"] == "tracking" else None
            accepted = client.upload(
                uuid4(),
                body,
                row["format"],
                document=target,
                org=row["org"],
                meta=meta,
            )[0]
            self.sources[row["id"]] = accepted
            self.reaches(accepted["job_id"], lambda s: s["state"] == "complete", "corpus ingestion")
            path = f"/orgs/{row['org']}/knowledge/documents/{accepted['document_id']}"
            if row["lifecycle"] not in {"future", "staged"}:
                client.call(
                    "POST", f"{path}/versions/{accepted['version_id']}/publish", expected=204
                )
            if row["lifecycle"] == "withdrawn":
                client.call("DELETE", path, expected=204)
        wait_for("actual policy expiry", lambda: datetime.now(UTC) >= expires, 30)

    def request_index(self, row):
        require(memory_mib() >= 1500, "host memory fell below the indexing safety floor")
        accepted = self.sources[row["id"]]
        address = f"/orgs/{row['org']}/knowledge/versions/{accepted['version_id']}/reindex"
        client = self.admin[row["org"]]
        job = client.call("POST", address, expected=202)[0]["job_id"]
        replay = client.call("POST", address, expected=202)[0]["job_id"]
        require(job == replay, "repeated indexing created a different job")
        before = self.state(accepted["job_id"])["terminal_receipt"]
        ready = self.reaches(job, lambda s: s["state"] in {"complete", "dead"}, "index completion")
        require(
            ready["state"] == "complete", f"index failed for {row['id']}: {ready['failure_code']}"
        )
        require(
            self.state(accepted["job_id"])["terminal_receipt"] == before, "source receipt changed"
        )
        return job, ready

    def exact(self, case, vector):
        identity = UUID(int=101 if case["org"] == "shop-a" else 102)
        require(case["scope"] in {"shipping", "returns", "general"}, "invalid fixture scope")
        require(re.fullmatch(r"[a-z]{2}(?:-[A-Z]{2})?", case["locale"]), "invalid fixture locale")
        start = time.monotonic()
        raw = self.sql(f"""BEGIN;
          SELECT set_config('flowdesk.org_id','{identity}',true);
          SELECT coalesce(jsonb_agg(payload ORDER BY score DESC, id),'[]') FROM (
            SELECT e.evidence_id AS id,1-(e.semantic_vector OPERATOR(extensions.<=>)
                '{json.dumps(vector, allow_nan=False)}'::extensions.vector) AS score,
                (to_jsonb(e)-'semantic_vector'-'offline_vector') || jsonb_build_object(
                  'similarity',1-(e.semantic_vector OPERATOR(extensions.<=>)
                  '{json.dumps(vector, allow_nan=False)}'::extensions.vector)
                ) AS payload
            FROM {SCHEMA}.eligible_evidence('{identity}','{PROFILE}','{case["scope"]}',
                '{case["locale"]}',clock_timestamp()) e ORDER BY score DESC,id LIMIT 64
          ) r;
          ROLLBACK;""")
        return json.loads(raw.splitlines()[-1]), round((time.monotonic() - start) * 1000)

    def execute(self, cases):
        index = {x["version_id"]: label for label, x in self.sources.items()}
        source = {x["id"]: x for x in self.corpus}
        results = []
        for case in cases:
            vector, inference, model_ms = self.bridge("query", [case["query"]])
            rows, sql = self.exact(case, vector)
            terms = set(re.findall(r"\w+", case["query"].lower()))
            ranked = []
            for item in rows:
                label = index[item["version_id"]]
                document = source[label]
                excerpt = item["excerpt"]
                lexical = len(terms & set(re.findall(r"\w+", excerpt.lower()))) / max(1, len(terms))
                ranked.append(
                    {
                        "source": label,
                        "id": item["evidence_id"],
                        "version": item["version_id"],
                        "semantic": item["similarity"],
                        "lexical": lexical,
                        "conflict_key": item["conflict_key"],
                        "foreign": document["org"] != case["org"],
                        "stale": document["lifecycle"] != "current",
                        "valid": hashlib.sha256(excerpt.encode()).hexdigest() == item["checksum"]
                        and len(excerpt) == item["source_end"] - item["source_start"],
                    }
                )
            results.append(
                {
                    "case": case,
                    "ranked": ranked,
                    "failed": False,
                    "inference_ms": inference,
                    "model_ms": model_ms,
                    "sql_ms": sql,
                }
            )
        return results

    def activate(self):
        admin = self.admin["shop-a"]
        upload = admin.upload(
            uuid4(),
            b"Policy text staged during replacement profile preparation.",
            meta={"locale": "es", "title": "Synthetic activation race"},
        )[0]
        self.reaches(upload["job_id"], lambda row: row["state"] == "complete", "activation fixture")
        document = f"/orgs/shop-a/knowledge/documents/{upload['document_id']}"
        publish = f"{document}/versions/{upload['version_id']}/publish"
        admin.call("POST", publish, expected=204)
        profile = "/orgs/shop-a/knowledge/profile"
        mode = b'{"mode":"semantic"}'
        admin.call("POST", profile, mode, JSON_HEADERS, expected=409)
        address = f"/orgs/shop-a/knowledge/versions/{upload['version_id']}/reindex"
        self.p.check_ownership("worker")
        self.p.compose("stop", "worker")
        try:
            job = admin.call("POST", address, expected=202)[0]["job_id"]
            require(admin.call("POST", address, expected=202)[0]["job_id"] == job, "duplicate job")
            self.scenario(job, "index_hold")
        finally:
            self.p.compose("start", "worker")
        self.marker(job, 1, "indexing")
        exit_code = self.interrupt()
        row = self.reaches(job, lambda s: s["state"] == "complete", "semantic index recovery", 50)
        require(row["generation"] == 2, "stale indexing generation")
        require(
            self.sql(f"SELECT {SCHEMA}.finish_reindex('{UUID(job)}',1,'[]')") == "f",
            "stale index completion advanced state",
        )
        self.event(
            "C06",
            worker_exit=exit_code,
            generation=row["generation"],
            job_id=job,
            receipt=row["terminal_receipt"],
            stale_denied=True,
        )
        admin.call("POST", profile, mode, JSON_HEADERS, expected=204)
        self.admin["shop-b"].call(
            "POST", "/orgs/shop-b/knowledge/profile", mode, JSON_HEADERS, expected=204
        )
        new = admin.upload(
            uuid4(),
            b"New policies stay staged until the configured embedding exists.",
            meta={"locale": "es", "title": "Synthetic unindexed replacement"},
        )[0]
        self.reaches(new["job_id"], lambda s: s["state"] == "complete", "unindexed source staged")
        version = f"{new['document_id']}/versions/{new['version_id']}"
        admin.call("POST", f"/orgs/shop-a/knowledge/documents/{version}/publish", expected=409)
        self.event(
            "C07",
            incomplete_activation_status=409,
            ready_activation_status=204,
            unindexed_publish_status=409,
            competing_version=upload["version_id"],
        )
        self.p.compose("stop", "worker")
        try:
            target = f"/orgs/shop-a/knowledge/versions/{new['version_id']}/reindex"
            acknowledged = admin.call("POST", target, expected=202)[0]["job_id"]
            self.scenario(acknowledged, "ack")
        finally:
            self.p.compose("start", "worker")
        self.marker(acknowledged, 1, "committed")
        original = self.state(acknowledged)["terminal_receipt"]
        message = self.deliveries(acknowledged)[0]["message_id"]
        exit_code = self.interrupt()
        wait_for(
            "genuine re-index broker redelivery",
            lambda: sum(row["message_id"] == message for row in self.deliveries(acknowledged)) >= 2,
            45,
        )
        require(
            self.state(acknowledged)["terminal_receipt"] == original, "duplicate receipt changed"
        )
        admin.call("POST", f"/orgs/shop-a/knowledge/documents/{version}/publish", expected=204)
        self.event(
            "C06-ACK",
            job_id=acknowledged,
            worker_exit=exit_code,
            message_id=message,
            receipt_preserved=True,
        )

    def profile_races(self):
        admin = self.admin["shop-a"]
        second = StaffClient(self.p.base, self.p.fixture_password, "admin-a")
        root = "/orgs/shop-a/knowledge"
        profile = root + "/profile"
        enable = b'{"mode":"semantic"}'

        def candidate(title):
            upload = admin.upload(
                uuid4(),
                b"Fictional policy under semantic race qualification.",
                meta={"title": title, "locale": "it"},
            )[0]
            self.reaches(
                upload["job_id"], lambda row: row["state"] == "complete", "race fixture staged"
            )
            path = f"{root}/documents/{upload['document_id']}"
            publish = f"{path}/versions/{upload['version_id']}/publish"
            address = f"{root}/versions/{upload['version_id']}/reindex"
            self.p.check_ownership("worker")
            self.p.compose("stop", "worker")
            try:
                job = admin.call("POST", address, expected=202)[0]["job_id"]
                self.scenario(job, "index_hold")
            finally:
                self.p.compose("start", "worker")
            self.marker(job, 1, "indexing")
            return upload, path, publish, job

        for action in ("withdraw", "suspend"):
            upload, path, publish, job = candidate(f"Synthetic semantic {action} race")
            version = UUID(upload["version_id"])
            admin.call("POST", publish, expected=409)
            if action == "withdraw":
                admin.call("DELETE", path, expected=204)
            else:
                self.sql(
                    "UPDATE flowdesk_identity_data.organizations SET status='suspended' "
                    "WHERE slug='shop-a'"
                )
            try:
                self.release(job, 1, "indexing")
                terminal = self.reaches(
                    job, lambda row: row["state"] == "dead", f"index denied after {action}"
                )
                reason = "document_withdrawn" if action == "withdraw" else "tenant_ineligible"
                require(terminal["failure_code"] == reason, f"wrong classification for {action}")
                units = self.sql(
                    f"SELECT count(*) FROM {SCHEMA}.knowledge_embeddings "
                    f"WHERE org_id='{UUID(int=101)}' AND version_id='{version}'"
                )
                require(units == "0", f"index produced effects after {action}")
                self.event(f"E-index-{action}", reason=reason, units=0, job_id=job)
            finally:
                if action == "suspend":
                    self.sql(
                        "UPDATE flowdesk_identity_data.organizations SET status='active' "
                        "WHERE slug='shop-a'"
                    )

        upload, path, publish, job = candidate("Synthetic semantic activation race")
        admin.call("POST", profile, b'{"mode":"offline"}', JSON_HEADERS, expected=204)
        # Both outcomes are safe under the shared organization lock. If
        # publication wins, incomplete activation must fail. If activation wins,
        # the pending index makes publication fail.
        with ThreadPoolExecutor(max_workers=2) as clients:
            activating = clients.submit(
                second.call, "POST", profile, enable, JSON_HEADERS, expected=(204, 409)
            )
            publication = admin.call("POST", publish, expected=(204, 409))[2]
            activation = activating.result()[2]
        require(sorted((activation, publication)) == [204, 409], "publication and activation race")
        self.release(job, 1, "indexing")
        indexed = self.reaches(job, lambda row: row["state"] == "complete", "race index complete")
        with ThreadPoolExecutor(max_workers=2) as clients:
            parallel = clients.submit(
                second.call, "POST", profile, enable, JSON_HEADERS, expected=204
            )
            admin.call("POST", profile, enable, JSON_HEADERS, expected=204)
            parallel.result()
        if publication == 409:
            admin.call("POST", publish, expected=204)
        admin.call("DELETE", path, expected=204)
        require(
            self.state(job)["terminal_receipt"] == indexed["terminal_receipt"],
            "publication changed the indexing receipt",
        )
        self.event(
            "E-index-activation",
            activation_status=activation,
            publication_status=publication,
            concurrent_activations=2,
            receipt_preserved=True,
            version_id=upload["version_id"],
        )

    def http_observation(self, rows, expected, *, evidence="heldout-http"):
        sessions = {
            "shop-a": StaffClient(self.p.base, self.p.fixture_password, "agent-a"),
            "shop-b": StaffClient(self.p.base, self.p.fixture_password, "agent-b"),
        }
        by_version = {value["version_id"]: label for label, value in self.sources.items()}
        retrieval_times, resolution_times = [], []
        seen = {"queries": 0, "valid": 0, "abstained": 0, "conflicts": 0}
        sample, observations = None, []
        for row in rows:
            require(memory_mib() >= 1500, "host memory fell below the inference safety floor")
            case = row["case"]
            query = {key: case[key] for key in ("query", "scope", "locale")}
            root = f"/orgs/{case['org']}/knowledge"
            client = sessions[case["org"]]
            started = time.monotonic()
            payload = client.call(
                "POST",
                root + "/retrievals",
                json.dumps(query).encode(),
                JSON_HEADERS,
                expected=200,
            )[0]
            retrieval_times.append(round((time.monotonic() - started) * 1000))
            actual = [by_version[ref["version_id"]] for ref in payload["citations"]]
            if expected is not None:
                require(
                    set(actual) == set(expected[case["id"]][:8]),
                    f"HTTP evidence drift {case['id']}",
                )
            require(payload["profile"] == PROFILE, "HTTP profile drift")
            require(
                len({ref["evidence_id"] for ref in payload["citations"]}) == len(actual),
                f"Repeated citation {case['id']}",
            )
            seen["queries"] += 1
            seen["abstained"] += int(not actual and not case["relevant"])
            seen["conflicts"] += int(payload["status"] == "conflict")
            valid = 0
            for label, ref in zip(actual, payload["citations"], strict=True):
                document = next(item for item in self.corpus if item["id"] == label)
                require(
                    document["org"] == case["org"]
                    and document["lifecycle"] == "current"
                    and document["scope"] == ref["scope"] == case["scope"]
                    and document["locale"] == ref["locale"] == case["locale"]
                    and ref["profile"] == PROFILE,
                    f"Unauthorized or incompatible citation {case['id']}",
                )
                fields = ("scope", "locale", "profile", "version_id", "evidence_id", "checksum")
                proof = {name: ref[name] for name in fields}
                started = time.monotonic()
                resolved = client.call(
                    "POST",
                    root + "/citations/resolve",
                    json.dumps(proof).encode(),
                    JSON_HEADERS,
                    expected=200,
                )[0]
                resolution_times.append(round((time.monotonic() - started) * 1000))
                fields = (
                    *fields,
                    "document_id",
                    "source_start",
                    "source_end",
                    "source_page",
                    "source_heading",
                    "excerpt",
                )
                require(all(resolved[name] == ref[name] for name in fields), "citation changed")
                require(
                    hashlib.sha256(ref["excerpt"].encode()).hexdigest() == ref["checksum"],
                    "citation checksum changed",
                )
                seen["valid"] += 1
                valid += 1
                if sample is None:
                    sample = case["org"], query, proof
            observations.append(
                {
                    "id": case["id"],
                    "relevant": case["relevant"],
                    "required": case["required"],
                    "expect": case["expect"],
                    "status": payload["status"],
                    "returned": actual,
                    "failed": False,
                    "citations": len(actual),
                    "resolved": valid,
                    "profile": PROFILE,
                    "latency_ms": retrieval_times[-1],
                }
            )
        self.p.path.joinpath(f"{evidence}.jsonl").write_text(
            "".join(json.dumps(row) + "\n" for row in observations), encoding="utf-8"
        )
        seen["retrieval_time"] = timing(retrieval_times)
        seen["resolution_time"] = timing(resolution_times) if resolution_times else {"n": 0}
        seen["independent_metrics"] = reconstruct(observations)
        if evidence == "heldout-http":
            self.event("C08", **seen)
            self.event("C13", revalidated=seen["valid"])
            self.event("C16", abstained=seen["abstained"], conflicts=seen["conflicts"])
        return sessions, sample, seen

    def challenge(self):
        fixture = CORPUS / "retrieval-challenge-v1.json"
        cases = []
        for identity, org, scope, locale, query, relevant, *expect in json.loads(
            fixture.read_bytes()
        )["cases"]:
            cases.append(
                {
                    "case": dict(
                        id=identity,
                        org=org,
                        scope=scope,
                        locale=locale,
                        query=query,
                        relevant=relevant,
                        required=relevant,
                        expect=expect[0] if expect else ("evidence" if relevant else "abstain"),
                    )
                }
            )
        _, _, result = self.http_observation(cases, None, evidence="challenge-http")
        return {"dataset_sha256": hashlib.sha256(fixture.read_bytes()).hexdigest(), **result}

    def profile_boundary(self, actor):
        probe = """
import json,sys,psycopg
from flowdesk.embedding import SEMANTIC
from flowdesk.knowledge_source import PROFILE
from flowdesk.settings import Settings
from flowdesk.staff_security import token_digest
proof = token_digest(json.load(sys.stdin))
assert proof
sql = "SELECT flowdesk_knowledge.rank_evidence(%s,'shop-a',%s,'shipping','en',%s)"
with psycopg.connect(**Settings.from_env().db_options()) as conn:
    conn.execute("SELECT set_config('flowdesk.org_id','00000000-0000-0000-0000-000000000065',true)")
    for profile, vector, reason in (
        (PROFILE, [1]+[0]*15, 'profile_changed'),
        (SEMANTIC, [1]+[0]*15, 'invalid_vector'),
        (SEMANTIC, [0]*384, 'invalid_vector'),
    ):
        row = conn.execute(sql, (proof,profile,json.dumps(vector))).fetchone()[0]
        assert row == {'result':reason}, row
print(json.dumps({'profile_mismatch':True,'dimension_mismatch':True,'zero_norm':True}))
"""
        value = actor.cookies.get("flowdesk_dev")
        observed = json.loads(
            self.p.compose("exec", "-T", "api", "python", "-c", probe, input_text=json.dumps(value))
        )
        self.event("C04", **observed)

    def outage(self, sessions, sample):
        org, data, proof = sample
        root = f"/orgs/{org}/knowledge"
        session = sessions[org]
        self.p.model_container()
        self.p.compose("stop", "embedding")
        try:
            response = session.call(
                "POST",
                root + "/retrievals",
                json.dumps(data).encode(),
                JSON_HEADERS,
                expected=503,
            )[0]
            require(response["error"]["code"] == "embedding_unavailable", "fallback on outage")
            session.call("GET", "/auth/session", expected=200)
            session.call("GET", f"/orgs/{org}/tickets?limit=1", expected=200)
        finally:
            self.p.compose("start", "embedding")
        start = time.monotonic()
        wait_for(
            "provider recovery",
            lambda: session.call("GET", root + "/profile", expected=200)[0]["semantic_available"],
            90,
        )
        session.call(
            "POST", root + "/retrievals", json.dumps(data).encode(), JSON_HEADERS, expected=200
        )
        self.event(
            "C18",
            response=503,
            safe_error=response["error"]["code"],
            healthy_session=200,
            recovered_ms=round((time.monotonic() - start) * 1000),
        )
        target_doc = next(
            row for row in self.sources.values() if row["version_id"] == proof["version_id"]
        )["document_id"]
        self.admin[org].call("DELETE", root + f"/documents/{target_doc}", expected=204)
        session.call(
            "POST",
            root + "/citations/resolve",
            json.dumps(proof).encode(),
            JSON_HEADERS,
            expected=404,
        )
        self.event("C14", after_withdrawal=404, stale_excerpt_returned=False)

    def memory_evidence(self):
        command = """
import json,re
from pathlib import Path
rss=[]
for process in Path('/proc').iterdir():
    if process.name.isdecimal():
        try:
            text=(process/'status').read_text()
        except OSError:
            continue
        match=re.search(r'^VmHWM:\\s+(\\d+)',text,re.M)
        if match:
            rss.append(int(match[1]))
print(json.dumps({'peak_rss_kib':max(rss),'cgroup_peak_bytes':int(
    Path('/sys/fs/cgroup/memory.peak').read_text())}))
"""
        return json.loads(self.p.compose("exec", "-T", "embedding", "python", "-c", command))

    def qualify(self, *, frozen_threshold=None):
        self.canary()
        self.admin = {
            "shop-a": StaffClient(self.p.base, self.p.fixture_password, "admin-a"),
            "shop-b": StaffClient(self.p.base, self.p.fixture_password, "admin-b"),
        }
        self.corpus_ingestion()
        start = time.monotonic()
        for row in self.corpus:
            if row["lifecycle"] == "current":
                job, indexed = self.request_index(row)
                self.event("C05", source=row["id"], job_id=job, receipt=indexed["terminal_receipt"])
        index_ms = round((time.monotonic() - start) * 1000)
        calibration_record = {}
        if frozen_threshold is None:
            calibration = self.execute(
                [case for case in self.cases if case["split"] == "calibration"]
            )

            def candidate(gate):
                values, _ = metrics(calibration, gate, "semantic")
                return (
                    min(values["hit_at_5"] / 0.9, values["abstention"] / 0.85),
                    values["hit_at_5"] + values["abstention"],
                    gate,
                )

            threshold = max((i / 1000 for i in range(500, 1001)), key=candidate)
            calibration_record = {
                "calibration_metrics": metrics(calibration, threshold, "semantic")[0]
            }
        else:
            threshold = frozen_threshold
            calibration_record = {"calibration": "Reused the frozen CP03-C threshold"}
        self.p.path.joinpath("frozen-threshold.json").write_text(
            json.dumps(
                {
                    "profile": PROFILE,
                    "threshold": threshold,
                    **self.snapshot,
                    **calibration_record,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        heldout = self.execute([case for case in self.cases if case["split"] == "heldout"])
        semantic, results = metrics(heldout, threshold, "semantic")
        lexical_rows = [
            row | {"ranked": sorted(row["ranked"], key=lambda x: (-x["lexical"], x["source"]))}
            for row in heldout
        ]
        lexical, lexical_results = metrics(lexical_rows, 0.001, "lexical")
        for row in heldout:
            case = {k: v for k, v in row["case"].items() if k != "query"}
            key = case["id"]
            output = row | {"case": case, "semantic": results[key], "lexical": lexical_results[key]}
            with self.p.path.joinpath("heldout.jsonl").open("a", encoding="utf-8") as file:
                file.write(json.dumps(output, ensure_ascii=False) + "\n")
        passed = (
            semantic["hit_at_5"] >= 0.9
            and semantic["recall_at_5"] >= 0.85
            and semantic["abstention"] >= 0.85
            and semantic["citation_resolution"] == 1
            and not any(semantic[k] for k in ("foreign", "stale", "mixed_profile", "failures"))
        )
        summary = {
            "revision": 1,
            "profile": PROFILE,
            "model_revision": REVISION,
            "model_artifacts": FILES,
            "runtime": CONTRACT["runtime"],
            "baseline_commit": self.p.command("git", "-C", str(ROOT), "rev-parse", "HEAD"),
            "baseline_tree": self.p.command("git", "-C", str(ROOT), "rev-parse", "HEAD^{tree}"),
            "threshold": threshold,
            **self.snapshot,
            "metrics": semantic,
            "lexical": lexical,
            "gate_passed": passed,
            "query_bridge": timing([row["inference_ms"] for row in heldout]),
            "query_model_service": timing([row["model_ms"] for row in heldout]),
            "database_bridge": timing([row["sql_ms"] for row in heldout]),
            "index_ms": index_ms,
        }
        self.p.path.joinpath("summary.json").write_text(
            json.dumps(summary, indent=2), encoding="utf-8"
        )
        if passed:
            if frozen_threshold is not None:
                require(
                    len(heldout) == 40
                    and semantic["hit_count_at_1"] == 30
                    and semantic["hit_count_at_5"] == semantic["all_required_at_8"] == 32
                    and semantic["abstained"] == 8
                    and semantic["resolved"] == semantic["citations"] == 48,
                    "CP03-C frozen held-out results changed",
                )
            self.p.path.joinpath("semantic.json").write_text(json.dumps(summary), encoding="utf-8")
            self.activate()
            users, sample, seen = self.http_observation(heldout, results)
            self.profile_boundary(users["shop-a"])
            summary["http"] = seen
            if frozen_threshold is not None:
                independent = seen["independent_metrics"]
                require(
                    independent["hits_at_5"] >= 29
                    and independent["recall_at_5"] >= 0.85
                    and independent["abstained"] >= 7
                    and independent["resolved"] == independent["citations"] == 48
                    and independent["conflicts"] == {"tp": 2, "fp": 0, "tn": 38, "fn": 0},
                    "CP03-E actual HTTP quality gates failed",
                )
                summary["challenge"] = self.challenge()
                self.profile_races()
                browser_qualification(self.p, self)
            self.outage(users, sample)
            summary["memory"] = self.memory_evidence()
            self.p.path.joinpath("summary.json").write_text(
                json.dumps(summary, indent=2), encoding="utf-8"
            )
            self.event("C20", **summary["memory"], **seen["retrieval_time"])
        report = (
            "# CP03-C semantic evaluation\n\n"
            f"- Profile `{PROFILE}` at threshold {threshold:.3f}.\n"
            f"- Hit@5 {semantic['hit_count_at_5']}/{semantic['answerable']}. "
            f"Mean recall@5 {semantic['recall_at_5']:.1%}.\n"
            f"- Correct abstention {semantic['abstained']}/{semantic['unanswerable']}. "
            f"Source resolution {semantic['resolved']}/{semantic['citations']}.\n"
            f"- Lexical baseline hit@5 {lexical['hit_count_at_5']}/{lexical['answerable']}, "
            f"abstention {lexical['abstained']}/{lexical['unanswerable']}.\n"
            f"- Held-out gate {'passed' if passed else 'failed'}.\n"
        )
        self.p.path.joinpath("report.md").write_text(report, encoding="utf-8")
        self.event("C17", **{k: v for k, v in summary.items() if k != "profile"})
        return passed


def browser_qualification(project, evaluation):
    from knowledge_workspace_integration import KnowledgeBrowser

    require(memory_mib() >= 1500, "host free memory fell below the browser qualification floor")
    browser = KnowledgeBrowser(project, wait_for, require)
    admin = evaluation.admin["shop-a"]
    profile = "/orgs/shop-a/knowledge/profile"
    admin.call("POST", profile, b'{"mode":"offline"}', JSON_HEADERS, expected=204)
    blocker = browser.fixture(admin, "Blue Finch unindexed activation fixture", publish=True)
    cases = {case["id"]: case for case in evaluation.cases}
    browser_args = {"abstain": cases["q53"], "conflict": cases["q51"]}
    browser.capture_active(admin, project.path / "screenshots")
    result = browser.run_browser(
        "semantic", captures=project.path / "screenshots", blocker=blocker, **browser_args
    )
    browser.verify_database(result, semantic=True)
    project.model_container()
    project.compose("stop", "embedding")
    try:
        browser.run_browser("outage", **browser_args)
    finally:
        project.compose("start", "embedding")
    wait_for(
        "browser provider recovery",
        lambda: admin.call("GET", profile, expected=200)[0]["semantic_available"],
        90,
    )
    browser.run_browser("recovery", **browser_args)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--browser", action="store_true", help="replay frozen CP03-C and run CP03-D"
    )
    parser.add_argument(
        "--preflight-only",
        action="store_true",
        help="check memory without building or starting containers",
    )
    args = parser.parse_args()
    launch_mib = BROWSER_LAUNCH_MIB if args.browser else MODEL_LAUNCH_MIB
    available = memory_mib()
    print(f"Host available: {available} MiB. Launch requirement: {launch_mib} MiB.", flush=True)
    if available < launch_mib:
        raise SystemExit(
            f"Insufficient host memory for semantic qualification ({available} MiB available)."
        )
    if args.preflight_only:
        return
    checkpoint = "cp03d" if args.browser else "cp03c"
    evidence = ROOT / ".artifacts" / f"{checkpoint}-semantic-{uuid4().hex[:12]}"
    evidence.mkdir()
    project = SemanticProject(evidence)
    print(f"Evidence directory: {evidence.name}", flush=True)
    done = Event()
    runtime = Event()
    observations = {"qualifying_minimum_mib": None, "cleanup_minimum_mib": None}

    def monitor():
        while not done.is_set():
            key = "qualifying_minimum_mib" if runtime.is_set() else "cleanup_minimum_mib"
            value = memory_mib()
            low = observations[key]
            observations[key] = value if low is None else min(low, value)
            done.wait(0.5)

    observer = Thread(target=monitor, name="qualification-memory-observer")
    sampling = False
    try:
        project.verify_safe_project()
        project.started_cleanup_scope = True
        project.compose("config", "--quiet")
        project.compose("build", timeout=1200)
        wait_for(
            f"{launch_mib} MiB free before starting the knowledge stack",
            lambda: memory_mib() >= launch_mib,
            30,
        )
        runtime.set()
        observer.start()
        sampling = True
        start = time.monotonic()
        project.compose("up", "--no-build", "--wait", "--wait-timeout", "130", timeout=160)
        project.log(
            kind="startup",
            duration_ms=round((time.monotonic() - start) * 1000),
            free_mib=memory_mib(),
        )
        project.runtime_memory()
        project.compose(
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "migrate",
            "python",
            "-m",
            "flowdesk.staff_operator",
            "seed",
            "--test-password-stdin",
            input_text=project.fixture_password + "\n",
        )
        evaluation = Evaluation(project)
        passed = evaluation.qualify(frozen_threshold=FROZEN_THRESHOLD if args.browser else None)
        minimum = observations["qualifying_minimum_mib"]
        require(
            minimum is not None and minimum >= RUNTIME_FLOOR_MIB,
            "host memory dipped below the model safety floor during qualification",
        )
    except Exception:
        evidence.joinpath("semantic.json").unlink(missing_ok=True)
        raise
    finally:
        runtime.clear()
        try:
            project.cleanup()
        finally:
            done.set()
            if sampling:
                observer.join()
                project.log(
                    kind="host_memory",
                    launch_mib=launch_mib,
                    runtime_floor_mib=RUNTIME_FLOOR_MIB,
                    final_mib=memory_mib(),
                    **observations,
                )
    raise SystemExit(0 if passed else 1)


if __name__ == "__main__":
    main()
