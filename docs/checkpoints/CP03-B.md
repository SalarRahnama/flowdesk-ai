# CP03-B · Secure document ingestion, versioning and publication

## Baseline and review

CP03-A is the parent `a30ca4f31cdfce9babe29ab8ae02c23e7a1224e0` with tree `728d287ec8d276b46837de21cf44c9d6541f0c7c` and migration `cp03a_001`. Its parent and advertised main were `2348c6018919c61c0ae570e3de01360c00442dd2`. CP03 remains local.

| Severity | Finding and reproduction at CP03-A | CP03-B correction and regression |
| --- | --- | --- |
| High | The CP03-A `claim_job` and `finish_job` functions checked processing and publication state but lacked an organization or document lifecycle check. Those effects would have been unsafe once withdrawal became reachable. | Share the organization lock with status and membership changes. Recheck document and tenant eligibility at claim and completion. B11 and B16 exercise real authority and worker races. |
| High | CP03-A used a 12-second lease without renewal. A legitimate PDF attempt exceeding twelve seconds would become unable to commit. | Add generation-aware renewal and per-attempt and total bounds. B07 and B08 exercise elapsed leases, process loss, stale owners and database lock waits. |
| Medium | CP03-A's 4 KiB staff HTTP limiter and owner-only TXT fixture had no bounded staff upload path. Its legacy format and paragraph profile had no page trace. | Add a narrowly allowed raw-file protocol, private storage, isolated extraction and separately versioned offsets. B01–B06 exercise the real proxy and durable worker. |

The existing opaque broker identity, durable redispatch, tenant composite references and checksum-first blob boundary carry forward. [CP03-A qualification](CP03-A.md)

## Upload and authority

The paths below are under `/api/v1/orgs/{org}`. All use a current administrator session. Ordinary support agents have no CP03-B management or draft access. The future published-evidence reader needs its own resource policy and projection.

| Capability | Method and path |
| --- | --- |
| `knowledge:read` | `GET /knowledge/documents`, `GET /knowledge/documents/{id}`, `GET /knowledge/documents/{id}/versions`, `GET /knowledge/documents/{id}/versions/{version_id}` |
| `knowledge:inspect` | `GET /knowledge/documents/{id}/versions/{version_id}/chunks` for bounded staged chunk previews |
| `knowledge:upload` | `POST /knowledge/documents`, `POST /knowledge/documents/{id}/versions` |
| `knowledge:publish` | `POST /knowledge/documents/{id}/versions/{version_id}/publish` |
| `knowledge:withdraw` | `DELETE /knowledge/documents/{id}` |
| `knowledge:jobs` | `GET /jobs/{id}` for safe state, attempts, failure class, timing and completion summary |

POST uploads take one raw file body. Send a canonical lowercase UUIDv4 in `Idempotency-Key`, the exact registered MIME in `Content-Type`, and unpadded base64url UTF-8 JSON in `X-Knowledge-Metadata` (maximum 2,048 characters). The pairs are `.txt` with `text/plain`, `.md` with `text/markdown`, and `.pdf` with `application/pdf`. Required fields are `filename`, `title`, `scope` (`shipping`, `returns`, `general`), `locale` and `effective_from`. `effective_until` is optional and exclusive. Convert business-local time using the organization's timezone and send an explicit offset. Canonical times are UTC. Filename is checked display metadata. The server chooses all storage keys. Existing documents retain their title and policy scope when a version is added.

Both proxy and API count actual request bytes. The raw body and file share an exact 10 MiB default limit, with no multipart overhead. The 4 KiB rule for JSON intake remains. Source text requires strict UTF-8 and an allowed extension/MIME pair. PDF must declare PDF and begin with a supported PDF header. That header establishes format screening. Structural, active-content and extraction decisions happen in the isolated parser. Successful acceptance returns 202 and `Location` after the version and job commit. Browser writes require exact configured Origin and session-bound CSRF.

