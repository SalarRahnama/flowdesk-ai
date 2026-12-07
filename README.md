# FlowDesk AI

FlowDesk AI is a multi-tenant support operations workspace for ecommerce teams. Staff can triage tickets, record local replies and internal notes, and review customer, order, and fulfillment records.

**CP02 support workspace.** The inbox, customer directory, order details, read-only team roster, and public support form use real API operations and synthetic demo data. Public requests record unverified claims. Staff replies are recorded locally. [Workspace](docs/checkpoints/CP02-D.md) · [Qualification](docs/checkpoints/CP02-E.md)

**CP03-B knowledge ingestion.** Administrators can upload private PDF, UTF-8 TXT, and Markdown versions, inspect staged chunks and job status, and explicitly publish or withdraw policies. Parsing runs in a network-isolated Linux container. The deterministic vector profile supports lifecycle qualification. [Ingestion and qualification](docs/checkpoints/CP03-B.md)

**CP03-C knowledge retrieval.** Staff can retrieve published policy evidence and revalidate citations. The default stack runs without model weights. A separate local CPU profile supports English and Persian semantic evaluation. [Retrieval checkpoint](docs/checkpoints/CP03-C.md)

**CP03-D knowledge workspace.** Administrators manage policy versions, monitor ingestion and indexing, and explicitly publish or withdraw sources. Staff with support access search published policies and check citations from the same workspace. [Routes, verification, and synthetic demo](docs/checkpoints/CP03-D.md)

**CP03-E knowledge qualification.** Review the tested security boundaries, frozen multilingual retrieval evaluation and known limitations. [Qualification record](docs/checkpoints/CP03-E.md)

## Try the isolated workspace

On Windows with the Docker Linux engine available, start the dedicated synthetic demo. It prints the actual loopback URLs and preserves its own volumes across stops. Sign in as `shared@flowdesk.test` to compare Shop A’s administrator workspace with Shop B’s support workspace. `admin-a@flowdesk.test`, `agent-a@flowdesk.test`, `admin-b@flowdesk.test`, and `agent-b@flowdesk.test` are also available. Intake is enabled only for Shop A.

```powershell
pwsh -NoProfile -File scripts/demo.ps1
pwsh -NoProfile -File scripts/demo.ps1 -Action ShowPassword
pwsh -NoProfile -File scripts/demo.ps1 -Action Status
pwsh -NoProfile -File scripts/demo.ps1 -Action Stop
```

`ShowPassword` prints the synthetic password in your local terminal. Keep it out of screenshots and reports. The demo credentials are encrypted to your Windows account and stored under the ignored `.artifacts` directory.

## Run locally

Use PowerShell 7, Git, and Docker Desktop with its Linux engine and Compose plugin. The setup script provisions and verifies the pinned Windows x64 toolchain and installs from the existing dependency locks. It creates an ignored `.env` with separate random development passwords if none exists.

```powershell
pwsh -NoProfile -File scripts/setup.ps1
$flowdesk = @('-p','flowdesk-cp01','-f','infra/docker/compose.yaml','--env-file','.env')
docker info --format 'engine={{.ServerVersion}} os={{.OSType}}'
Get-NetTCPConnection -State Listen | Where-Object LocalPort -eq 3000
docker compose @flowdesk config --quiet
docker compose @flowdesk build
docker compose @flowdesk up --no-build --wait --wait-timeout 180
docker compose @flowdesk ps --all
Invoke-RestMethod http://127.0.0.1:3000/api/health/live
Invoke-RestMethod http://127.0.0.1:3000/api/health/ready
```

Open [staff sign-in](http://127.0.0.1:3000/staff) or the [local status page](http://127.0.0.1:3000/). The web service is the only host binding. FastAPI checks the restricted PostgreSQL connection, required migration head, vector bootstrap, and Redis. Liveness stays available during dependency loss, and readiness reflects the outage.

To seed synthetic identities, run `docker compose @flowdesk run --rm --no-deps migrate python -m flowdesk.staff_operator seed` and enter a development-only password at the protected prompt. Sign in with `shared@flowdesk.test` to see different roles in the two seeded organizations. [Identity setup and qualification](docs/checkpoints/CP02-A.md)

After seeding identities, run `docker compose @flowdesk run --rm --no-deps migrate python -m flowdesk.support_fixtures seed` to add fictional support and commerce records. A repeated seed preserves existing data and reports conflicts on modified fixture records. [Data setup and qualification](docs/checkpoints/CP02-B.md)

Public intake starts disabled for each organization. To enable it for the fictional Shop A, run `docker compose @flowdesk run --rm --no-deps migrate python -m flowdesk.staff_operator intake shop-a enable`. Use `disable` to close intake, including replays. [Support API contracts and qualification](docs/checkpoints/CP02-C.md)

If port 3000 is occupied, set `FLOWDESK_WEB_HOST_PORT` in the ignored `.env` to an available loopback port and use it in the URLs. The Compose stack uses its own private PostgreSQL service, so an existing host listener on 5432 can stay in place. If Docker reports a missing Linux-engine pipe, wait for Docker Desktop to report ready and repeat `docker info`. If an existing development volume rejects its password, check the original local configuration and inspect the bootstrap logs before changing the volume.

Stop the development stack while preserving its volumes.

```powershell
docker compose -p flowdesk-cp01 -f infra/docker/compose.yaml --env-file .env down
```

## Check and qualify

```powershell
pwsh -NoProfile -File scripts/check.ps1
pwsh -NoProfile -File scripts/check.ps1 -Smoke
```

Both commands run the OpenAPI regressions and compare a fresh FastAPI schema with the checked-in TypeScript contract. The verifier removes its temporary schema file. For manual checks and regeneration, pass an absolute path to a current UTF-8 schema file to `pnpm --dir apps/web contract:check "<schema.json>"` or `pnpm --dir apps/web contract:write "<schema.json>"` using the pinned pnpm executable.

The second command additionally builds an isolated Compose project and checks migrations, staff authentication, tenant isolation, support constraints and ticket history, database and broker connectivity, worker recovery, dependency outages, the browser workspace and its final PostgreSQL effects. It also checks durable TXT ingestion, lease recovery, fencing and job receipts. Use local Chrome or Edge, or set `FLOWDESK_BROWSER_PATH` to its executable. Each smoke run records sanitized JSON Lines and browser screenshots under `.artifacts` and cleans up its own project.

- [Documentation index](docs/index.md)
- [Product requirements](docs/product-requirements.md) and [MVP scope](docs/mvp-scope.md)
- [System architecture](docs/architecture.md) and [decision records](docs/decisions/index.md)
- [CP00 review](docs/checkpoints/CP00.md), [qualification](docs/checkpoints/CP00-Q.md), and [CP01 infrastructure proposal](docs/checkpoints/CP01-plan.md)
- [CP01 implementation and verification evidence](docs/checkpoints/CP01.md)
- [Contributing](CONTRIBUTING.md) and [license](LICENSE)

Developed by Salar Rahnama.
