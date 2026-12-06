"""Run the browser against owned Compose services and reconstruct its effects in PostgreSQL."""

import argparse
import json
from uuid import UUID, uuid4

from knowledge_b_integration import StaffClient
from knowledge_integration import ROOT, SCHEMA, KnowledgeExperiments


class KnowledgeBrowser(KnowledgeExperiments):
    def run_browser(self, mode, *, engine="chromium", captures=None, **data):
        evidence = json.loads(
            self.p.command(
                self.p.env.get("FLOWDESK_NODE", "node"),
                str(ROOT / "apps/web/scripts/knowledge-browser.mjs"),
                self.p.base,
                str(captures) if captures else "-",
                mode,
                engine,
                timeout=210,
                input_text=json.dumps({"password": self.p.fixture_password, **data}),
            )
        )
        self.p.log(kind="knowledge_workspace_browser", **evidence)
        return evidence

    def fixture(self, admin, title, *, locale="en-AU", org="shop-a", publish=False):
        item = admin.upload(
            uuid4(),
            b"Synthetic knowledge browser test policy. The fixture contains no customer details.",
            org=org,
            meta={"title": title, "locale": locale},
        )[0]
        self.reaches(item["job_id"], lambda row: row["state"] == "complete", "fixture staged")
        if publish:
            path = f"/orgs/{org}/knowledge/documents/{item['document_id']}"
            admin.call("POST", f"{path}/versions/{item['version_id']}/publish", expected=204)
        return item

    def capture_active(self, admin, captures):
        self.p.check_ownership("worker")
        self.p.compose("stop", "worker")
        try:
            active = admin.upload(
                uuid4(),
                b"Fictional Blue Finch parser work in progress.",
                meta={"title": "Blue Finch ingestion monitor", "locale": "en-AU"},
            )[0]
            self.scenario(active["job_id"], "kill_claim")
        finally:
            self.p.compose("start", "worker")
        self.marker(active["job_id"], 1, "claimed")
        try:
            self.run_browser("active", captures=captures, active=active)
        finally:
            self.release(active["job_id"], 1, "claimed")
        self.reaches(
            active["job_id"], lambda row: row["state"] == "complete", "active job complete"
        )

    def verify_database(self, evidence, *, semantic=False):
        document = UUID(evidence["document"])
        org = UUID(int=101)
        snapshot = json.loads(
            self.sql(f"""
            SELECT jsonb_build_object('organization',o.slug,'active_profile',o.knowledge_profile,
              'lifecycle',d.state,'withdrawn',d.withdrawn_at IS NOT NULL,
              'foreign_rows',(SELECT count(*) FROM {SCHEMA}.knowledge_documents AS x
                 WHERE x.id=d.id AND x.org_id<>d.org_id),
              'versions',(SELECT jsonb_agg(jsonb_build_object('id',v.id,'number',v.version_number,
                   'processing',v.processing_state,'publication',v.publication_state,
                   'published',v.published_at IS NOT NULL,'source_sha256',v.source_checksum,
                   'source_bytes',v.source_bytes,'normalized_chunks',(SELECT count(*)
                       FROM {SCHEMA}.knowledge_chunks c
                       WHERE (c.org_id,c.version_id)=(v.org_id,v.id)),
                   'source_reference',v.blob_key IS NOT NULL,
                   'semantic_units',(SELECT count(*) FROM {SCHEMA}.knowledge_embeddings e
                       WHERE (e.org_id,e.version_id)=(v.org_id,v.id)),
                   'jobs',(SELECT jsonb_agg(jsonb_build_object('id',j.id,'kind',j.kind,
                       'attempts',j.attempts,'state',j.state,'key',j.operation_key,
                       'failure',j.failure_code,'receipt',j.terminal_receipt) ORDER BY j.kind)
                     FROM {SCHEMA}.durable_jobs j WHERE (j.org_id,j.version_id)=(v.org_id,v.id)))
                 ORDER BY v.version_number)
                 FROM {SCHEMA}.knowledge_document_versions v
                 WHERE (v.org_id,v.document_id)=(d.org_id,d.id)))
            FROM {SCHEMA}.knowledge_documents d
            JOIN flowdesk_identity_data.organizations o ON o.id=d.org_id
            WHERE (d.org_id,d.id)=('{org}','{document}')
        """)
        )
        assert snapshot["organization"] == "shop-a" and snapshot["foreign_rows"] == 0
        assert snapshot["lifecycle"] == "withdrawn" and snapshot["withdrawn"]
        versions = snapshot["versions"]
        assert [row["id"] for row in versions] == [row["version_id"] for row in evidence["uploads"]]
        expected = ["withdrawn"] * (2 if semantic else 3)
        assert [row["publication"] for row in versions] == expected
        published = [True, True] if semantic else [True, False, False]
        assert [row["published"] for row in versions] == published
        for upload, version in zip(evidence["uploads"], versions, strict=True):
            assert upload["source_sha256"] == version["source_sha256"]
            assert version["source_reference"] and version["source_bytes"] > 0
            source, *indexes = version["jobs"]
            assert source["kind"] == "knowledge_ingest" and source["id"] == upload["job_id"]
            assert source["key"] == upload["key"] and source["receipt"]["job_id"] == source["id"]
            if source["state"] == "complete":
                assert source["receipt"]["chunk_count"] == version["normalized_chunks"] > 0
            else:
                assert source["state"] == "dead" and version["processing"] == "failed"
                assert source["failure"].startswith("pdf_") and version["normalized_chunks"] == 0
            if semantic:
                (index,) = indexes
                assert index["id"] in {row["index_job"] for row in evidence["transitions"]}
                assert index["state"] == "complete" and index["receipt"]["job_id"] == index["id"]
                assert index["receipt"]["unit_count"] == version["semantic_units"] > 0
                assert index["receipt"]["profile"] == snapshot["active_profile"]
            assert upload["replayed"] == (version["number"] == 1)
        if not semantic:
            late = evidence["late_upload"]
            late_job, late_version, late_document, late_key = map(
                UUID, (late["job_id"], late["version_id"], late["document_id"], late["key"])
            )
            assert (
                self.sql(f"""
                SELECT count(*) FROM {SCHEMA}.durable_jobs j
                JOIN {SCHEMA}.knowledge_document_versions v
                  ON (j.org_id,j.version_id)=(v.org_id,v.id)
                WHERE (j.org_id,j.id,j.operation_key,v.id,v.document_id)=
                  ('{org}','{late_job}','{late_key}','{late_version}','{late_document}')
                  AND v.publication_state='current' AND j.state='complete'
            """)
                == "1"
            )
        self.p.log(kind="knowledge_workspace_database", scenario=evidence["mode"], **snapshot)
        return snapshot

    def offline(self):
        captures = self.p.evidence.with_name(f"{self.p.evidence.stem}-knowledge")
        admin = StaffClient(self.p.base, self.p.fixture_password, "admin-a")
        other = StaffClient(self.p.base, self.p.fixture_password, "admin-b")
        self.fixture(other, "Orchard Shop B private policy", org="shop-b", publish=True)
        count = int(
            self.sql(
                f"SELECT count(*) FROM {SCHEMA}.knowledge_documents WHERE org_id='{UUID(int=101)}'"
            )
        )
        for number in range(count, 11):
            self.fixture(admin, f"Blue Finch policy fixture {number + 1}")
        self.capture_active(admin, captures)
        result = self.run_browser("offline", captures=captures)
        self.verify_database(result)
        for engine in self.p.env.get("FLOWDESK_QUALIFICATION_BROWSERS", "chromium").split(","):
            self.run_browser("compatibility", engine=engine)


def main():
    from smoke import Project, require, wait_for

    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    output = ROOT / ".artifacts" / f"cp03d-browser-{uuid4().hex[:12]}.jsonl"
    output.parent.mkdir(exist_ok=True)
    project = Project(output)
    print(f"Evidence: {output.name}", flush=True)
    try:
        project.verify_safe_project()
        project.started_cleanup_scope = True
        project.compose("config", "--quiet")
        project.compose("build", timeout=1200)
        project.compose("up", "--no-build", "--wait", "--wait-timeout", "130", timeout=160)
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
        KnowledgeBrowser(project, wait_for, require).offline()
    finally:
        project.cleanup()


if __name__ == "__main__":
    main()
