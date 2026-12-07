# Proposed system architecture

Use one backend codebase with independent FastAPI and worker processes. Each owns its entry point and calls the same application modules. Next.js serves the dashboard and public intake UI. A same-origin ingress routes dashboard and API requests, with a typed HTTP boundary. PostgreSQL owns business and execution state. Redis delivers background work, and the worker owns graph progression, ingestion, and reconciliation. The [system, container, and dependency diagrams](diagrams/index.md) show these paths.

| Backend module | Responsibility and allowed dependencies |
| --- | --- |
| Identity | Global account bootstrap, opaque sessions, memberships, capability checks, and trusted actor context. Uses database and core configuration. |
| Support | Tickets, notes, messages, assignment, case verification, and state transitions. Uses Identity, database, and narrow Commerce reads. |
| Commerce | Customers, orders, items, fulfillments, returns and simulated refunds. Uses database and Integration ports for authorized provider reads. |
| Knowledge | Upload metadata, ingestion, embedding and retrieval, publication, and evidence references. Uses database and embedding ports. |
| AI workflows | LangGraph nodes and state routing. Reads via typed tool gateway and domain commands, calls model ports, and requests action proposals. |
| Actions and approvals | Proposal, decision, execution and reconciliation. Owns dispatch gateway, policy gates, and stable operation identity. Calls Identity and typed Support, Commerce, Knowledge or Integration capabilities. |
| Integrations | Synthetic, commerce, shipping, messaging, and model adapter implementations. Receives narrowly scoped credentials from configuration or secret resolution. |
| Observability | Small event, trace and redaction interfaces. Audit persistence belongs to application transactions through database infrastructure. |
| Database infrastructure | Transaction/session factories, migration wiring, tenant settings and supported driver integration. Domain modules own their queries and schema responsibilities. |
| Core configuration | Validated settings and mode selection. No domain imports. |

The composition root wires ports to adapters. Transport handlers validate and map input, derive actor context, then invoke a domain use case. Modules exchange IDs and typed DTOs across boundaries. The API and worker rehydrate trusted context on entry. Tool gateway adapters call application services through injected ports and do not import the graph. Model adapters receive bounded, selected context and no credentials for commerce, raw SQL access, unrestricted HTTP tools, or authority to mutate data. The browser reaches FlowDesk HTTP routes only.

A domain transaction owns its state and audit changes. Background work can observe a committed durable intent, and [reliability](reliability.md) defines recovery across that handoff. No external network request is enclosed in a database transaction.

Future repository layout places backend source, migrations and tests under `apps/api` and dashboard source, assets and tests under `apps/web`. Place Compose assets under `infra/docker`, operator commands in `scripts`, evaluation scenarios and artifacts under `evals`, and CI under `.github/workflows`. Keep generated frontend types under the web app until another consumer warrants `packages/shared-contracts`. CP00 adds documentation only. [CP01](checkpoints/CP01-plan.md) defines the first implementation slice.

Introduce module boundaries at their first use. CP01 uses infrastructure probes and a worker smoke actor. CP02 needs the Identity, Support and Commerce path for the first inbox journey. Use the existing ticket event timeline for assignments. CP03 adds ingestion and a single durable job record per work item. Provider adapters, approval services, graph persistence and observability exporters enter only when their checkpoints need them.

CP03-C uses an optional disconnected CPU process for embeddings. The API and worker send only bounded text and a pinned profile ID over a local Unix socket. PostgreSQL owns index completion, active profiles and the exact tenant-scoped evidence query. [CP03-C design](checkpoints/CP03-C.md)

CP03-E exercised these boundaries through the same-origin workspace. Publication and profile activation share the organization lock. Only eligible, current evidence from the active profile can enter the response, and citation resolution checks that eligibility again. [CP03-E qualification](checkpoints/CP03-E.md)

The [CP02-E qualification record](checkpoints/CP02-E.md) describes the implemented staff and support boundary. Staff writes resolve authority again under PostgreSQL locks, while public intake commits a ticket, inbound message and creation event as one transaction. Redis throttling sits outside that transaction. Candidate commerce evidence remains staff-only. Job durability and customer verification have separate checkpoint gates.
