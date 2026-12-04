# ADR 0006 · Opaque staff sessions

## Status

Proposed, 2026-12-04. Owner review and implementation verification are pending.

## Context

Browser staff sessions need revocation, login security and tenant selection.

## Decision

Use server-side opaque cookie sessions, current membership checks and same-origin CSRF protections. Start with submit-only public intake and staff-only synthetic proof. Defer private customer access to verified-delivery and ownership qualification no earlier than CP06.

## Alternatives considered

Self-contained JWTs, managed OIDC, or a general customer account system.

## Rationale

Server sessions simplify invalidation and keep role authority in current domain data.

## Trade-offs

Session lookups cost database I/O and local credentials require secure operation.

## Consequences

Use digested session tokens, bounded expiry, Argon2id and controlled admin bootstrap. Membership role changes invalidate stale authority. Future case sessions are purpose-bound and separate from staff access.

## Verification strategy

CP02 test rotation, revoked roles, CSRF, challenge reuse and session expiry.

## Reconsideration conditions

Enterprise SSO, mandatory MFA, or staff identity operations justify OIDC.

[Related design](../security.md) · [ADR register](index.md)
