# CP03-A · Durable jobs and knowledge ingestion

The local checkpoint starts at integrated CP02 commit `2348c6018919c61c0ae570e3de01360c00442dd2` and tree `ab20c10144e1216811c7931640b2f6f1316e8771`. Its parents include qualified CP02-E `4f0ff7baacb655050bf86e15bde4d31deb9d714f`. CP02 PR and post-merge runs passed on their respective commits. [CP02 merge](https://github.com/stupidtallguy/flowdesk-ai/pull/3) · [PR qualification](https://github.com/stupidtallguy/flowdesk-ai/actions/runs/47525518977) · [Post-merge qualification](https://github.com/stupidtallguy/flowdesk-ai/actions/runs/47526408696)

## Database and access

Revision `cp03a_001` follows `cp02e_001` and creates four entities in `flowdesk_knowledge`. Documents carry uploader, title, policy scope and status. Versions carry the immutable source key, byte size, checksum and format, parser/profile, locale and effective interval. Chunks link to an exact version and record stable normalized-text offsets, the document heading, content, SHA-256 and a fixed vector. Jobs carry a globally unique notification ID and tenant-local operation key, concrete version, typed handler version, state, schedule, budget, lease and receipt. The four physical tables use composite primary keys, direct organization references, restrictive parent references and FORCE RLS.

| Database role | Authority |
| --- | --- |
| Schema owner via migration/operator credentials | Manage the schema and run authorized local synthetic commands. Acceptance checks the supplied uploader is an active administrator for that organization. |
| Staff runtime | No direct knowledge data, job tables or job functions. Tenant RLS predicates are installed for later scoped grants. |
| Scheduler login | Execute `publish_due()`. The function owner can read scheduling columns and update publication slots. Expired budget handling uses a restricted terminal transition. |
| Worker login | Execute claim, fail and finish. The function owner uses the committed job's tenant for version access and chunk insertion. |
| Non-login function owners | Fixed search paths and qualified object names, explicit ACLs, revoked PUBLIC defaults and zero BYPASSRLS authority. Runtime logins cannot assume these roles. |

Operator credentials remain with the migration service. One worker process holds two restricted database credentials for the two interfaces. Its source mount is read-only. Staff web and API processes have no source mount. The implementation assumes trusted worker code within that credential and volume boundary.

## Source storage and acceptance

The storage interface returns an opaque key and verified SHA-256 for bounded tenant input. The Linux adapter opens each root path component without following links and uses descriptor-relative access, a 0600 staging file, fsync, atomic no-overwrite finalization and a read-back checksum. Server-generated keys include a tenant UUID prefix and independent opaque suffix. Filenames and titles carry no path authority.

Acceptance takes an operation lock and holds a shared storage maintenance lock from blob creation through database commit. It writes the document, version and job together after checksum verification. Identical replay returns the original IDs. Conflicting metadata or changed source under that key is rejected. Redis can be down at acceptance. The initial text bytes must fit 1–65,536 bytes. The worker classifies invalid UTF-8 and empty normalized text.

The operator's `orphans` command takes the exclusive maintenance lock, examines at most 512 directory entries, and reports correctly named regular objects at least 24 hours old that lack live version references. It reports candidates without deletion. A controlled cleanup must quiesce imports or hold the same exclusive lock through a fresh live-reference check and physical removal. Retain the file after any read or database failure. A larger inventory needs a separately designed paginated maintenance procedure.

## Delivery, leases and completion

The job row also serves as the transactional outbox. The managed Dramatiq worker lifecycle starts one dispatch loop per worker process and stops it during shutdown. Every two seconds the loop calls PostgreSQL to lock up to 16 due or expired rows with `FOR UPDATE SKIP LOCKED`. The update reserves a four-second publication interval before enqueuing opaque job UUIDs. An interrupted or ambiguous publication can be revisited. The worker derives its tenant, version, source key and profile from the persisted claim. [PostgreSQL locking](https://www.postgresql.org/docs/17/sql-select.html) · [Dramatiq delivery and retries](https://dramatiq.io/guide.html)

Claims use a 12-second lease, short database transactions and a five-minute deadline. There are at most three attempts. The worker holds no database lock during parsing and embedding. This bounded TXT path uses a fresh generation on recovery. It uses no lease renewal. Completion requires the live generation and database clock at dispatch and checks the deadline again after writing output. Failure takes the same ownership checks. Temporary source failures use database due times of two seconds and four seconds. A process or dependency interruption leaves its lease for expiry. Invalid encoding or incompatible profile goes dead immediately. Deadline and budget exhaustion are durable failures. Dramatiq business retries are disabled on the knowledge actor.

Completion performs chunk insertion, stages the version, and writes the complete job and receipt in one transaction. The receipt includes job and version IDs, generation, profile, source checksum, chunk count and a digest over the stored chunk checksums, offsets and vectors. A repeat notification of terminal work creates no additional effect. The worker scopes processing to accepted internal staging work and publication retains its own authorization gate.

## Deterministic TXT

`txt-lf-v1` decodes strict UTF-8, folds CRLF and CR to LF, and splits blank-line paragraphs into slices of at most 512 Unicode code points. Offsets refer to that normalized text. The first nonempty bounded line provides a heading reference. This step preserves Unicode content, including its original normalization form.

`offline-sha256-unit-v1` identifies provider `offline`, algorithm `sha256_u16_centered`, revision 1, with 16 dimensions, unit L2 normalization and a candidate cosine metric. It hashes the exact chunk text as UTF-8 and maps the hash to centered numeric coordinates. The adapter verifies shape and finiteness before PostgreSQL storage. This establishes embedding mechanics. A new profile requires an explicit migration or staged representation before any retrieval switch. [pgvector](https://github.com/pgvector/pgvector)

## Reproduce

Run the pinned setup to provision distinct ignored development credentials. Use the existing isolated harness with Chromium and the two additional Playwright engines installed.

~~~powershell
pwsh -NoProfile -File scripts/setup.ps1
$env:PATH = (Resolve-Path .toolchain/node-v24.23.0-win-x64).Path + ';' + $env:PATH
.toolchain/pnpm.exe --dir apps/web exec playwright-core install firefox webkit
$env:FLOWDESK_QUALIFICATION_BROWSERS = 'chromium,firefox,webkit'
pwsh -NoProfile -File scripts/check.ps1 -Smoke
~~~

For an already provisioned synthetic development project with staff fixtures, this example supplies fictional content.

~~~powershell
$flowdesk = @('-p','flowdesk-cp01','-f','infra/docker/compose.yaml','--env-file','.env')
$operation = [guid]::NewGuid().ToString()
$text = "Shipping guide`n`nFictional orders ship in three days."
$accepted = $text | docker compose @flowdesk run --rm --no-deps -T migrate python -m flowdesk.knowledge_operator accept shop-a 00000000-0000-0000-0000-00000000012d $operation 'Synthetic shipping' --scope shipping | ConvertFrom-Json
docker compose @flowdesk run --rm --no-deps -T migrate python -m flowdesk.knowledge_operator inspect shop-a $accepted.job_id
~~~

The harness owns its disposable Compose project. Fault controls require its isolated test namespace and test auth mode. The `knowledge_experiment` records identify the exact jobs, persisted transitions, receipt digests and process outcomes. Hosted CP03 CI requires separate publication authorization.

## Local qualification evidence

The pinned Windows verifier and its isolated Linux Compose suite exited 0. The no-cache build took 54.782 seconds. PostgreSQL verified the 16-entity catalog, four new FORCE RLS tables, four independent composite-reference denials, seven staff runtime denials and 18 scheduler/worker denials. Tests used two overlapping tenant fixtures, a forged broker tenant hint, successful claim with a prior foreign binding, rollback, actual server cancellation, symlink rejection and an orphan/live-reference comparison. The only data changed by the temporary grants and file faults belonged to the disposable project.

The test chain exercised exact CP01 bootstrap, fresh and repeated upgrades, inherited populated upgrades, downgrade to CP02-E and re-upgrade of all 12 populated CP02 entities with equal row snapshots, and refusal to downgrade populated CP03-A. It retained the database container and verified pgvector. CP02 browser tests passed with Chromium 158.0.8127.108, Firefox 159.0 and WebKit 27.2.

| Experiment | Observation | Attempts, final generation |
| --- | --- | --- |
| J01 | Three chunks, expected source offsets and vector dimension 16, staged unpublished version and matching durable receipt. | 1, 1 |
| J02 | Forced SQLSTATE 22012 rolled back document, version and job. | 0, none |
| J03 | Producer exited 47 after commit. Sweeper completed the job without manual enqueue. | 1, 1 |
| J04 | Three real notifications preserved one logical effect and the original receipt. | 1, 1 |
| J05 | Two executor threads contended. Only one held an active claim. | 1, 1 |
| J06 | Worker exited 137 after claim. The job completed after restart and lease expiry. | 2, 2 |
| J07 | Generation 2 took over. The late generation-1 completion left zero effects. | 2, 2 |
| J08 | The retry completed after the PostgreSQL due time. | 2, 2 |
| J09 | Invalid UTF-8 produced a durable dead receipt and zero chunks. | 1, 1 |
| J10 | Repeated temporary failure exhausted the budget. Redelivery preserved the dead result. | 3, 3 |
| J11 | A job committed during Redis downtime and completed after Redis returned. | 1, 1 |
| J12 | The final transaction rolled back before commit. No chunks, staged version or receipt survived that attempt. | 2, 2 |
| J13 | Worker exited 137 after commit. The same Redis message was redelivered and the receipt remained identical. | 1, 1 |
| J14 | Graceful stop exited 0. Work unfinished at shutdown recovered on the next generation. | 2, 2 |
| J15 | A substituted private fixture produced a durable source-integrity failure with zero chunks. | 1, 1 |

31 backend pytest cases, 10 OpenAPI cases, five money/request-size cases, 14 identity tests, 13 support database tests, 16 support HTTP tests and all 10 workspace browser groups passed. The seven CP01 worker experiments, Redis reconnect, PostgreSQL and Redis outage recovery, frozen dependency checks, live OpenAPI equality, Ruff, frontend lint/type/build, Actionlint, shell syntax and Markdown links passed. The ERD received structural review. Official Mermaid rendering and hosted CP03 CI were unavailable or outside this local verification, respectively.

Two initial database probes exposed a driver parsing error for the composite variable declaration and an authorization error for setting a custom parameter at function creation. The migration now declares the table composite type directly and restores tenant context explicitly inside the functions. The complete verifier passed after those corrections.

## Engineering learning

- **Transactional outbox and business truth.** The PostgreSQL commit both accepts the intent and leaves a row for redispatch. Redis conveys wake-ups. A broker acknowledgement proves transport progress.
- **At-least-once delivery and idempotent effects.** Multiple notifications can reach the same job. The persisted state and stable logical key prevent duplicate business acceptance and completion.
- **Lease ownership and fencing.** A lease names one bounded attempt. Its generation is a fencing token that PostgreSQL checks at the write boundary. A late generation can finish computation and lose the right to commit.
- **Durable retries and poison jobs.** PostgreSQL stores the next due time and terminal reason. A permanent failure remains visible as a dead job even if Redis discards a dead letter.
- **Atomic completion.** Chunks, staged version and receipt share one database transaction. A lost acknowledgement after commit leaves the original result available on the next delivery.
- **Source immutability and deterministic profiles.** The private key, checksum and parser/profile identify the staged evidence. Every worker reads the same version and verifies the stored bytes. Reproducible vectors exercise these mechanics independently of relevance.

Local Compose storage and PostgreSQL are required. Production disaster recovery, automatically applying orphan deletion, large-file parsing, document authorization and publication, retrieval, model use, and independent source review have separate gates.
