# CP01 implementation proposal

**Proposed. Separate owner authorization required.** A clean checkout should build and run five long-lived services with reproducible dependencies and real health, queue and persistence evidence. The scope excludes business schema, auth, inbox, LangGraph, durable domain jobs, provider credentials and integrations.

## Reviewable milestones

1. **Scaffold and lock.** Add `apps/api/pyproject.toml`, `uv.lock`, `.python-version`, source and infrastructure tests. Use a one-shot extension and role bootstrap. Introduce domain migrations in CP02. Add `apps/web` App Router, a minimal API status view, strict TypeScript, lint configuration, an exact `packageManager`, and its single lockfile in `apps/web`. Generate the minimal API type smoke in that app. Add extensions such as UI components, shared packages, and evaluation tooling when their first consumer needs them.
2. **Wire services.** Add Dockerfiles, an `infra/docker/compose.yaml` and a sanitized env example. API has basic routes and validated config. Worker uses the same backend image and a bounded Dramatiq/Redis probe with round-trip evidence. Build a minimal Next.js view. Initialize PostgreSQL and vector support with a privileged one-shot step. Record dependency versions and licenses.
3. **Prove the slice.** Add local smoke commands/procedures and GitHub Actions for frozen installs, lint, formatting checks, type checking, build, and Compose. Capture success, degradation and restart evidence. Keep infrastructure changes within the FlowDesk Compose project.

## Service layout and startup

| Service | Internal port and health | Host access |
| --- | --- | --- |
| `db` PostgreSQL with pgvector | 5432, `pg_isready`, runtime roles and extension probed separately | Private by default. Optionally publish `127.0.0.1:55432` after rechecking |
| `redis` | 6379, authenticated PING where configured | Private |
| `bootstrap` | One-shot extension/role/bootstrap or migration command after database healthy | None |
| `api` | 8000, `GET /health/live` and `GET /health/ready` | Private. Same-origin access through the web service. Inspect container-local endpoints for diagnostics |
| `worker` | No inbound port. A freshness probe and bounded job round-trip for true activity | None |
| `web` | 3000, loads the app shell and proxies API calls to the internal API URL | `127.0.0.1:3000` |

Start DB and Redis and wait for their health checks. Bootstrap the extension and restricted runtime roles, then start API and worker. Web can start once API is up and shall display dependency degradation. Use Compose health and one-shot completion dependencies for startup. Runtime checks remain independent of startup ordering.

Liveness returns 200 when the API process can handle an HTTP request, without probing dependencies. Readiness returns 200 only after a short runtime-role database query proves schema bootstrap/extension availability and the broker answers PING. Bound the total probe to a proposed two seconds and return a minimal 503 on timeout or failure. Worker health requires a fresh process heartbeat and usable broker connection. The separate job round trip proves consumption. The Next.js status view calls the private API through a narrow same-origin route and reflects API status, including 503 during outages. Only web publishes to loopback by default. A direct API or Redis binding adds no acceptance evidence.

Use explicit Compose projects `flowdesk-cp01` for a dedicated local dev instance and `flowdesk-cp01-<run-id>` for isolated smoke/CI runs. Use project-owned default networks, named volumes without global names, and a unique broker namespace and smoke ID. Check that the selected project is dedicated before lifecycle commands. Test teardown affects only resources labeled for that test project. Retain normal dev volumes. No Docker-wide reset, prune or shared host database use.

## Configuration inventory

