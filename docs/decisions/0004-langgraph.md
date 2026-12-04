# ADR 0004 · LangGraph with separate business persistence

## Status

Proposed, 2026-12-04. Owner review and implementation verification are pending.

## Context

Workflows need pause/resume with durable objectives and decisions.

## Decision

Use an explicit LangGraph state machine. A PostgreSQL-backed saver is conditional on CP04's scope, exclusivity and recovery tests.

## Alternatives considered

Handwritten database state machine, or graph memory-only persistence.

## Rationale

Graph routing exposes decision points and checkpointing improves recoverability.

## Trade-offs

Graph replay, serialization and version compatibility are additional integration concerns.

## Consequences

Persist objective, obligations, approvals and verified outcome in domain tables. Derive the saver thread from the authorized run, serialize per-thread writes on a pinned guarded connection, and fence domain transitions by generation and revision. Reconcile separate checkpoint and domain commits using stable step identities.

## Verification strategy

CP04 tests concurrent and duplicate resume, unauthorized thread IDs, connection loss, changed permissions, cancellation, and both checkpoint/domain crash orderings.

## Reconsideration conditions

Checkpointer maintenance, complexity or unusable replay guarantees outweigh supported workflow needs.

[Related design](../ai-workflows.md) · [ADR register](index.md)
