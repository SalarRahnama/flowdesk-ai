# ADR 0005 · Layer tenant isolation in PostgreSQL and application services

## Status

Proposed, 2026-12-04. Owner review and implementation verification are pending.

## Context

A missing filter or bad foreign ID must not permit cross-tenant access.

## Decision

Use server-derived tenant context, scoped permissions, composite keys and RLS on tenant tables.

## Alternatives considered

Application filters alone, shared RLS without composite keys, or isolated schemas/databases.

## Rationale

Distinct controls protect actor permissions, relationship integrity and query scope.

## Trade-offs

Bootstrap and transaction-local settings complicate roles and pooling.

## Consequences

Use execute-only bootstrap functions with narrow role-specific RLS privileges. Use distinct migration and runtime roles, FORCE RLS on tenant tables serving runtime traffic, and bind verified org context after transaction start. Keep capability checks and composite tenant FKs independent.

## Verification strategy

CP02 tests foreign CRUD, composite FK rejection, session switching, runtime role privileges, absent/invalid org context, and pool reuse after commit or rollback with two overlapping tenants. CP03–CP06 add job, retrieval, checkpoint, and credential isolation tests.

## Reconsideration conditions

Enterprise isolation, restore requirements or operational limits justify physical separation.

[Related design](../database.md) · [ADR register](index.md)