| Variables | Meaning and handling |
| --- | --- |
| `FLOWDESK_ENV`, `FLOWDESK_LOG_LEVEL` | Validated enum and structured log verbosity. Use development or test in CP01. |
| `FLOWDESK_DATABASE_URL`, `FLOWDESK_MIGRATION_DATABASE_URL` | Runtime and narrowly provisioned owner DSNs. Secret, validated, never printed. Separate roles. |
| `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | Container initialization settings. Keep the bootstrap password local. |
| `FLOWDESK_REDIS_URL` | Broker DSN, private where deployed, secret if authentication configured. |
| `FLOWDESK_QUEUE_NAME`, `FLOWDESK_READY_TIMEOUT_SECONDS` | Bounded dev queue and dependency readiness limits. |
| `FLOWDESK_API_INTERNAL_URL`, `FLOWDESK_PUBLIC_ORIGIN` | Server-side web proxy target and approved browser origin. No credentials in public variables. |
| `FLOWDESK_WEB_HOST_PORT`, `FLOWDESK_DB_HOST_PORT` | Web loopback publication and optional private-development DB override on loopback. CI uses an isolated host port or container-internal checks. |

Use the [proposed pins](../development-environment.md#toolchain-for-cp01) for the initial lock review. Pin reviewed Linux image digests and the local tool versions, build from frozen locks, and record the versions and selected platform. ESLint, TypeScript and Next build validate the frontend. Ruff lint/format and pytest validate the backend. Compare the minimal OpenAPI/type generation output. CI has backend and frontend checks plus a Linux Compose integration job with minimal repository permissions and redacted failure evidence. Playwright business flows start in CP02.

## Proposed Windows smoke procedure

Run only in authorized CP01 after creating files and scripts. Verify the pinned Node and pnpm executables by explicit path or a documented project-local invocation. Supply local development values in an ignored file. Container health and host HTTP checks below target the dedicated FlowDesk project.

```powershell
Set-Location -LiteralPath 'E:\FlowDesk'
docker context show
docker info --format 'engine={{.ServerVersion}} os={{.OSType}}'
docker compose version
Get-NetTCPConnection -State Listen | Where-Object LocalPort -in 3000,55432
uv sync --project apps/api --python 3.12.16 --managed-python --no-python-downloads --locked
uv run --project apps/api --no-sync ruff check apps/api
uv run --project apps/api --no-sync ruff format --check apps/api
uv run --project apps/api --no-sync pytest apps/api/tests
$flowdeskPnpm = Join-Path (Get-Location) '.toolchain/pnpm.exe'
& $flowdeskPnpm --dir apps/web install --frozen-lockfile
& $flowdeskPnpm --dir apps/web lint
& $flowdeskPnpm --dir apps/web typecheck
& $flowdeskPnpm --dir apps/web build
$flowdeskCompose = @('-p','flowdesk-cp01','-f','infra/docker/compose.yaml','--env-file','.env')
docker compose @flowdeskCompose config --quiet
docker compose @flowdeskCompose up --build --wait --wait-timeout 180
docker compose @flowdeskCompose ps
Invoke-RestMethod 'http://127.0.0.1:3000/api/health/live'
Invoke-RestMethod 'http://127.0.0.1:3000/api/health/ready'
(Invoke-WebRequest 'http://127.0.0.1:3000/').StatusCode
```

The smoke tooling checks `pg_extension`, executes a known vector calculation as the runtime role, pings Redis, and enqueues one synthetic job ID with an expiring worker-written receipt. The following interruption tests use only the isolated test project and record bounded waits, timestamps, distinct attempts and receipts.

| Experiment | Observable gate |
| --- | --- |
| Delayed retry and permanent failure | Force a transient first attempt and verify the configured minimum delay, starting at two seconds, then a successful receipt. Cap total attempts at three. A distinct non-retryable failure has no success receipt. Record attempt timestamps and the actual middleware configuration. |
| Abrupt interruption before acknowledgement | In separate runs use a barrier immediately before the receipt and another immediately after it but before the actor returns. Kill only the test worker process, restart it against the same broker, and require redelivery within a declared test budget, initially 180 seconds. Deliver the same test key twice and keep one logical receipt while recording duplicate attempts. A unique test receipt establishes transport behavior only. CP03 and CP05 test PostgreSQL job and business-effect recovery. |
| Graceful stop | Send SIGTERM with work in flight. Record bounded exit and either completed work or redelivery after restart. Align Compose stop grace with the tested worker wait and I/O deadlines. |
| Required dependency outage | Stop only the test Redis service, and separately the test DB service, under the explicit test project. Each produces proxied readiness 503 while liveness remains 200. Restart that service and observe readiness 200 and a fresh worker receipt after broker recovery. |

## Acceptance and resource budget

Budget at least 4 logical CPUs, about 6 GiB usable in the Docker VM, and 20 GiB free on the filesystem storing Docker images/build cache. These are starting estimates. CP00-Q observed about 7.38 GiB engine memory and 5.98 GiB free host RAM, separate snapshots and budgets. Build sequentially if memory is tight, confirm actual storage and peak usage, and avoid workload assumptions based on total host RAM. This slice needs no GPU.

- **Clean build and startup.** New checkout installs exactly the locks and rebuilds all images on the declared platform. Bootstrap exits 0 and the five services become healthy within the recorded startup limit.
- **Data and queue.** Verify runtime-role connectivity, expected pgvector result, Redis PING, and a worker-generated correlated receipt. The retry, interruption, acknowledgement-loss and graceful-stop experiments meet their explicit expectations.
- **HTTP and readiness.** The web view displays the actual API result through the same-origin route. Both dependency outages produce the specified liveness/readiness split and recover on dependency restart.
- **Automation and scope.** Backend and frontend checks pass, and the initial CI definition runs the same isolated smoke gates. Save exit codes, versions, image/lock identity, service results, redacted failure output, and a scope diff limited to infrastructure. Host services remain untouched.

Known constraints and host preparation are in [development environment](../development-environment.md). [Compose startup order](https://docs.docker.com/compose/how-tos/startup-order/) · [Compose project names](https://docs.docker.com/compose/how-tos/project-name/)
