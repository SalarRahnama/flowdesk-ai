# ADR 0009 · Approval of exact immutable parameters

## Status

Proposed, 2026-12-04. Owner review and implementation verification are pending.

## Context

An approved intent can diverge from amounts, recipients or current permissions.

## Decision

Bind approval to the immutable proposal and SHA-256 digest of its canonical effect envelope, plus human capability, membership revision and expiry. Revalidate under serialization immediately before a local effect or external dispatch reservation.

## Alternatives considered

Approve whole conversations, accept broad delegation, or let models approve.

## Rationale

Explicit binding connects operator intent to a single auditable execution.

## Trade-offs

More review friction and version conflicts require clear UX.

## Consequences

Any edit creates a new immutable revision. Serialize competing decisions and dispatch on a stable action identity. Record approval and intent atomically. A committed dispatch reservation orders subsequent revocations and carries an explicit in-flight risk.

## Verification strategy

CP05 race stale versions and revocation against execution. Verify zero unauthorized effects.

## Reconsideration conditions

New low-risk capabilities need a scoped policy reviewed separately while sensitive actions remain human-approved.

[Related design](../reliability.md) · [ADR register](index.md)