The tenant and actor come from current persisted server identity. The runtime binds tenant context within its database transaction. A restricted function rechecks staff authority behind the organization fence, serializing acceptance and publication with membership changes. Scope is checked again after the body arrives. Collections use UUID keyset pagination with cursors signed against tenant, collection and resource. Version sequence and source order are explicit in the results. Job and preview responses omit internal file paths, bare storage identifiers, vectors and diagnostic internals.

## Replay, quotas and storage

The durable job's organization-scoped operation key has a versioned fingerprint over tenant, actor, purpose, target document, normalized metadata and source SHA-256. With current authority, an equivalent replay returns the original IDs even after the job finishes or the source is withdrawn. Changed metadata or bytes return 409. Multiple different actors cannot take over an existing key. Distinct organizations may independently use the same key. Retain the key for the life of its job/version record. A manual retry route is deferred. Failed jobs stay visible, and replacing source bytes requires a new upload.

The default quota is four active HTTP uploads per service process, two per tenant in the API, four accepted pending or leased jobs per tenant, 64 versions and 64 MiB of referenced source data per tenant. `FLOWDESK_KNOWLEDGE_FILE_BYTES`, `FLOWDESK_KNOWLEDGE_ACTIVE`, `FLOWDESK_KNOWLEDGE_PENDING`, `FLOWDESK_KNOWLEDGE_VERSIONS`, and `FLOWDESK_KNOWLEDGE_STORAGE` control deployment bounds. The tenant lock serializes database quota checks before physical storage and again at acceptance. The API returns 429 with `Retry-After` on capacity denial. The two-thread worker limits modern jobs to one live generation per tenant, and the existing ordered redispatch advances publication slots for waiting jobs. The parser handles one request at a time. This is a bounded local configuration.

`FLOWDESK_KNOWLEDGE_WORKER_THREADS` selects one or two worker threads. `FLOWDESK_KNOWLEDGE_PARSE_CHARS` can lower the one-million-character extraction ceiling. `FLOWDESK_KNOWLEDGE_ATTEMPTS` and `FLOWDESK_KNOWLEDGE_DEADLINE` select the one-to-three-attempt budget and 15-to-300-second acceptance deadline. Each job persists those limits at acceptance. The local smoke project explicitly uses the defaults.

The API uses the existing descriptor-relative no-follow object store. It atomically publishes a no-overwrite object and checks the SHA-256 read-back before inserting the version. The worker volume is read-only. Source references are tenant-prefixed and coupled to the persisted version/job. Staging files are unlinked after normal finalization. Process or transaction failure can leave an orphan. The owner operator reports a bounded window after a 24-hour grace period and excludes current references, taking the exclusive maintenance lock. To clean up, quiesce upload writers, back up the source volume, rerun the report, confirm references under the exclusive lock and remove only the independently confirmed keys. There is no automatic deletion.

## Parser isolation

pypdf 7.2.0 is pinned and locked, with BSD-3-Clause terms and pure Python page-level text extraction. The wheel retains the upstream license alongside FlowDesk's MIT license. PyMuPDF offers layout tooling with AGPL or commercial licensing and native components. pypdf publishes resource-exhaustion advisories and warns about decompression costs. The deployment applies limits outside the library. [pypdf metadata](https://pypi.org/project/pypdf/7.2.0/) · [pypdf releases](https://github.com/py-pdf/pypdf/releases) · [pypdf advisories](https://github.com/py-pdf/pypdf/security/advisories) · [PyMuPDF licensing](https://pymupdf.io/licensing)

