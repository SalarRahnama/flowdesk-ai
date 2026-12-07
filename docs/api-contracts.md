# HTTP API contracts

Use JSON over HTTPS and prefix business endpoints with `/api/v1`. The table shows paths relative to that prefix. An organization slug in the route is a selector. FastAPI verifies the staff session and an active membership before binding the authoritative org ID to the request and all queries. Public intake resolves an enabled organization configuration server-side. Reject client-supplied tenant, actor, role, approval state, or execution authority in write bodies. Authenticate at entry and authorize each operation and target. Use 404 for absent or inaccessible resources across organizations, and 403 for denied actions on an otherwise visible resource.

The generated OpenAPI contract covers the [CP02-A identity endpoints](checkpoints/CP02-A.md#api-and-reproduction), [CP02-C intake and staff support endpoints](checkpoints/CP02-C.md#implemented-endpoints), [CP03-B knowledge management endpoints](checkpoints/CP03-B.md#upload-and-authority), and [CP03-C retrieval and citations](checkpoints/CP03-C.md#persistence-activation-and-retrieval).

Use UUID strings, UTC timestamps, decimal-string monetary minor units with currency and exponent, and snake_case field names. CP02-C lists return `items` and `next_cursor`. The signed cursor is scoped to the organization, resource, filters and sort. Ticket listing uses descending `(updated_at, id)` with `status`, `priority`, `assignee_id`, and `unassigned` filters. Page limits default to 30 and range from 1 to 100. Live updates can move rows between pages. Start a new traversal when the filters change. Ticket status, priority and assignment mutations require the ticket's strong `If-Match` validator. Missing, malformed and stale values return 428, 400 and 412 respectively.

Use 200 with a representation, 201 for creation with `Location` when a detail URL exists, 204 when no representation is needed, and 202 only after durable job acceptance with a status URL and operation reference. The current envelope contains a safe code, message and request ID. It uses 400 for invalid cursor or precondition syntax, 401 for invalid staff session, 409 for conflicting idempotency reuse, 413 for size limits, 422 for malformed JSON or schema and semantic failures, 429 with `Retry-After` for rate limits, and 503 for dependency unavailability. CP02-C creates its own correlation ID and echoes it in `X-Request-ID`.

CP02-C public intake requires a canonical lowercase UUIDv4 `Idempotency-Key`. Replay rechecks eligibility and returns the same generic 200 for matching canonical input. Conflicting reuse returns 409. The organization-scoped intake message stores the key and request hashes for the lifetime of that record. External message send, workflow start, upload completion, approval writes and action scheduling have their own proposed idempotency contracts.

CP02-E rate-limits eligible intake across enabled organizations and per organization. Unknown, disabled and suspended slugs share a separate fixed bucket with a one-minute TTL. Eligibility is checked again inside the PostgreSQL write transaction. The browser retains the original payload and key only while the intake page stays mounted. Staff ticket creation, local replies and notes have no automatic replay.

| Area | Representative endpoints | Access and checkpoint |
| --- | --- | --- |
| Health | `GET /health/live`, `GET /health/ready` outside versioned prefix | CP01 liveness is process-only, readiness checks required dependencies. Minimal status, network-scoped details. |
| Authentication | `POST /auth/login`, `POST /auth/logout`, `GET /auth/session` | CP02 login is rate-limited with login CSRF/origin protection. Logout and session inspection use staff session and CSRF on state changes. |
| Organizations | `GET /organizations`, `GET /orgs/{org}` | CP02 identity bootstrap returns only active memberships. The scoped workspace response includes current support capabilities. |
| Memberships | `GET/POST /orgs/{org}/memberships`, `PATCH /orgs/{org}/memberships/{id}` | CP02 admin manages staff and capability grants. Preserve at least one active admin. The roster projects assignment eligibility when the caller can assign tickets. The dispatch check still resolves eligibility at write time. |
| Intake | `POST /intake/{org}` | Submit-only with generic, synchronous acceptance. Customer verification and case reads remain conditional on a later identity gate. |
| Tickets | `GET/POST /orgs/{org}/tickets`, `GET/PATCH /orgs/{org}/tickets/{id}`, `POST /orgs/{org}/tickets/{id}/assignments`, `GET /orgs/{org}/tickets/{id}/events` | CP02-C staff capabilities. Status, priority and assignment changes update the ticket and event timeline together. |
| Messages | `GET/POST /orgs/{org}/tickets/{id}/messages`, `GET/POST /orgs/{org}/tickets/{id}/notes` | CP02 staff and local simulated channel. CP06 external sends require a trusted destination and explicit authority. Conditional customer case access exposes only customer-visible messages. |
| Customers | `GET /orgs/{org}/customers`, `GET /orgs/{org}/customers/{id}` | CP02 scoped staff lookup with minimized fields. |
| Orders | `GET /orgs/{org}/orders`, `GET /orgs/{org}/orders/{id}` | CP02 scope order and fulfillment reads. Verify case identity before disclosure. |
| Documents | `GET/POST /orgs/{org}/knowledge/documents`, `GET/DELETE …/{id}`, `GET/POST …/{id}/versions`, `GET …/{id}/versions/{version_id}`, `GET …/{id}/versions/{version_id}/chunks`, `POST …/{id}/versions/{version_id}/publish` | Administrator-only management. Upload returns committed IDs and a job Location with HTTP 202. Publish and withdraw return HTTP 204. Collections use scope-bound signed cursors. CP03-D adds current/latest version summaries and version job references. Detail returns a receipt-backed semantic index check. |
| Retrieval | `POST /orgs/{org}/knowledge/retrievals` and `POST /orgs/{org}/knowledge/citations/resolve` | Authorized published evidence. A citation carries a stable version, evidence ID, profile, source offsets, checksum, and a conflict group when present. A potential conflict requires at least two displayed documents in the leading relevant group. |
| Retrieval profile | `GET/POST /orgs/{org}/knowledge/profile` and `POST /orgs/{org}/knowledge/versions/{version_id}/reindex` | Staff can inspect the status. Administrators select a ready profile or request idempotent re-indexing. |
| AI workflows | `POST /orgs/{org}/tickets/{id}/workflows`, `GET /orgs/{org}/workflows/{id}`, `GET /orgs/{org}/workflows/{id}/events` | CP04 authorized staff. Return run status and distinct business outcome. Resume follows durable case or approval event. |
| Proposals | `GET /orgs/{org}/action-proposals`, `GET /orgs/{org}/action-proposals/{id}/versions/{version}` | CP05 agents review normalized parameters, risk and prior decision. |
| Approvals | `POST /orgs/{org}/action-proposals/{id}/versions/{version}/decisions` | CP05 explicit approval capability. Approval creates dispatch intent atomically for eligible proposals. |
| Execution history | `GET /orgs/{org}/executions/{id}`, `GET /orgs/{org}/executions/{id}/attempts` | CP05 staff with execution-history permission. No generic retry route for ambiguous writes. |
| Jobs | `GET /orgs/{org}/jobs/{id}` | CP03-B administrator-only ingestion status. Tenant and document/version come from the persisted job. Terminal status stays visible. |
| Integrations | `GET/POST /orgs/{org}/integrations`, `DELETE /orgs/{org}/integrations/{id}`, `POST /webhooks/{provider}/{connection_key}` | CP06 admin setup/removal. Verify inbound signatures and derive connection and org server-side. |
| Analytics | `GET /orgs/{org}/analytics/operations` | CP07 authorized staff, aggregate rows within date/volume limits. |
| Audit | `GET /orgs/{org}/audit-events` | CP05 audit capability, subject/time filters, safe field projection. |

## Representative exchanges

Example IDs are placeholders for UUIDs. Staff writes require the expected Origin, staff session cookie and a server-verified CSRF header. The workflow and approval exchanges below are future designs.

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

{"items":[{"id":"<ticket-id>","customer_id":null,"assignee_id":null,"subject":"Delayed package","status":"open","priority":"normal","revision":1,"created_at":"2026-12-04T10:00:00Z","updated_at":"2026-12-04T10:00:00Z","identity_state":"unverified"}],"next_cursor":null}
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

The OpenAPI schema is exported from live application routes. The contract check generates TypeScript from that export and compares it with the tracked contract. See [technology choices](technology-stack.md) and [approval semantics](reliability.md).
