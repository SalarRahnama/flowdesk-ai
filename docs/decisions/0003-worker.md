# ADR 0003 · Redis and Dramatiq worker

## Status

Proposed, 2026-12-04. Owner review and implementation verification are pending.

## Context

Ingestion and AI progression outlive HTTP requests and can be interrupted.

## Decision

Retain Dramatiq 2.x over Redis conditionally in Linux containers. In CP03 use the committed PostgreSQL job as an outbox and the existing worker deployment to redispatch due work.

## Alternatives considered

RQ, Celery, ARQ, or PostgreSQL polling alone.

## Rationale

Dramatiq has documented retry and delayed delivery at lower complexity than Celery. Linux containers avoid a native Windows worker dependency.

## Trade-offs

Broker duplicates or loss require safe claims. Redis adds a service and infrastructure costs.

## Consequences

PostgreSQL owns scheduling, retry budget and result visibility. A broker acknowledgement can follow a local effect that has already committed. Redelivery uses the original job identity and verifies the existing result.

## Verification strategy

CP01 tests actual interruption before and after the smoke receipt, ack recovery, delay, bounded failure, graceful shutdown, and startup/outage behavior. CP03 tests job commit before lost publication and stale leases. CP05 verifies duplicate prevention after an actual domain commit.

CP01 locally verified Dramatiq 2.2.1 with Redis 8.6.8 for the synthetic transport scope. The original smoke receipt survived redelivery after a worker kill before acknowledgement. The broader durability and verified-effect gates remain at CP03 and CP05. [Recorded experiments](../checkpoints/CP01.md#worker-experiments)

## Reconsideration conditions

Unsupported restart/recovery behavior, native Windows requirement, or evidence that polling alone is simpler.

[Related design](../technology-stack.md) · [ADR register](index.md)
