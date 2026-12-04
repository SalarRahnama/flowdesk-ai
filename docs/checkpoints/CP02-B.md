# CP02-B · Tenant-isolated support and commerce data

CP02-B adds persistent support and commerce data on the qualified CP02-A commit 3a3b513e4934124227253b3012add9b18d4884c0. It includes a schema, internal typed queries, a ticket transition experiment, and synthetic records. The HTTP contract, staff UI, worker, and OpenAPI generator remain at their CP02-A versions. Intake, ticket HTTP services, case access, the inbox, external delivery, financial effects, and AI features are later checkpoints.

## Schema and relationships

Every table below has a composite primary key (org_id, id), a direct organization foreign key, and restrictive foreign-key deletion rules. Tenant-owned references include the child's org_id. The [ERD](../diagrams/database-erd.md) shows the ownership paths.

| Table | Tenant parents and constraints |
| --- | --- |
| customers | Display name, optional normalized contact, verification status/date, active or archived lifecycle. Same-org email collisions are valid and indexed. |
| tickets | Optional customer and assignee membership. Open, pending, or closed with low, normal, high, or urgent priority. Positive revision and bounded subject. Closed tickets reopen to open. |
| ticket_messages | Required ticket, staff membership author for outbound local replies, no staff author for inbound intake/fixture. Body byte limit, optional intake-only ingest key with a SHA-256 request digest, unique org/source/key. |
| internal_notes | Required ticket and staff membership author. Separate staff-only storage, bounded body, append-oriented history. |
| ticket_events | Required ticket, optional actor for creation and required actor for changes, unique org/ticket/revision. Bounded and typed change JSON for status, priority, or assignment. |
| orders | Required customer and unique org/order number. Currency, exponent, bounded bigint total, processing/fulfilled/cancelled snapshot status. |
| order_items | Required order, unique org/order/line number, bounded positive quantity and nonnegative bigint unit price, order-time SKU and description. |
| fulfillments | Required order, optional carrier/tracking pair while pending, multiple shipments allowed. Pending, shipped, in transit, delivered, delayed, or exception. Observation time and local update time are separate. |

Claimed contact remains untrusted input. Persisting a matching contact leaves it unverified until a dedicated proof process records evidence. An electronically verified contact alone cannot establish ownership of a specific order. Tickets omit a ticket-to-order association in CP02-B. CP02-C can perform a tenant-scoped candidate lookup and compare the order's customer with the ticket binding for internal use. An ambiguous contact or order-number match confers no customer disclosure authority. Fixture contacts all remain unverified.

An order total is an order-time authoritative snapshot. It can differ from the sum of quantity times unit price because adjustments can be absent from these records. Amounts use bigint minor units. The allowlist is USD, EUR, GBP and CAD at exponent 2, JPY at 0, and KWD at 3. Order totals are 0–10^16 minor units, unit prices 0–10^10, and line number and quantity 1–10,000. Item amounts use the parent's currency and exponent. Future JSON must send potentially large amounts as strings. [ISO 4217 maintenance list](https://www.six-group.com/en/products-services/financial-information/market-reference-data/data-standards.html)

The intake replay shape reserves the message's organization/source/key, the canonical request digest, and its persisted ticket reference and message ID. CP02-C owns canonicalization, retry handling, and replay response construction. Outbound storage means a local staff-authored record exists. Provider delivery status is outside this schema.

## Authorization and database roles

CP02-A stays responsible for proving session, active account, current organization and membership. The internal repository wraps the same tenant transaction and emits parameterized predicates with an explicit org_id. Every business table has ENABLE and FORCE RLS, with both USING and WITH CHECK tied to the existing transaction-local context function. Missing, empty, malformed, and nonexistent tenant contexts grant no visibility.

| Table | Runtime SELECT | Runtime INSERT | Runtime UPDATE | Runtime DELETE |
| --- | --- | --- | --- | --- |
| customers | Yes | Denied | Denied | Denied |
| tickets | Yes | Denied | Status, priority, assignee, revision, update time | Denied |
| ticket_messages | Projection excludes ingest key and request digest | Denied | Denied | Denied |
| internal_notes | Yes | Denied | Denied | Denied |
| ticket_events | Yes | Event fields only | Denied | Denied |
| orders | Yes | Denied | Denied | Denied |
| order_items | Yes | Denied | Denied | Denied |
| fulfillments | Yes | Denied | Denied | Denied |

The existing migrator assumes the non-login schema owner for migration and fixture work. The runtime has no new role memberships, DDL, ownership, or table privileges granted through PUBLIC. The identity definer owns one execute-only authority function with a fixed search path and keeps its existing identity column grants. It receives no support-table grants. API and worker keep only the runtime database credential. Privileged retention and redaction remain explicit future operator procedures.

