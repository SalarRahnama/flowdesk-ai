# MVP scope

The MVP is a single web product with a shared inbox, a PostgreSQL-backed synthetic ecommerce store, and a deterministic offline demonstration. It supports human-reviewed assistance and locally simulated sensitive operations.

| Slice | Intended capability | Checkpoint |
| --- | --- | --- |
| Foundations | Reproducible Compose, automated checks, service health, worker plumbing | CP01 |
| Staff and support | Authentication, organization memberships and isolation, RBAC, customers, orders and items, fulfillments, tracking, customer intake, tickets, messages, notes, assignments, priority, status, synthetic seed | CP02 |
| Organization knowledge | PDF, TXT and Markdown ingestion, versioned chunks, embeddings, retrieval and citations | CP03 |
| AI-assisted support | Classification, scoped evidence, drafting, missing-information detection, clarification, escalation, workflow history and provider usage | CP04 |
| Safe actions | Structured proposals, explicit human approval, idempotent local effects, reconciliation, audit history, simulated refunds and returns | CP05 |
| External adapters | Authorized development-store reads and one approved messaging integration. Case access is conditional on verified delivery and ownership | CP06 or later |
| Evidence and readiness | Operational analytics, deterministic scenarios, genuine model evaluations when authorized, fault tests, accessible UI, repeatable release | CP07–CP09 |

A reference demo should include two synthetic organizations, a delayed shipment, an uncertain identity, an approved simulated refund, and a lost response. Verify isolated retrieval, evidence-backed assistance, and exactly one local financial effect for the same logical action. Track remaining obligations when evidence or authorization is insufficient.

Financial operations stay simulated throughout the initial MVP. Native mobile, voice, complex billing, social channels, autonomous financial actions, Kubernetes, microservices, model fine-tuning, and multi-agent orchestration are deferred. CP06 integration activity requires separate explicit authorization. See the [roadmap](roadmap.md) for acceptance evidence.
