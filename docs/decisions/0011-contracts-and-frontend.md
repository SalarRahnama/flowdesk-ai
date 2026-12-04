# ADR 0011 · OpenAPI and typed Next.js client

## Status

Proposed, 2026-12-04. Owner review and implementation verification are pending.

## Context

The dashboard and FastAPI need a stable boundary.

## Decision

Generate TypeScript types from FastAPI OpenAPI and use one typed HTTP layer in the App Router web app.

## Alternatives considered

Handwritten DTOs, full generated SDK, GraphQL, or browser provider calls.

## Rationale

Schema generation avoids drift and keeps build coupling small.

## Trade-offs

Contract snapshots and code generation need consistent tooling.

## Consequences

Keep schema ownership in the API and defer a shared package until a second consumer exists.

## Verification strategy

CP01 regenerate and typecheck. CP02 validate live route examples and auth errors.

## Reconsideration conditions

Multiple client platforms or a justified query model warrants a fuller SDK or API evolution.

[Related design](../api-contracts.md) · [ADR register](index.md)
