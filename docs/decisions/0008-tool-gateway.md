# ADR 0008 · Tool authorization boundary

## Status

Proposed, 2026-12-04. Owner review and implementation verification are pending.

## Context

Model text and retrieved content can request effects without authority.

## Decision

Treat output as an untrusted candidate and validate tool version, actor, tenant, policy and target in a typed gateway.

## Alternatives considered

Give model direct integration access, or rely on prompt instructions and client checks.

## Rationale

Independent mediation enforces application rules at the action boundary.

## Trade-offs

Schemas and permission checks add work for each capability.

## Consequences

Keep credentials in adapters and enforce scoped reads, budgets and safe egress.

## Verification strategy

CP04/CP05 inject unauthorized candidates and verify denial with zero effects.

## Reconsideration conditions

A higher-throughput route is needed and preserves equivalent independent mediation.

[Related design](../tool-contracts.md) · [ADR register](index.md)
