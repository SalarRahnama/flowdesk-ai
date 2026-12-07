"""Model-free qualification of exact tenant-scoped retrieval over the live proxy."""

import hashlib
import json
import math
from uuid import UUID, uuid4

from knowledge_b_integration import StaffClient
from knowledge_integration import ROOT, SCHEMA, KnowledgeExperiments

OFFLINE = "offline-sha256-unit-v1"


def coordinates(text):
    raw = hashlib.sha256(text.encode()).digest()
    coords = [int.from_bytes(raw[i : i + 2], "big") - 32767.5 for i in range(0, 32, 2)]
    return [x / math.hypot(*coords) for x in coords]


class RetrievalSmoke(KnowledgeExperiments):
    def run(self):
        org = "shop-a"
        agent = StaffClient(self.p.base, self.p.fixture_password, "agent-a")
        admin = StaffClient(self.p.base, self.p.fixture_password, "admin-a")
        other = StaffClient(self.p.base, self.p.fixture_password, "admin-b")
        query = "How long is my fictional delivery held?"
        expected = coordinates(query)
        base = "Synthetic policy about retaining a package at the delivery desk. " * 5
        text, similarity = "", 0
        for i in range(256):
            candidate = base + str(i)
            score = sum(a * b for a, b in zip(expected, coordinates(candidate), strict=True))
            if 0.4 < score < 0.85:
                text, similarity = candidate, score
                break
        assert text

        def create(client, organization, source, locale, publish=True, group=None):
            meta = {"title": "Synthetic retrieval policy", "locale": locale}
            if group:
                meta["conflict_key"] = group
            item = client.upload(
                uuid4(),
                source.encode(),
                org=organization,
                meta=meta,
            )[0]
            self.reaches(item["job_id"], lambda row: row["state"] == "complete", "fixture staged")
            suffix = f"/orgs/{organization}/knowledge/documents/{item['document_id']}"
            if publish:
                client.call("POST", f"{suffix}/versions/{item['version_id']}/publish", expected=204)
            return item, suffix

        pair = [create(admin, org, text, "en-GB") for _ in range(2)]
        foreign, _ = create(other, "shop-b", query, "en-GB")
        staged, _ = create(admin, org, query, "en-GB", publish=False)
        create(admin, org, query, "en-CA")
        path = "/orgs/shop-a/knowledge"
        data = {"query": query, "scope": "shipping", "locale": "en-GB"}

        def submit(client, endpoint, payload, expected=200):
            return client.call(
                "POST",
                path + endpoint,
                json.dumps(payload).encode(),
                {"Content-Type": "application/json"},
                expected=expected,
            )[0]

        stage_path = f"{path}/documents/{staged['document_id']}/versions/{staged['version_id']}"
        projection = admin.call("GET", stage_path, expected=200)[0]
        assert projection["ingest_job_id"] == staged["job_id"]
        assert projection["semantic_index_ready"] is False
        assert "blob_key" not in projection
        for endpoint in (
            stage_path,
            stage_path + "/chunks",
            f"/orgs/shop-a/jobs/{staged['job_id']}",
        ):
            agent.call("GET", endpoint, expected=403)
        foreign_path = stage_path.replace(staged["document_id"], foreign["document_id"]).replace(
            staged["version_id"], foreign["version_id"]
        )
        admin.call("GET", foreign_path, expected=404)
        self.p.log(
            kind="knowledge_workspace_projections",
            exit_code=0,
            admin_metadata=True,
            staged_agent_denied=True,
            foreign_admin_denied=True,
            no_storage_key=True,
        )

        found = submit(agent, "/retrievals", data)
        assert found["status"] == "evidence" and found["profile"] == OFFLINE
        ids = [row["evidence_id"] for row in found["citations"]]
        assert len(ids) == 2 and ids == sorted(ids)
        assert {row["version_id"] for row in found["citations"]} == {
            v["version_id"] for v, _ in pair
        }
        assert all(abs(row["similarity"] - similarity) < 1e-6 for row in found["citations"])
        assert not {foreign["version_id"], staged["version_id"]} & {
            row["version_id"] for row in found["citations"]
        }
        assert submit(agent, "/retrievals", data | {"limit": 1})["count"] == 1
        assert (
            submit(agent, "/retrievals", data | {"budget_tokens": 32})["status"]
            == "budget_exhausted"
        )
        for changed in ({"scope": "returns"}, {"locale": "en-AU"}):
            assert submit(agent, "/retrievals", data | changed)["status"] == "no_eligible_policy"

        # Use exact offline matches with an isolated locale to verify that a shared
        # group cannot pull a foreign, staged or different-locale source into a warning.
        conflict_scope = data | {"locale": "en-NZ"}
        first, _ = create(admin, org, query, "en-NZ", group="synthetic-pickup")
        create(other, "shop-b", query, "en-NZ", group="synthetic-pickup")
        create(admin, org, query, "en", group="synthetic-pickup")
        create(admin, org, query, "en-NZ", publish=False, group="synthetic-pickup")
        isolated = submit(agent, "/retrievals", conflict_scope)
        assert isolated["status"] == "evidence"
        assert [ref["version_id"] for ref in isolated["citations"]] == [first["version_id"]]
        second, second_path = create(admin, org, query, "en-NZ", group="synthetic-pickup")
        compared = submit(agent, "/retrievals", conflict_scope)
        assert compared["status"] == "conflict"
        assert {ref["version_id"] for ref in compared["citations"]} == {
            first["version_id"],
            second["version_id"],
        }
        assert submit(agent, "/retrievals", conflict_scope | {"limit": 1})["status"] == "evidence"
        admin.call("DELETE", second_path, expected=204)
        assert submit(agent, "/retrievals", conflict_scope)["status"] == "evidence"
        self.p.log(
            kind="conflict_applicability",
            foreign_excluded=True,
            staged_excluded=True,
            locale_excluded=True,
            withdrawn_excluded=True,
            visible_pair_required=True,
            exit_code=0,
        )
        source = found["citations"][0]
        proof = {
            f: source[f]
            for f in ("scope", "locale", "profile", "version_id", "evidence_id", "checksum")
        }
        resolved = submit(agent, "/citations/resolve", proof)
        assert resolved["excerpt"] == text and resolved["source_end"] == len(text)
        submit(agent, "/citations/resolve", proof | {"checksum": "0" * 64}, 404)
        source_code = (ROOT / "scripts/knowledge_lock_probe.py").read_text(encoding="utf-8")
        proof_headers = {
            "Origin": self.p.base,
            "X-CSRF-Token": agent.csrf,
            "Cookie": "; ".join(f"{key}={value}" for key, value in agent.cookies.items()),
        }
        race = json.loads(
            self.p.compose(
                "run",
                "--rm",
                "--no-deps",
                "-T",
                "migrate",
                "python",
                "-c",
                source_code,
                "citation",
                input_text=json.dumps([proof_headers, proof]),
            )
        )
        assert race == {"actual_advisory_wait": True, "status": 403}
        withdraw = next(
            suffix for item, suffix in pair if item["version_id"] == source["version_id"]
        )
        admin.call("DELETE", withdraw, expected=204)
        submit(agent, "/citations/resolve", proof, 404)
        submit(other, "/retrievals", data, 404)
        submit(agent, "/profile", {"mode": "semantic"}, 403)
        submit(admin, "/profile", {"mode": "semantic"}, 409)
        member = UUID(int=302)
        self.sql(
            "UPDATE flowdesk_identity_data.organization_memberships SET support_enabled=false "
            f"WHERE org_id='{UUID(int=101)}' AND id='{member}'"
        )
        try:
            submit(agent, "/retrievals", data, 403)
        finally:
            self.sql(
                "UPDATE flowdesk_identity_data.organization_memberships SET support_enabled=true "
                f"WHERE org_id='{UUID(int=101)}' AND id='{member}'"
            )
        plan = self.sql(f"""BEGIN;
          SELECT set_config('flowdesk.org_id','{UUID(int=101)}',true);
          EXPLAIN (COSTS OFF) SELECT evidence_id FROM {SCHEMA}.eligible_evidence(
             '{UUID(int=101)}','{OFFLINE}','shipping','en-GB',clock_timestamp()) e
          ORDER BY e.offline_vector OPERATOR(extensions.<=>)
             '{json.dumps(expected)}'::extensions.vector,evidence_id LIMIT 8;
          ROLLBACK;""")
        assert "Sort" in plan and "Limit" in plan
        self.p.log(
            kind="retrieval_offline",
            experiments=["C09", "C10", "C11", "C12", "C13", "C14", "C15"],
            exact_similarity=similarity,
            returned=ids,
            foreign_excluded=True,
            staged_excluded=True,
            source_revalidated=True,
            authority_race=race,
            retained_plan=plan,
            exit_code=0,
        )
