# HTTP API proposal

Use JSON over HTTPS and prefix business endpoints with `/api/v1`. The table shows paths relative to that prefix. An organization slug in the route is a selector. FastAPI verifies the staff session and an active membership before binding the authoritative org ID to the request and all queries. Public intake resolves an enabled organization configuration server-side. Reject client-supplied tenant, actor, role, approval state, or execution authority in write bodies. Authenticate at entry and authorize each operation and target. Use 404 for absent or inaccessible resources across organizations, and 403 for denied actions on an otherwise visible resource.

The [CP02-A endpoint inventory](checkpoints/CP02-A.md#api-and-reproduction) describes the staff routes in the current generated contract. The remaining operations below are proposed.

Use UUID strings, UTC timestamps, string monetary minor units with currency, and consistent snake_case field names. Lists have `items` and opaque `next_cursor`. Cursor binds organization, normalized filters and sort to a stable `(updated_at,id)` descending order by default. Allowlist operators and fields, cap `limit` at a proposed 100, and disclose that moving rows can change live page membership. Start a new traversal when filters change. Expose status, priority, assignee and time-range filters where relevant. Mutations with optimistic concurrency accept `If-Match` where a representation exposes an ETag. Return 412 on stale revision.

Use 200 with a representation, 201 with `Location`, 204 when no representation is needed, and 202 only after durable job acceptance with a status URL and operation reference. Return a stable error envelope with safe code, message, request ID, and optional field errors. Use 400 for malformed requests, 401 for invalid staff session, 409 for conflicting idempotency reuse or action state, 413 for size limits, 422 for semantic/schema failures, 429 with Retry-After for rate limits, and 503 for dependency unavailability. Generate or validate an ingress-provided correlation ID and echo it in `X-Request-ID`. Trace IDs and logs use the same validated correlation.

Require `Idempotency-Key` for retries of intake, external message send, workflow start, upload completion, approval writes, and action scheduling. Scope by org, actor or verified intake transport scope, and purpose. Check authorization before replay, and replay the recorded representation for the same canonical payload hash. A changed hash receives 409. CP02 intake may use a unique message ingest ID with request hash and stored response reference instead of introducing the general CP05 table. Business operation IDs outlive HTTP key expiry.

| Area | Representative endpoints | Access and checkpoint |
| --- | --- | --- |
| Health | `GET /health/live`, `GET /health/ready` outside versioned prefix | CP01 liveness is process-only, readiness checks required dependencies. Minimal status, network-scoped details. |
| Authentication | `POST /auth/login`, `POST /auth/logout`, `GET /auth/session` | CP02 login is rate-limited with login CSRF/origin protection. Logout and session inspection use staff session and CSRF on state changes. |
| Organizations | `GET /organizations`, `GET/PATCH /orgs/{org}` | CP02 identity bootstrap returns only active memberships. Admin manages settings. |
| Memberships | `GET/POST /orgs/{org}/memberships`, `PATCH /orgs/{org}/memberships/{id}` | CP02 admin manages staff and capability grants. Preserve at least one active admin. |
| Tickets | `GET/POST /orgs/{org}/tickets`, `GET/PATCH /orgs/{org}/tickets/{id}`, `POST /orgs/{org}/tickets/{id}/assignments` | CP02 staff with case capabilities. Assignment updates the ticket and event timeline. Public `POST /intake/{org}` is submit-only with a generic result. Verification and scoped case reads are conditional CP06-or-later endpoints after the identity gate. |
| Messages | `GET/POST /orgs/{org}/tickets/{id}/messages`, `GET/POST /orgs/{org}/tickets/{id}/notes` | CP02 staff and local simulated channel. CP06 external sends require a trusted destination and explicit authority. Conditional customer case access exposes only customer-visible messages. |
| Customers | `GET /orgs/{org}/customers`, `GET /orgs/{org}/customers/{id}` | CP02 scoped staff lookup with minimized fields. |
| Orders | `GET /orgs/{org}/orders`, `GET /orgs/{org}/orders/{id}` | CP02 scope order and fulfillment reads. Verify case identity before disclosure. |
| Documents | `GET/POST /orgs/{org}/knowledge/documents`, `POST /orgs/{org}/knowledge/documents/{id}/versions`, `DELETE /orgs/{org}/knowledge/documents/{id}` | CP03 staff read under policy. Knowledge managers upload, publish and withdraw. Version upload returns a job. |
| Retrieval | `POST /orgs/{org}/knowledge/retrievals` | CP03 scoped staff search with a retrieval budget. Citations contain version and chunk IDs. |
| AI workflows | `POST /orgs/{org}/tickets/{id}/workflows`, `GET /orgs/{org}/workflows/{id}`, `GET /orgs/{org}/workflows/{id}/events` | CP04 authorized staff. Return run status and distinct business outcome. Resume follows durable case or approval event. |
| Proposals | `GET /orgs/{org}/action-proposals`, `GET /orgs/{org}/action-proposals/{id}/versions/{version}` | CP05 agents review normalized parameters, risk and prior decision. |
| Approvals | `POST /orgs/{org}/action-proposals/{id}/versions/{version}/decisions` | CP05 explicit approval capability. Approval creates dispatch intent atomically for eligible proposals. |
| Execution history | `GET /orgs/{org}/executions/{id}`, `GET /orgs/{org}/executions/{id}/attempts` | CP05 staff with execution-history permission. No generic retry route for ambiguous writes. |
| Jobs | `GET /orgs/{org}/jobs/{id}` | CP03 onwards. Require authorization on the owning subject. |
| Integrations | `GET/POST /orgs/{org}/integrations`, `DELETE /orgs/{org}/integrations/{id}`, `POST /webhooks/{provider}/{connection_key}` | CP06 admin setup/removal. Verify inbound signatures and derive connection and org server-side. |
| Analytics | `GET /orgs/{org}/analytics/operations` | CP07 authorized staff, aggregate rows within date/volume limits. |
| Audit | `GET /orgs/{org}/audit-events` | CP05 audit capability, subject/time filters, safe field projection. |

## Representative exchanges

Example IDs are shortened placeholders for UUIDs. Staff writes use a session cookie and a server-verified CSRF header.

```http
POST /api/v1/orgs/demo-shop/tickets/<ticket-id>/workflows
Content-Type: application/json
Idempotency-Key: demo-draft-001

{"trigger_message_id":"<message-id>","objective_kind":"draft_delayed_order_reply"}

HTTP/1.1 202 Accepted
Location: /api/v1/orgs/demo-shop/workflows/<run-id>
X-Request-ID: <request-id>

{"workflow_id":"<run-id>","status":"queued","outcome":"incomplete","status_url":"/api/v1/orgs/demo-shop/workflows/<run-id>"}
```

```http
GET /api/v1/orgs/demo-shop/tickets?status=open&limit=2

HTTP/1.1 200 OK

{"items":[{"id":"<ticket-id>","subject":"Delayed package","status":"open","priority":"normal","updated_at":"2026-12-04T10:00:00Z"}],"next_cursor":null}
```

Approval requires a version and digest previously fetched from the server. The server recomputes the digest, independently authenticates the human, and persists the immutable decision and execution intent in one transaction. Rejection returns an immutable decision with 201 and creates no execution.

```http
POST /api/v1/orgs/demo-shop/action-proposals/<proposal-id>/versions/2/decisions
Content-Type: application/json
Idempotency-Key: demo-decision-002

{"decision":"approve","parameter_hash":"<sha256-digest>"}

HTTP/1.1 202 Accepted
Location: /api/v1/orgs/demo-shop/executions/<execution-id>

{"decision_id":"<decision-id>","execution_id":"<execution-id>","status":"queued"}
```

```json
{"error":{"code":"PROPOSAL_STALE","message":"Review the current proposal before deciding.","request_id":"<request-id>"}}
```

The OpenAPI schema and stable operation IDs will be generated from application routes. Use schema snapshots and contract tests at CP01 onward. See [technology choices](technology-stack.md) and [approval semantics](reliability.md).
