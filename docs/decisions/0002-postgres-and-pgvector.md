# ADR 0002 · PostgreSQL and pgvector

## Status

Proposed, 2026-12-04. Owner review and implementation verification are pending.

## Context

Entity relationships, execution evidence, and policy embeddings require durable isolation.

## Decision

Use PostgreSQL 17.x with a compatible pgvector 0.8.x candidate. Start with exact retrieval.

## Alternatives considered

SQLite plus a separate vector database, or PostgreSQL plus an external vector service.

## Rationale

One database provides relational constraints and tenant-scoped evidence queries.

## Trade-offs

Extension upgrades and candidate search scaling need dedicated checks.

## Consequences

Version document publication, constrain retrieval by organization, and back up authoritative state.

## Verification strategy

CP01 prove extension usability. CP03 compare exact-query recall and tenant isolation.

## Reconsideration conditions

Scoped retrieval exceeds measured latency or operations require independently scaling embeddings.

[Related design](../database.md) · [ADR register](index.md)
