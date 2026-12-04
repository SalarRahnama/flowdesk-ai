# ADR 0001 · Modular monolith with a separate worker

## Status

Proposed, 2026-12-04. Owner review and implementation verification are pending.

## Context

Product features share transactions and will be built by a small team.

## Decision

One backend codebase with FastAPI and worker entry points and explicit domain boundaries.

## Alternatives considered

Microservices with remote contracts, or a single web process with in-process background work.

## Rationale

Shared domain logic enables consistency while process separation isolates slow jobs.

## Trade-offs

Internal boundaries need discipline and the worker adds one deployment unit.

## Consequences

Keep types and ports at module edges. Deploy processes independently from the same API image.

## Verification strategy

CP01 smoke test both entry points. CP02–CP05 review dependency direction and ownership.

## Reconsideration conditions

Independent teams, scale constraints or regulatory isolation justify extracting a measured boundary.

[Related design](../architecture.md) · [ADR register](index.md)
