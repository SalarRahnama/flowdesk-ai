# CP02-A · Staff identity and tenant authorization

CP02-A adds staff identity, sessions, organization selection and membership administration. The approved integrated base is 39decbd6d4ddb64163e06cbf424de003f91a585c. [Merged CP01 PR](https://github.com/stupidtallguy/flowdesk-ai/pull/2) · [Passing post-merge CP01 workflow](https://github.com/stupidtallguy/flowdesk-ai/actions/runs/47346626854)

## Schema and migration

The explicit one-shot migrate service runs the Alembic revision cp02a_001 after CP01 role and vector bootstrap. The API only checks the installed revision. It never uses migration credentials. A missing or incompatible revision yields unavailable database readiness and prevents staff operations. Liveness stays process-only. The operational version table is separate from application data.

| Table in flowdesk_identity_data | Identity and constraints |
| --- | --- |
| organizations | UUID, unique lowercase slug, name, active/suspended/archived state, business timezone and timestamps |
| users | Global UUID, unique normalized email, Argon2id verifier, active/disabled account state and timestamps |
| organization_memberships | Primary key (org_id, id), organization and global user FKs, unique (org_id, user_id), indexed user/status, constrained role/status/grants and positive permission revision |
| sessions | UUID, user FK, unique 32-byte digest, ordered UTC-aware timestamps for issue, activity, idle and absolute expiry, optional revocation, user/expiry index |

The migration leaves the CP01 vector schema and extension in place. The normal procedure is forward migration. The explicit test-mode downgrade refuses populated identity tables and is intended for disposable verification only. For a populated environment, back up before migration and qualify restores on a separate database before operating on the normal volume.

The backend lock adds SQLAlchemy 2.0.58 for metadata, Alembic 1.20.1 for migration history, psycopg-pool 3.3.3 for async connection reuse, and argon2-cffi 25.1.0 for password verification. All support Python 3.12. The existing psycopg 3.3.9 driver, FastAPI, Pydantic and frontend lock are retained. [SQLAlchemy documentation](https://docs.sqlalchemy.org/en/20/) · [Alembic package](https://pypi.org/project/alembic/1.20.1/) · [Psycopg pool package](https://pypi.org/project/psycopg-pool/3.3.3/) · [Argon2 package](https://pypi.org/project/argon2-cffi/25.1.0/)

## Database privilege boundary

| Principal | Granted authority |
| --- | --- |
| flowdesk_bootstrap | Cluster bootstrap, role provisioning, and CP01 vector extension setup. Supplied only to PostgreSQL initialization and bootstrap. |
| flowdesk_migrator | Dedicated login, database CONNECT and explicit SET ROLE into flowdesk_schema_owner. Supplied only to bootstrap for configuration and to the one-shot migration/operator service. |
| flowdesk_schema_owner | Non-login owner and explicit maintenance policy. Owns identity and operational schemas and may alter their controls. |
| flowdesk_runtime | Direct SELECT on the limited membership projection under RLS, execute-only identity functions, and existing CP01 vector access. No direct global identity reads, tenant writes, schema creation or role switching. |
| flowdesk_identity | Non-login function owner. Column-level verifier lookup, eligible session lookup/issue/touch/revoke, and active-membership projection with its dedicated RLS policy. No runtime membership in the role. |
| flowdesk_membership_admin | Non-login function owner. Tenant-bound membership projection and constrained insert/update, plus eligibility checks against organization and user status. Runtime can execute the controlled function and cannot assume the role. |

The definer functions pin search_path, qualify application objects, and revoke PUBLIC execution. Neither definer is a table owner, superuser, or BYPASSRLS role. Ordinary API and worker containers receive only the runtime database credential. The generated CSRF key is supplied to API only.

## Authentication and authorization

Staff email normalization trims surrounding space and lowercases an ASCII email without changing dots or plus aliases. Provision staff using the local operator. There is no public registration. Argon2id uses 32 MiB, three iterations, one lane, and an independent salt per verifier. Successful verification triggers rehash when configured parameters differ. Unknown and disabled accounts use a dummy verification path. Generic failures reduce enumeration signals and do not guarantee identical timing.

Seven verification samples on the Windows development host had a 65.8 ms median and a 64.6–66.8 ms range. The selection exceeds the guidance minimum of 19 MiB and two iterations at one lane. The API also caps concurrent password verification slots. [OWASP password storage guidance](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)

The browser receives an opaque 256-bit session cookie, and PostgreSQL stores its SHA-256 digest. The server verifies active account, expiry and revocation when resolving staff. Login issues a fresh token and revokes a presented previous session. Account status or verifier changes revoke outstanding sessions in the database. Defaults are 30 minutes idle and 12 hours absolute. Explicit CSRF-protected activity renews recent activity without changing the absolute deadline. An organization change reads current membership authority from storage. Authorization is independent of the cookie's age and cached browser state.

Production configuration requires an exact HTTPS origin, a 32-byte CSRF key, and a Secure HttpOnly host-only cookie with SameSite=Lax and Path=/. The provided Compose profile uses an explicit synthetic-data-only loopback HTTP mode and distinct cookie names. Risk assessment of an HTTPS deployment remains separate from this local checkpoint.

A signed five-minute pre-login proof is bound to an HttpOnly cookie and the login request header. Unsafe staff requests check an exact configured Origin and require a session-bound proof. The API ignores forwarded origin and source headers. Login uses one atomic Redis script for a deployment-wide budget of 60 attempts and a per-normalized-account budget of five in the same configurable 300-second window. A keyed digest scopes the account bucket. A 429 includes Retry-After. Redis failure denies login with 503. The deployment-wide limit bounds resource use behind the single proxy and may throttle legitimate traffic under sustained load.

The organization slug selects a record. Restricted PostgreSQL lookup verifies the session, current user, organization and membership before binding flowdesk.org_id with transaction-local set_config on the checked-out connection. The membership table is ENABLE and FORCE RLS, with scoped visibility and separate write-check policies. The transaction commits or rolls back before the connection returns to the pool. The setting is trusted server context. An arbitrary SQL execution capability under the application role would violate this trust boundary.

| Capability | Organization administrator | Support agent |
| --- | --- | --- |
| workspace:read | Yes | Yes |
| members:read | Yes | Optional explicit grant |
| members:manage | Yes | No |

The administration function serializes on an organization advisory lock, rechecks administrator authority after entry, rejects self-edits, protects the last active administrator, and increments the permission revision on a change. Cross-tenant resources return 404. A denied action inside a visible organization returns 403.

CP02-A uses a membership UUID as the pagination boundary for the single membership list. Every request derives the organization independently and filters by it under RLS. Business lists can adopt the proposed opaque, filter-bound cursor when their sorting and filtering requirements are implemented. Membership role changes take effect on the next authorized operation. Sessions carry no cached organization grants.

## API and reproduction

The restricted same-origin proxy forwards only the required authentication and membership paths. Responses to staff routes are no-store. The UI at /staff supports real login, organization switching, and logout. The CP01 status page remains at /.

| Method and path under /api/v1 | Purpose |
| --- | --- |
| GET /auth/csrf | Obtain a short-lived pre-login proof |
| POST /auth/login | Verify credentials and rotate the session cookie |
| GET /auth/session | Return the current staff projection and CSRF proof |
| POST /auth/activity | Renew idle deadline within the absolute limit |
| POST /auth/logout | Revoke the current session |
| GET /organizations | List active memberships in active organizations |
| GET /orgs/{org} | Read the current organization and capabilities |
| GET, POST /orgs/{org}/memberships | Page through membership projections or add a provisioned account |
| GET, PATCH /orgs/{org}/memberships/{member_id} | Read or change one membership |

Run scripts/setup.ps1 to prepare the locked toolchain. It adds missing migration and CSRF secrets to the ignored environment file without rotating the existing database passwords. Use the existing Compose command from the README to build and start the dedicated stack without deleting volumes. The migration service starts once as a dependency of the API.

To add development fixtures, run docker compose with the existing FlowDesk project arguments, then run `run --rm --no-deps migrate python -m flowdesk.staff_operator seed`. Enter a synthetic password at the protected prompt. Repeat runs preserve existing fixture rows and verifiers. Fixture accounts end in @flowdesk.test. The local operator can also use first-admin with slug, name and email, or provision-user with email. Staff accounts in Organization A and B have stable test UUIDs and overlapping membership IDs. The shared user is an administrator in A and support in B. Disabled and revoked fixtures exercise denial.

Run `pwsh -NoProfile -File scripts/check.ps1 -Smoke` to run the Windows checks and the isolated CP01 and CP02-A suite. The suite stores sanitized records and a synthetic browser screenshot under the ignored .artifacts directory. CP02-A hosted CI requires separate publication authorization.

## Local qualification evidence

The final Windows `scripts/check.ps1 -Smoke` run exited 0 using the isolated project `flowdesk-cp01-848a93e86862`. It recorded 15 backend pytest tests, 10 OpenAPI contract regressions, current-schema equality, 14 real-service identity integration tests, and Chrome 158.0.8127.107 at 390 px. Ruff lint and format, ESLint, TypeScript, Next.js production build, frozen dependency checks, Actionlint and shell syntax checks passed.

- The isolated database ran the exact integrated CP01 bootstrap before the CP02 bootstrap and Alembic upgrade. PostgreSQL 17.12 returned the vector distance 4.0 with pgvector 0.8.7 before and after the upgrade. A repeat upgrade, empty downgrade, and re-upgrade succeeded. A populated downgrade was refused. A mismatched revision returned readiness 503 and liveness 200 and recovery restored readiness 200. Neither runtime container received bootstrap or migration credentials.
- The identity suite ran actual REST calls through Next.js, SQL as the runtime and scoped database roles, and concurrent membership and throttle requests. Two concurrent administrator removals returned 200 and 403 and left one administrator. Cross-tenant writes were denied, a scoped foreign update affected zero rows, and its target data remained unchanged.
- The size-one pool reused backend 163 after commit, rollback, division by zero, and actual asynchronous query cancellation. After termination of that test-only backend the pool opened backend 167 without tenant context. The tests asserted missing, empty, malformed and nonexistent tenant context returned no memberships.
- Chrome verified invalid-login feedback, successful login, distinct roles when switching organizations, cross-tenant denial, keyboard navigation, the mobile layout, empty browser storage, and logout. The local synthetic screenshot is `.artifacts/smoke-5f1f944e2a48-staff.png`.
- The existing seven worker experiments and both dependency outages passed. Liveness stayed 200. Direct and proxied readiness returned 503 and recovered to 200. Login while Redis was stopped returned 503 and the worker produced a new receipt after Redis recovered. Cleanup verified project ownership and removed the test project’s containers, volumes, network and build tags.

The retained sanitized evidence is `.artifacts/smoke-5f1f944e2a48.jsonl`. CP02-A hosted CI was not run. The normal development services and volumes remained intact. The tested upgrade was conducted on the isolated database.

## Engineering concepts in this implementation

- **Authentication and authorization.** The password proves control of an enabled staff account. A fresh scoped query and capability check decide which work that account can perform.
- **Global identity and tenant membership.** A staff UUID is global. The same person has distinct membership keys, roles, and grant revisions in two organizations.
- **Opaque sessions and JWTs.** The stored digest identifies revocable session state. The browser cookie carries random bytes and no claims or roles.
- **Hashing and encryption.** Argon2id verifies the password through a salted, costly one-way operation. There is no decryption key to recover a password.
- **CSRF and CORS.** CSRF protects authenticated effects when browsers attach cookies automatically. Exact Origin and proof checks guard the effects. The browser routing stays same-origin with no credentialed CORS exception.
- **RLS and FORCE.** Row policies bind reads and allowed writes to the selected organization. FORCE applies policy to the owner in ordinary queries. A superuser or BYPASSRLS role can bypass it, so neither is used in the runtime path.
- **Transaction and pool isolation.** SET LOCAL scope expires when the transaction ends. Pool reuse is safe only when that transaction ends before handoff or the failed connection is discarded.
- **Migrations and defense in depth.** Alembic applies reviewed changes through a separate credential. Route authorization, scoped SQL, composite keys, and PostgreSQL policy each protect a different failure boundary.

CP02-A covers staff identity and membership tables. CP02-B introduces business entities and corresponding composite-reference, isolation, and lifecycle tests. Later production review still needs MFA, broader accessibility and cross-browser coverage, retention and purge exercises, and HTTPS deployment validation.
