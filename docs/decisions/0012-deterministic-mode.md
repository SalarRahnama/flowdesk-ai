# ADR 0012 · Deterministic development and evaluation

## Status

Proposed, 2026-12-04. Owner review and implementation verification are pending.

## Context

Tests must distinguish software recovery from nondeterministic model quality.

## Decision

Default to fake models and deterministic embeddings with real local synthetic domain state.

## Alternatives considered

Hosted by default, hard-coded tool successes, or mandatory local model runtime.

## Rationale

Deterministic transport and state tests are cheap and reproducible.

## Trade-offs

Fake model behavior has limited external validity.

## Consequences

Keep optional model evaluation separately authorized and report results separately.

## Verification strategy

Replay deterministic flows in CP04, assert local ledger effects in CP05, and use a labeled quality corpus in CP07.

## Reconsideration conditions

Genuine quality findings require expanding evaluation without replacing the deterministic baseline.

[Related design](../evaluation-protocol.md) · [ADR register](index.md)
