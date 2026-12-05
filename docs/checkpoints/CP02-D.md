# CP02-D · Professional support operations workspace

CP02-D builds on CP02-C commit `45825b6858f6fbbe5bb82641c40e2b69943a346a` and database head `cp02c_001`. The workspace consumes the existing staff and public business APIs through the same-origin proxy.

## Screens and design

| Route | Screen |
| --- | --- |
| `/staff`, `/login` | Staff sign-in and organization selection. `/login` directs to `/staff`. The legacy `/staff?org=…` entry remains supported. |
| `/staff/{org}/inbox` and `/staff/{org}/inbox/{id}` | Paginated queue, status and priority filters, assignment filters, staff ticket creation, conversation, notes, history, ticket edits and candidate evidence. |
| `/staff/{org}/customers` and `/staff/{org}/customers/{id}` | Scoped lookup, ambiguous contact results, customer detail and related orders. |
| `/staff/{org}/orders` and `/staff/{org}/orders/{id}` | Exact order search, monetary totals, items and observed fulfillments. |
| `/staff/{org}/team` | Paginated read-only membership roster, offered when `members:read` is present. |
| `/support/{org}` | Submit-only public intake with generic acceptance and a deliberate retry flow. |
| `/`, `/system/status` | Existing live infrastructure status. |

The workspace uses `#10243C` navigation, `#F5F7FA` background, white panels, `#007BFF` accents and `#1A5FED` primary actions. Body text uses `#111827` and a higher-contrast dark slate for muted text. Ticket chips include labels as well as color. The desktop inbox splits the queue, conversation and context into three panels. Tablet moves the collapsible context below the conversation. Mobile exposes separate list and detail views with explicit back navigation. Native dialogs supply modal focus containment and Escape behavior. Reduced-motion mode removes the loading animation.

## Frontend and API boundaries

Next.js App Router preserves the staff shell across child routes. The [API client](../../apps/web/src/lib/support-client.ts) takes generated OpenAPI types, resolves same-origin paths, bounds requests, validates important response envelopes, and maps known safe error statuses. It keeps cookies HttpOnly and staff CSRF proof in transient application state. Intake requests omit credentials. The frontend dependency lock stays at Next.js 16.5.0, React 19.3.1, TypeScript 5.9.3 and Playwright Core 1.65.2. Native controls, React state and the existing browser tooling met this checkpoint’s needs without additional component, form, validation or cache libraries.

Two additive projections were necessary. The current-organization route now returns the active membership’s support capabilities from the same policy the support API uses. The authorized membership list returns an assignment-eligibility flag to a caller with assignment capability. The flag uses the existing database eligibility function, including account enablement. This avoids inferring assignment eligibility from membership status alone. No database migration or table change is required.

## Tenant and mutation behavior

Authenticated server data is scoped by the signed-in user and organization component. Resource details, filters, cursors and drafts are transient state beneath that boundary. An organization change drops the previous view, unmounts its state, aborts applicable reads and ignores completed callbacks from the old view. Sign-out hides the workspace while revocation is in progress. A late HTTP response or browser cancellation cannot reverse a database transaction.

Ticket edits use the current resource ETag and CSRF proof. A 412 triggers an authorized refresh, retains the intended selection and requires explicit review before a separate resubmission. Ticket creation, notes and local replies are non-idempotent. Their forms guard concurrent clicks, preserve draft values on failure and require checking persisted records when an outcome is uncertain. No write retries automatically. A local reply indicates a stored record with no confirmed external delivery. Staff notes use their separate API and presentation.

Intake retains the original serialized payload and random UUID in memory through a lost response. Changing the submission during uncertainty requires an explicit separate request. A 409 blocks automatic key replacement. Form validation measures the full JSON body in UTF-8 against 4 KiB and honors `Retry-After`. Intake confirmation reveals no case ID or customer data. User text is rendered as React text and no active external content is loaded from it. Money is formatted from decimal strings and `BigInt`, using the provided currency exponent and code.

## Reproduction

