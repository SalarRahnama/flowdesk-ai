# Test architecture

Use fast unit tests for business rules, permission checks, schema validation and state transitions. PostgreSQL integration tests exercise true constraint, transaction, locking, pooling, role and vector behavior. API contract tests validate documented examples, failure envelopes and generated-client drift. Test tenant isolation with at least two organizations and reuse the same logical resource identifiers where possible. Adapter contracts test timeouts, response normalization, scope and receipt semantics using local adapters and approved provider test transports. Use fault injection to stop workers and drop acknowledgements at known transaction boundaries. Frontend component and interaction tests target key screen states. Playwright drives workflow and accessibility smoke tests through the public entry points.

| Checkpoint | Expected verification and evidence |
| --- | --- |
| CP00 | Repository and documentation integrity, coverage, cross-reference checks and diagram validation or reported limitation. |
| CP01 | Ruff, backend health/config tests, web lint/typecheck/build, OpenAPI smoke, same-origin HTTP proxy, real PostgreSQL/vector and Redis probes, and broker interruption and retry experiments in the isolated Compose project. |
| CP02 | Identity/revocation and CSRF API tests, two-tenant route/RLS/composite-FK tests, duplicate intake, inbox frontend states and first Playwright triage flow. |
| CP03 | Real pgvector ingestion/retrieval tests, upload denial, scoped citations, publish/withdraw and job retry/recovery fault tests. |
| CP04 | Deterministic graph transition, concurrent resume, checkpoint loss, restart and interrupt tests, plus provider egress denial, evidence and injection scenarios. |
| CP05 | Approval races, stale role/version, duplicate effects, atomic rollback, lost-write reconciliation and Playwright approval flow. |
| CP06 | Authorized development-store adapter contract and operation evidence, messaging receipts, webhook signatures/dedup and rate-limit recovery. |
| CP07 | Scenario harness against versioned datasets, fault matrix and genuine model results only in authorized environments, plus redacted metric/export verification. |
| CP08 | Full regression, WCAG-oriented keyboard and assistive smoke, performance budgets, ASVS control review, deployment and backup/restore drills. |
| CP09 | Fresh-checkout reproduction of release commands, scenario trace, checks and demo evidence. |

[CP03-B](checkpoints/CP03-B.md#local-verification) runs B01–B18 through the existing Compose smoke entry point. [CP03-C](checkpoints/CP03-C.md#reproduction) adds real PostgreSQL retrieval and citation checks to that same model-free path. The optional pinned CPU model, calibration, held-out benchmark and provider recovery use a separate owned Compose project.

[CP03-D](checkpoints/CP03-D.md) adds model-free knowledge browser coverage to `scripts/smoke.py`. It exercises the real same-origin application, database, storage, worker and parser. `scripts/semantic_qualification.py --browser` reuses the frozen CP03-C threshold, reruns the held-out evidence checks, and adds a genuine browser journey and provider outage and recovery. Both paths use synthetic accounts and separate Compose projects. Run them sequentially.

[CP03-E](checkpoints/CP03-E.md) adds conflict selector and applicability regressions, same-organization delayed-response coverage, and an independent reconstruction from ordered HTTP evidence. The separately versioned challenge suite runs solely in genuine local qualification.

Capture actual status and environment for every check. Keep deterministic CI separate from optional paid-provider evaluations and disclose all omitted runs. A green component check does not establish a system outcome. See [evaluation](evaluation-protocol.md) for scenario metrics and [roadmap](roadmap.md) for acceptance.

The CP01 [smoke harness](../scripts/smoke.py) uses a disposable Compose project and real browser probes. The worker experiments record synthetic Redis receipts, attempts, and interruption barriers. See [CP01 implementation evidence](checkpoints/CP01.md) for executed checks and their limits.

CP02-D [workspace browser smoke](../apps/web/scripts/workspace-smoke.mjs) uses actual staff and intake routes. It delays an authorized Shop A response past navigation to Shop B, discards a committed intake response before replay, and checks a stale ticket update against a real 412. A separate [PostgreSQL probe](../scripts/workspace_verify.py) asserts the result of the browser actions independently of the UI. Screenshots and evidence stay in the ignored artifact directory. [CP02-D qualification](checkpoints/CP02-D.md)

## Tenant and authority negative tests

Seed organizations A and B with the same order number and public case reference, a shared staff user with different grants, a staff user restricted to A, and distinct owner records. Use the actual runtime DB roles and a connection pool of size one for reuse tests.

| Phase | Experiment and required observation |
| --- | --- |
| CP02 request, sessions and roles | A staff user substitutes B's slug or resource ID. No foreign reads or writes. Switch an authorized user's org and assert independent permissions. Revoke membership or change roles between actions and verify server-side effect. Test session expiry, logout/reset, and unsafe requests with missing CSRF or wrong Origin. |
| CP02 relational and pool | Try B reads, UPDATE, INSERT and link references from A. Verify RLS row visibility/write denial and separately use an A child row with B FK to exercise composite constraints. With missing, empty or invalid setting, fail closed. Reuse the physical connection after commit, rollback and cancellation, and verify context cleared before rebinding. Inspect roles for ownership and bypass/assume privileges and assert direct bootstrap table access fails. |
| CP02 customer intake | Submit matching email/order and replay/guess ticket identifiers. Verify generic acceptance, one logical effect and no private data disclosure or customer session. Synthetic proof remains deferred to separately authorized CP06 work. |
| CP03 jobs and knowledge | Replay, tamper with, or swap notification IDs and job kinds. Authoritative job state scopes the handler and prevents foreign target mutation. A search with higher-scoring B vectors returns only A citations. Foreign evidence links and stale/withdrawn refs yield no bytes. |
| CP04 saver and hosted egress | Try resuming a B thread while authorized only in A. Concurrent resumes for one wait advance at most once. Kill the saver connection and inject checkpoint/domain writes failing independently. Assert no lost obligation or stale worker effect. Capture redacted payload on authorized routes and zero egress for denied routes. |
| CP05/CP06 actions and case grant | Race role revocation, edits, concurrent decisions and job takeover against dispatch, and verify the durable winner and matching effect. Simulate lost responses and lack of safe provider replay. If conditional case access is enabled, reject token replay, foreign order bindings, stale trusted destinations and access outside the allowlist. |