The parser runs under UID 10002 in its own PID and `network_mode: none` namespaces. It has a read-only root filesystem, a 32 MiB non-executable temporary filesystem, dropped capabilities, no-new-privileges, no application credentials, no source-volume mount, one CPU, a 256 MiB cgroup memory limit and a 16-process cgroup limit. A private AF_UNIX socket accepts the worker UID and one bounded source frame. The parent starts one parser child with stdin and stdout backed by unnamed temporary files. The child has a 192 MiB address-space limit, a 12-second soft and 14-second hard CPU limit, and 6 MiB file-output limit. The parent enforces a 30-second wall-clock budget, kills and reaps on timeout or socket abandonment, and bounds the result before the worker consumes it. [Docker network isolation](https://docs.docker.com/engine/network/drivers/none/)

- PDF uses strict structure parsing and screens known action, attachment and multimedia features. It rejects encrypted documents, unsupported parser features or optional decoders, documents beyond 100 pages, and documents with no extracted text. It never follows links or executes document actions. Text order follows extraction and can be imperfect in columns and complex layouts. OCR is deferred.
- TXT decodes strict UTF-8 with optional initial UTF-8 BOM removal and CRLF/CR to LF. Remaining prohibited controls are rejected.
- Markdown follows the same UTF-8 policy. ATX headings outside fenced code form sections, with heading ancestry in chunk metadata. Lists, tables, code, inline Markdown, raw HTML and links remain literal text. They are never rendered, executed or fetched. Setext and other non-ATX structures remain text under this revision.

## Chunk and lifecycle invariants

Normalization preserves Unicode code points and converts line endings. PDF page text joins with two LF characters including empty intermediate pages. Chunks record zero-based half-open offsets into that representation and one-based page numbers or a bounded heading path. The parser emits at most one million characters. Each chunk has at most 2,400 code points and 400 estimated tokens, using up to six Unicode word characters or one punctuation mark per estimate. Within long sections the window overlaps by 60 estimates where possible and prefers a blank-line boundary late in the window. Page and Markdown section boundaries take precedence over overlap. The receipt includes a normalized source hash and length. Chunk integrity uses each UTF-8 slice's checksum and a manifest over ordered stored chunk evidence. The `offline-sha256-unit-v1` vectors are finite, unit-norm and fixed at 16 dimensions for technical qualification.

Pending versions are separate from current publication. A worker gets authority for the committed processing intent even if the original uploader's session or role later expires. The tenant and version still need to be eligible. The worker accepts only the persisted job, payload version and source, extends valid modern leases every four seconds, and stops renewing on loss of the attempt. The initial 12-second lease has an 80-second generation ceiling and a five-minute default total deadline. At most three attempts are available. Retryable storage and parser-transport failures observe 2/4-second backoff. Invalid formats, corrupt or missing sources and parser safety limits are terminal. Completion locks and rechecks the generation and lifecycle, then writes all chunks, staged state, completion and receipt atomically. Redis is a wakeup transport.

Publication requires a fresh administrator request, an active organization and document, a staged compatible version with current effective interval, and a persisted receipt verified against saved chunks. A replacement supersedes the former current row in the same transaction. Future or expired versions are rejected and leave the old current policy untouched. Withdrawal permanently removes the logical document from current-policy eligibility and records its actor and timestamp on the document and versions. Workers cannot reverse withdrawal. A withdrawn document is replaced by a new logical document. Historical sources, versions and receipts are retained. The next checkpoint must use document active, version staged and current, the effective interval and tenant policy for retrieval and citation revalidation.

## Database revision

`cp03b_001` extends the existing four knowledge/job entities in place and retains sixteen total. The modern job binds an immutable request fingerprint. Version rows add source metadata, actor/timestamp transitions and chunking revision. Chunks add one-based page metadata and constrained vector norms to the existing vector dimension and relational constraints. The separate `flowdesk_knowledge_http` non-login definer role exposes scoped functions to the HTTP runtime. Worker and scheduler logins remain execute-only at their respective boundaries. Function search paths are fixed and PUBLIC execution is denied. Empty disposable downgrade reinstalls the historical definitions. Populated knowledge downgrade is refused. Recovery for populated production data requires a compatible verified database and source-volume restore.

## Local verification

Run the pinned toolchain and owned smoke project from the repository root.

```powershell
pwsh -NoProfile -File scripts/setup.ps1
$env:FLOWDESK_QUALIFICATION_BROWSERS = 'chromium,firefox,webkit'
pwsh -NoProfile -File scripts/check.ps1 -Smoke
```

`scripts/smoke.py` records synthetic experiment IDs, committed states, timings and cleanup in ignored JSONL evidence. CI uses the same smoke entry point. Hosted CP03 CI, Mermaid rendering, semantic search quality, citation invalidation, OCR, production-scale load, malware scanning and external services are outside this evidence.

Existing API readiness covers PostgreSQL and Redis. The parser has its own Compose health check. A parser transport outage appears as a bounded retry or terminal failure in the knowledge job record.

The first full local run passed B01–B05 and stopped at B06 when a single oversized write reached the kernel file limit with a successful child exit. The supervisor now rejects a result that reaches the boundary. The revised probe confirmed that the next write failed at 6,291,456 bytes. A separate disposable run passed B01–B18 and the rollback, expiry, broker acknowledgement loss, suspended tenant and missing-source subcases.

The final clean-build stack used two worker threads and one parser child at a time on a Ryzen 7 6800H with 15.25 GiB installed RAM. These measurements represent one sample per fixture. Queue and commit times use persisted PostgreSQL timestamps. Parser timings include starting the isolated child.

| Fixture | Source bytes | HTTP acceptance | Queue delay | Parsing | Chunking and embedding | Acceptance to committed output |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| TXT | 245 | 31 ms | 294 ms | 308 ms | <1 ms | 641 ms |
| PDF | 1,039 | 63 ms | 1,191 ms | 405 ms | <1 ms | 1,629 ms |
| Markdown | 401 | 31 ms | 167 ms | 305 ms | <1 ms | 505 ms |

After the three samples, Docker reported 94.15 MiB for the API, 53.89 MiB for the worker and 16.89 MiB for the parser against its 256 MiB cgroup limit. These were spot measurements. The harmless wall-time probe terminated at 307 ms with exit -9 under a shortened budget. Oversized memory and output probes exited 1.

The final `scripts/check.ps1 -Smoke` run exited 0 after a 51.3-second no-cache Compose build. Evidence is in the ignored local journal `smoke-7568c09f026a.jsonl`, with synthetic resource IDs, states, receipts, timestamps and scoped cleanup. The focused run was `cp03b-focused-1353197c826b.jsonl`. The earlier B06 failure remains in `smoke-d1c59f86e0c7.jsonl`.

| Verification | Observed result |
| --- | --- |
| Pinned setup, Ruff, frontend lint and type checks, production build | Exit 0 |
| Backend, contract regressions, support formatting and size | 58 pytest, 10 OpenAPI and five frontend tests passed. Real schema equality passed. All 28 prior operation IDs remain, with ten additions. |
| Fresh, populated and repeated migration | Sixteen entities retained. Twelve CP02 entities and four populated CP03-A knowledge/job entities preserved. Disposable downgrade and populated downgrade refusal passed. Expected readiness loss and recovery observed. |
| Authorization and PostgreSQL boundary | Four knowledge tables use FORCE RLS. Four foreign references, eight runtime privilege attempts and eighteen worker/scheduler privilege attempts were denied. Role, PUBLIC ACL and reused-connection checks passed. |
| B01–B06 | Real staged TXT, PDF and Markdown receipts, byte ceilings, safe format outcomes, and parser isolation. |
| B07–B12 | Lease renewal after 12 seconds, stale fencing, changed-input rejection, genuine broker redelivery, concurrent replay and authority lock waits. Shop B completed on its first attempt before three of Shop A's four queued jobs finished. |
| B13–B18 | Immutable replacement, checked publication, withdrawal races, scoped job status and preserved references after storage failures. |
| Inherited runtime suites | Seven CP01 worker experiments, Redis reconnect, PostgreSQL and Redis outage recovery, pgvector, 14 identity tests, 13 support DB tests, 16 support HTTP tests, Chromium/Firefox/WebKit and J01–J15 passed. |
| Workflow and repository checks | Actionlint, PowerShell and Bash syntax checks, Markdown link and diagram structure checks, Git integrity and whitespace review passed. Official Mermaid rendering and hosted CI were not run. |

During qualification the verified CP02 demonstration containers were paused for Windows memory pressure. Their existing PostgreSQL and Redis volumes were preserved. The disposable qualification project removed only its owned test resources.