Run `pwsh -NoProfile -File scripts/check.ps1 -Smoke` with the pinned toolchain and local Chrome or Edge. It runs the existing regression suites, the CP02-D browser journey and an independent PostgreSQL check in a disposable Compose project. The run leaves a sanitized JSONL record and screenshots in the ignored `.artifacts` directory.

For temporary inspection on Windows, run `pwsh -NoProfile -File scripts/demo.ps1`. It uses a dedicated loopback Compose project, synthetic staff and business fixtures, and separate volumes. Use `-Action ShowPassword` in a local terminal and `-Action Stop` to stop the project while retaining its data. The demo enables intake only for `shop-a`.

## Local qualification evidence

On December 5, `pwsh -NoProfile -File scripts/check.ps1 -Smoke` exited 0 in `flowdesk-cp01-ad1629b2b0cd`. The no-cache build took 41.172 seconds. The run passed 16 backend pytest cases, 10 OpenAPI portability cases, five support formatting and request-size cases, 14 identity integration cases, 11 support-data integration cases, 13 support HTTP cases and all 10 workspace browser groups. It also passed the CP02-A browser check, all seven worker experiments, both dependency outages and recoveries, real pgvector and Redis probes, safe cleanup, Ruff, ESLint, TypeScript, and the Next.js production build. Frozen dependency checks, Actionlint, PowerShell and Bash syntax checks, and schema equality passed. The exported schema retained all 28 operation IDs. GitHub-hosted CI was not run.

- The first full run reached the real inbox and exposed accessible-name ambiguity in the ticket filters. Explicit filter labels corrected it. A subsequent isolated run confirmed that a delayed authorized Shop A read and a committed Shop A write released after a switch to Shop B did not render Shop A records or success messages. The final full run repeated those checks. Its stale-ticket experiment observed a real 412, refreshed both the ticket and its list, and required a separate resubmission with the current ETag.
- The browser submitted a 4,096-byte UTF-8 request and rejected an oversized variant. It discarded a committed response, preserved the key on retry, and observed generic acceptance. A dropped local-reply response left the draft in an uncertain state until the staff member refreshed the conversation. Controlled 403, 429 and 503 responses exercised presentation. The underlying suites independently exercised permission denial, Redis throttling and real dependency loss.
- PostgreSQL independently verified Shop A ticket `b420b836-dd55-46aa-a67d-fc6f59c1c4c6` at `pending` revision 3 after `open` revision 1. It had one intake effect, two messages, one note, three events, assignee `00000000-0000-0000-0000-00000000012e`, and zero foreign effects. The local reply remained `not_attempted`. The original staff-created ticket reached `pending` revision 4 at urgent priority, proving the late Shop A write committed in its originating scope.
- The browser checked widths of 360, 390, 768, 1024, 1440 and 1920 pixels for page overflow and exercised desktop and mobile ticket navigation. Keyboard checks covered sign-in, visible focus, native dialog Escape and focus return, and context disclosure. Measured contrast included 5.38:1 for white on primary action blue, 5.65:1 for muted text on the workspace background, and 11.05:1 for sidebar text on navy. The mobile picker was widened after visual review to show the full organization name. The final 12 screenshots were visually inspected.

The sanitized run record is `.artifacts/smoke-d098fd8f9a24.jsonl`. The matching `.artifacts/smoke-d098fd8f9a24-workspace` directory contains the 12 captures. Desktop shots use 1440 × 1000 and the two mobile shots use 390 × 844.

The separate demo `flowdesk-cp02d-demo-03eacd16` was left running on `http://127.0.0.1:3000`. Staff entry is `/login`, public intake is `/support/shop-a`, and system status is `/system/status`. Web, API, worker, PostgreSQL and Redis were healthy. Bootstrap and migration exited successfully. A fresh Edge run verified live demo sign-in, both organization roles, sign-out and cross-tenant denial. The earlier CP01 project and its volumes were preserved.

## Limits

The Team screen shows authorized membership records. Accounts are provisioned by an operator. Staff contacts and order records remain distinct from verified public identity. Browser coverage is Chromium-based and targeted accessibility checks do not establish WCAG conformance. The browser suite and evidence stay local until the checkpoint is separately authorized for publication.
