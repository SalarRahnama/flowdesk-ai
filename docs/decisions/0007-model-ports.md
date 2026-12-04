# ADR 0007 · Provider-independent AI contracts

## Status

Proposed, 2026-12-04. Owner review and implementation verification are pending.

## Context

Provider interfaces, capabilities, and costs vary. The default demo must run without credentials.

## Decision

Define narrow model and embedding contracts with deterministic default and optional configured adapters.

## Alternatives considered

Embed one provider SDK in domain code, or require Ollama for development.

## Rationale

Contracts allow offline testing and selective provider adoption.

## Trade-offs

Lowest common capability may hide useful provider features, and a fake cannot assess genuine quality.

## Consequences

Validate typed output and capability flags. Enforce per-tenant data projection at hosted model and embedding egress, pin embedding profiles, and report deterministic integration and genuine model quality results separately.

## Verification strategy

CP03–CP04 deterministic and adapter contract tests. CP07 genuine evaluations with permission.

## Reconsideration conditions

A needed provider feature cannot be represented without material duplication or quality loss.

[Related design](../ai-workflows.md) · [ADR register](index.md)
