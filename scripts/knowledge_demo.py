"""Seed a separately provisioned synthetic CP03-D demo over the real staff APIs."""

import argparse
import json
import re
import sys
from uuid import NAMESPACE_URL, UUID, uuid5

from knowledge_b_integration import CORPUS, StaffClient
from semantic_qualification import PROFILE, memory_mib
from smoke import require, wait_for


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin")
    parser.add_argument("--semantic", action="store_true")
    args = parser.parse_args()
    require(re.fullmatch(r"http://127\.0\.0\.1:[0-9]{2,5}", args.origin), "loopback demo origin")
    password = sys.stdin.readline(131).strip()
    require(len(password) >= 15, "synthetic demo password required on stdin")
    client = StaffClient(args.origin, password, "admin-a")
    root = "/orgs/shop-a/knowledge"
    current = client.call("GET", root + "/profile", expected=200)[0]
    corpus = json.loads((CORPUS / "retrieval-corpus-v1.json").read_bytes())["documents"]
    documents = [item for item in corpus if item["id"] in {"tracking", "pickup-a", "pickup-b"}]

    def job(job_id):
        def terminal():
            row = client.call("GET", f"/orgs/shop-a/jobs/{job_id}", expected=200)[0]
            require(row["state"] != "dead", f"synthetic job failed ({row['failure_code']})")
            return row["state"] == "complete"

        wait_for("synthetic demo job complete", terminal, 60)

    for item in documents:
        key = uuid5(NAMESPACE_URL, f"flowdesk:demo:cp03d:{item['id']}")
        # The API requires a v4-formatted idempotency key. Keep a stable demo-specific bit pattern.
        accepted = client.upload(
            UUID(bytes=key.bytes, version=4),
            item["text"].encode(),
            meta={k: item[k] for k in ("title", "scope", "locale", "conflict_key") if item[k]},
        )[0]
        job(accepted["job_id"])
        address = f"{root}/documents/{accepted['document_id']}/versions/{accepted['version_id']}"
        if args.semantic:
            require(memory_mib() >= 1500, "host memory below the semantic indexing safety floor")
            index = client.call(
                "POST", f"{root}/versions/{accepted['version_id']}/reindex", expected=202
            )[0]
            job(index["job_id"])
        if client.call("GET", address, expected=200)[0]["publication_state"] == "unpublished":
            client.call("POST", address + "/publish", expected=204)
    if args.semantic and current["active_profile"] != PROFILE:
        client.call(
            "POST",
            root + "/profile",
            b'{"mode":"semantic"}',
            {"Content-Type": "application/json"},
            expected=204,
        )
    print(f"Seeded {len(documents)} synthetic current policy documents.")


if __name__ == "__main__":
    main()