Source review identified the check-to-write window that would arise if a business action used the authority returned at request entry. CP02-B closes that window for the demonstrated mutation. At dispatch, the guard takes shared row locks on the account and session, then the same organization transaction advisory lock used by CP02-A membership administration. An organization status trigger uses that lock too. At READ COMMITTED the guard rechecks membership status, session and expiration, organization status, and permission revision after obtaining the locks. A changed revision invalidates the previously authorized scope. These locks are held until the business transaction ends. Controlled membership maintenance must use the same organization lock. CP02-C still owns the staff capability and resource checks at each operation. [PostgreSQL locking](https://www.postgresql.org/docs/17/explicit-locking.html)

The ticket transition updates one of status, priority, or assignee with an expected revision and appends its event on the same connection. No-op transitions keep the revision. A deferred constraint trigger rejects a transition with no matching event. The runtime event-insert trigger rejects a future or fabricated revision. Support history is append-only for runtime. Transaction rollback releases the locks and removes both writes. The earlier CP02-A migration is unchanged.

## Queries and indexing

The internal functions are support_transaction, get_customer, find_customers, get_ticket, ticket_messages, internal_notes, ticket_events, find_order, order_items, fulfillments, and transition_ticket. A service obtains its scope from the verified staff session and org selector. The scope is valid only inside that transaction. Never serialize or cache it. Customer results omit contact email, and message results omit ingest metadata. Collection reads have a default 50 and a maximum 100.

Indexes cover ticket recency, status, priority, assignee, and customer; exact customer contact and order number; message/note chronology; event revisions; order line numbers; and fulfillment observation/tracking. Child-reference prefixes support restrictive referential integrity. The suite inspects ten actual EXPLAIN plans under flowdesk_runtime. With small fixtures PostgreSQL can choose a smaller index plus a sort, or scan a small relation. These plans are evidence for query shape and availability, not production-scale performance. CP02-C should use keyset pagination tied to the org, filters and stable sort, including both timestamp and UUID when ordering by recency.

## Fixture version and scenarios

Support-v1 seeds only the existing fictional shop-a and shop-b identities. It requires an explicit invocation against the private Compose DB in development or test mode, checks both organization IDs and names, verifies schema head and database roles, and locks against concurrent migration. Inserts use deterministic IDs. A repeat compares the existing values. A conflicting or changed fixture aborts the transaction and leaves the operator's data in place. The command does not touch the CP02-A passwords.

| Entity | Shop A | Shop B |
| --- | ---: | ---: |
| Customers | 15 | 15 |
| Tickets | 20 | 20 |
| Ticket messages | 64 | 64 |
| Internal notes | 12 | 12 |
| Ticket events | 35 | 35 |
| Orders | 25 | 25 |
| Order items | 51 | 51 |
| Fulfillments | 25 | 25 |

The numeric IDs below use UUID(int=n). Ticket IDs overlap by default. Shop B additionally owns the foreign-only customer 1900, order 2900, and ticket 3900. Shop A's membership 305 is foreign to B.

| Ticket ID | Fixture label |
| --- | --- |
| 3000 | Delivered order and closed support history |
| 3001 | Delayed shipment, assigned and pending clarification with a staff note |
| 3002 | Order awaiting fulfillment |
| 3003 | Order with multiple items |
| 3004 | Split shipment with multiple fulfillments |
| 3005 | Missing order, uses unknown SIM-9999 |
| 3006 | Two customer records share a contact in the same org |
| 3007 / 3008 | Damaged item and missing package |
| 3009 / 3010 | Return and refund inquiries with no financial effect |
| 3011 / 3012 | Unassigned and assigned tickets |
| 3013 / 3014 | Pending clarification and closed work |
| 3015–3018 | Internal handoff, delivery timing, tracking exception, shipping question |
| 3019 / B-only 3900 | No established customer identity |

SIM-1000 exists in both organizations with different currency, customer context, and shipment data. All contact and shipment values are fictional. The dataset contains no postal addresses, phone numbers, payments, provider references, or executable instructions.

## Migration and reproduction

Alembic revision cp02b_001 follows cp02a_001 and is the only head. The existing migration service uses the dedicated migrator. API readiness requires the current schema head. An empty test database can downgrade to cp02a_001 through the test-only downgrade-to-identity-empty action. Populated business data blocks that procedure. The full downgrade-empty test still verifies CP02-A's empty downgrade. Normal environments use forward migration. A production recovery plan must qualify backup/restore separately.

Run the frozen setup and qualification from the repository root:

    pwsh -NoProfile -File scripts/setup.ps1
    pwsh -NoProfile -File scripts/check.ps1 -Smoke

The harness exercises a clean full chain and then an actual populated CP02-A upgrade. Before upgrade it creates a real digested staff session in the CP02-A schema and compares full before/after identity and session snapshots without logging their contents. It checks CP01's vector bootstrap, browser and worker regressions, role and RLS assertions, support fixtures, and cleanup. Hosted CP02 checks require separate publication authorization.

For the owner-managed development project, set the existing Compose arguments from the README and build/up the new images to run the one-shot forward migration. Keep the existing named volumes. If the identity fixtures have been seeded, run:

    docker compose @flowdesk run --rm --no-deps migrate python -m flowdesk.support_fixtures seed

## Local qualification evidence

The final `pwsh -NoProfile -File scripts/check.ps1 -Smoke` run exited 0 in isolated Compose project `flowdesk-cp01-e7817484d403`. It passed 15 backend pytest tests, 10 OpenAPI contract regressions, fresh-schema equality, 14 identity integration tests, 11 support integration tests, and the Chromium staff flow. Ruff lint and format across 28 Python files, ESLint, TypeScript, Next.js build, Actionlint, PowerShell and Bash syntax, and relative documentation link checks passed. The retained local record is `.artifacts/smoke-c113a812a15b.jsonl`. CP02 hosted CI was not run.

- Alembic verified the full chain and upgraded the same PostgreSQL database from populated cp02a_001. The snapshots of two organizations, seven users, eight memberships and one valid digested session matched after upgrade, repeat upgrade, and empty CP02-B downgrade and re-upgrade. Populated CP02-A and CP02-B downgrade attempts were refused. An incompatible revision returned readiness 503 while liveness remained 200. PostgreSQL 17.12 and pgvector 0.8.7 returned distance 4.0.
- `test_visibility_each_table_and_tenant_fixture_counts` observed only same-tenant rows for both tenants, and no rows for missing, empty, malformed or nonexistent context. `test_write_matrix_and_cross_tenant_target_contents` observed an RLS rejection for a cross-tenant event insert and zero rows from a foreign ticket update. ACL-denied writes, including delete and tenant transfer, left both tenants' records unchanged. `test_all_composite_foreign_keys_independent_of_rls` rejected all eleven own-scope child rows referencing foreign-only parents with SQLSTATE 23503 under the owner maintenance policy.
- `test_atomic_ticket_event_rollback_and_pool_reuse` committed a matching ticket/event pair, rejected a missing or future event with SQLSTATE 23514 and a duplicate event with 23505, and verified the rollback left history intact. Backend 209 was reused with an empty binding and safely rebound to B. The preserved CP02-A pool experiment reused backend 165 after commit, rollback, error, and cancellation and replaced a failed connection with backend 169.
- `test_concurrent_ticket_writers_accept_one_revision` observed one commit and one revision conflict. `test_authority_changes_after_scope_deny_mutation` rejected stale revision, inactive membership, suspended organization, disabled account and revoked session after initial context resolution. In `test_session_lock_wait_rechecks_after_concurrent_revocation`, backend 248 waited on the session row, saw the committed revocation, and left both ticket and history unchanged.
- `test_typed_access_and_explain_under_runtime` exercised nine typed read functions and ten plans under the restricted role. Examples include customers_contact, event_revision_unique, order_line_unique and fulfillments_order_recent. The message query used messages_author plus a sort. The order-number query used orders_customer_recent, illustrating plan selection at small fixture volumes.
- The seven CP01 worker experiments and both dependency outages passed. The clean build took 87.094 s. Liveness stayed 200, direct and proxied readiness returned 503 and recovered to 200, and the worker produced a new receipt after Redis returned. The harness removed its own containers, volumes, network and build tags after checking ownership.

## Engineering concepts

- **Composite keys and scoped uniqueness.** The same ticket ID and order number can exist in A and B. A child resolves the parent through both the organization and its ID, and order-number uniqueness starts with org_id.
- **RLS and relational integrity.** RLS determines which row a login can see or change. A foreign key still rejects an A child pointing to a B-only parent even through the maintenance policy. Parent-side deletes need efficient child-reference indexes, such as the order-item uniqueness index.
- **Money.** A price is an integer quantity of minor units plus the parent order's currency and exponent. This avoids binary rounding and keeps amounts above JavaScript's exact integer range representable through string serialization.
- **Consistency and optimistic concurrency.** A transition changes one field and increments an expected revision in the same transaction that writes the event. A stale writer conflicts and a rollback leaves the prior ticket and event history intact.
- **Append-only history and synthetic data.** Runtime history records preserve attribution and revisions. Deterministic fixtures let tests prove overlapping keys, ambiguity and negative paths without relying on real identities or delivery.
- **Data and service responsibilities.** The database rejects invalid relationships and races. CP02-C must decide who may act, when input becomes a claimed reference, how retries replay, and which projection can be released to each audience.

The qualification covers the eight new database tables and internal repository paths. Public intake, staff API authorization by resource, retention and redaction, external delivery, caches and downstream AI evidence paths still need their own tests.
