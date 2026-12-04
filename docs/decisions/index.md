# Architecture decision records

All decisions are proposed for owner review. [CP00-Q](../checkpoints/CP00-Q.md) qualifies the design contracts and records the remaining gates. Package, broker, saver and image choices remain conditional on their checkpoint tests. The [technology survey](../technology-stack.md) records source evidence and version lines.

| ADR | Decision | Status |
| --- | --- | --- |
| 0001 | [Modular monolith with a separate worker](0001-modular-monolith.md) | Proposed |
| 0002 | [PostgreSQL and pgvector](0002-postgres-and-pgvector.md) | Proposed |
| 0003 | [Redis and Dramatiq worker](0003-worker.md) | Proposed |
| 0004 | [LangGraph with separate business persistence](0004-langgraph.md) | Proposed |
| 0005 | [Layer tenant isolation in PostgreSQL and application services](0005-tenant-isolation.md) | Proposed |
| 0006 | [Opaque staff sessions](0006-sessions.md) | Proposed |
| 0007 | [Provider-independent AI contracts](0007-model-ports.md) | Proposed |
| 0008 | [Tool authorization boundary](0008-tool-gateway.md) | Proposed |
| 0009 | [Approval of exact immutable parameters](0009-approval-semantics.md) | Proposed |
| 0010 | [Idempotency and effect reconciliation](0010-idempotency-and-reconciliation.md) | Proposed |
| 0011 | [OpenAPI and typed Next.js client](0011-contracts-and-frontend.md) | Proposed |
| 0012 | [Deterministic development and evaluation](0012-deterministic-mode.md) | Proposed |
