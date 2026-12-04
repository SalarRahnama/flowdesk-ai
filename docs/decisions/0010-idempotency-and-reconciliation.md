# ADR 0010 · Idempotency and effect reconciliation

## Status

Proposed, 2026-12-04. Owner review and implementation verification are pending.

## Context

An external effect may occur when no acknowledgement returns.

## Decision

Persist operation identities and attempts, verify domain effects, and reconcile uncertain writes before redispatch.

## Alternatives considered

Blind retries, provider idempotency alone, or manual verification of every write.

## Rationale

Explicit uncertainty preserves correctness across process and provider boundaries.

## Trade-offs

Some outcomes may remain unknown and need operator attention.

## Consequences

Local effects, durable receipts and job completion commit atomically. A lease lapse cannot issue a second external send permit. Unknown outcomes stay visible and require independent evidence. A resend requires current authority plus either documented concurrent same-key replay or conclusive absence with the original sender unable to dispatch.

## Verification strategy

CP05 fault-inject lost responses, duplicates and partial saves. CP06 verify actual provider semantics.

## Reconsideration conditions

New provider contracts allow stronger verification or require a stricter no-retry policy.

[Related design](../reliability.md) · [ADR register](index.md)
