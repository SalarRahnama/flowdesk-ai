# Checkpoint roadmap

CP00 and [CP00-Q](checkpoints/CP00-Q.md) establish the architecture baseline. A checkpoint starts after its prerequisites and explicit scope are confirmed. Each closes with the stated evidence and owner review. Commands for planned tooling are proposed procedures. See [testing](testing.md) for the layers added at each stage.

## CP00 · Architecture and product definition

- **Objective and dependencies** — Establish a reviewable specification from an inspected workspace and verified GitHub baseline.
- **Scope and deliverables** — Product, architecture, schema/ERD, API/workflow/tool contracts, ADRs, threat model, roadmap and CP01 plan.
- **Out of scope** — Implementation, dependency setup, Docker startup, integrations and remote writes.
- **Acceptance and evidence** — Confirm Git root, branch, baseline and preserved files. Review each artifact, references, diagram syntax where available, and doc-only diff. Capture commands, statuses and limitations in [CP00](checkpoints/CP00.md).
- **Risk and completion** — Remaining design uncertainty is explicit and material scope is documented. Local readiness is separate from owner approval.

## CP01 · Repository and infrastructure

- **Objective and dependencies** — Make a clean checkout build and run the minimum stack after baseline review, explicit CP01 authorization, and host and toolchain preflight.
- **Scope and deliverables** — Monorepo, FastAPI, Next.js, PostgreSQL/pgvector, Redis, worker, Compose, health contracts, locks and CI.
- **Out of scope** — Business schema, inbox, AI libraries and provider credentials.
- **Acceptance and evidence** — Run frozen installs, clean builds, basic tests and CI. Verify vector query, Redis PING, same-origin API traffic, bounded retry, interruption and acknowledgement recovery, and readiness degradation/recovery. Record actual attempts, receipts and outputs.
- **Risk and completion** — Engine may be down or ports busy. Close with reproducible commands, verified stack and documented host variance. [Implementation plan](checkpoints/CP01-plan.md)

## CP02 · Identity and support data

The [CP02-A staff and tenant foundation](checkpoints/CP02-A.md) precedes the [CP02-B support and commerce data foundation](checkpoints/CP02-B.md), [CP02-C intake and support services](checkpoints/CP02-C.md), and [CP02-D staff workspace](checkpoints/CP02-D.md). The [CP02-E record](checkpoints/CP02-E.md) tracks final qualification evidence and limits.

- **Objective and dependencies** — Establish secure staff and intake flows on CP01 infrastructure.
- **Scope and deliverables** — Staff sessions, memberships, grants, submit-only customer intake, minimal support and commerce schema, synthetic fixtures, inbox, assignment and notes.
- **Out of scope** — Full customer accounts, policy ingestion, AI and real providers.
- **Acceptance and evidence** — Apply fresh migrations, seed two synthetic orgs, run pytest API/RLS/FK/revocation/dedup tests and Playwright triage, capture scoped ticket/commerce changes and negative results.
- **Risk and completion** — Session and RLS mistakes create exposure. Close only with demonstrated isolation and working ticket-to-inbox flow.

## CP03 · Knowledge and retrieval

1. [CP03-A](checkpoints/CP03-A.md) builds the job ledger, worker fencing and private deterministic TXT ingestion.
2. [CP03-B](checkpoints/CP03-B.md) adds authorized PDF, TXT and Markdown upload, bounded parsing, versioning and publication.
3. [CP03-C](checkpoints/CP03-C.md) adds embedding profiles, exact retrieval, relevance evaluation, citations and source lifecycle enforcement.
4. [CP03-D](checkpoints/CP03-D.md) adds the knowledge library, version and job views, profile controls, and published-policy retrieval and citation inspection.
5. [CP03-E](checkpoints/CP03-E.md) qualifies integrated knowledge ingestion and retrieval, with independent evaluation and publication gates.

- **Objective and dependencies** — Retrieve inspectable evidence in CP02 tenant context on the CP01 vector store.
- **Scope and deliverables** — Private uploads and versions, durable ingestion job ledger, parsing/embedding abstraction, publication and scoped vector retrieval.
- **Out of scope** — General web crawlers, OCR, ANN tuning and hosted embedding by default.
- **Acceptance and evidence** — Ingest valid PDF/TXT/Markdown, reject invalid/oversize input, show accurate versioned citations, deny foreign rows/URLs, test publish/withdraw and queue recovery. Capture pgvector results and failed-job traces.
- **Risk and completion** — Parser resource use and mismatched vectors. Close with bounded parsing and exact deterministic retrieval and lifecycle tests.

## CP04 · AI assistant

- **Objective and dependencies** — Draft from verified CP02 commerce and CP03 policy evidence using an inspectable graph.
- **Scope and deliverables** — Model ports/fake model, LangGraph and scoped checkpoint storage, gateway reads, classification, drafting, clarification, escalation, usage and workflow history.
- **Out of scope** — Sensitive mutation, autonomous send, production model credentials.
- **Acceptance and evidence** — Run deterministic delayed delivery, ambiguity and denial scenarios. Resume interrupted run with same objective. Verify cites and drafts, measure gateway denial and zero unauthorized effects.
- **Risk and completion** — Replay, prompt injection and unsupported claims. Close once pause/resume and abstention work through real local domain reads.

## CP05 · Actions, approvals and reliable execution

- **Objective and dependencies** — Verify authorized sensitive effects after CP02 permissions, CP03 job durability and CP04 evidence and action suggestions.
- **Scope and deliverables** — Immutable proposals, approval review, stable operation IDs, simulated ledger, audit history and reconciliation.
- **Out of scope** — External financial actions and unattended high-risk operations.
- **Acceptance and evidence** — Approve exact amount and verify one effect. Exercise revocation, stale versions, concurrent duplicates, effect rollback, lost responses and unknown outcomes through fault tests plus approval E2E.
- **Risk and completion** — Ambiguous writes and duplicate effects. Close once ledger and approval invariants are shown under retries and crashes.

## CP06 · External integrations

- **Objective and dependencies** — Introduce approved test integrations after CP05 controls and explicit external authorization.
- **Scope and deliverables** — Shopify dev-store GraphQL reads and one messaging integration in authorized development environments, typed adapters, webhook validation and dedup. Customer case access can be considered here or later once verified delivery and order ownership are demonstrated.
- **Out of scope** — Live stores, live customer data and real financial writes.
- **Acceptance and evidence** — Record scopes and API versions, run contract and sandbox-only smoke tests, compare provider query and local evidence, show signed-event dedup and ambiguous-send handling. Use redacted artifacts.
- **Risk and completion** — Provider semantics, privilege and access drift. Close when approved targets, limits and failure handling are verified.

## CP07 · Evaluation and monitoring

- **Objective and dependencies** — Measure workflow and effect quality over CP02–CP05 capabilities. CP06 enables authorized adapter scenarios.
- **Scope and deliverables** — Versioned scenarios, evaluation CLI, failure injection, optional authorized genuine model runs, analytics and exportable monitoring evidence.
- **Out of scope** — Fabricated scores, paid calls by default and tuning a model.
- **Acceptance and evidence** — Run the complete local scenario matrix and publish counts, denominators, run settings and unknown/incomplete outcomes. Validate trace through execution, and report genuine runs or explicit omissions.
- **Risk and completion** — Metrics may reward tool completion or hide skips. Close with independently verifiable state assertions, failure evidence and provider scope.

## CP08 · Product polish and deployment preparation

- **Objective and dependencies** — Improve accessibility, performance and deployment readiness after CP07 evidence.
- **Scope and deliverables** — UX polish, keyboard/accessibility checks, measured latency, hardening, backup/restore and developer runbooks.
- **Out of scope** — Production rollout, Kubernetes, billing and enterprise SSO implementation.
- **Acceptance and evidence** — Run regression and Playwright, test accessibility with keyboard and assistive smoke, record performance budget, complete reviewed ASVS checks and restore exercise. Verify unresolved security/deployment gaps have owners.
- **Risk and completion** — Capacity, operational access and data handling. Close with usable runbooks and validated limits.

## CP09 · Portfolio-ready release

- **Objective and dependencies** — Package CP08 baseline and CP07 evidence for repeatable public review.
- **Scope and deliverables** — Release/version proposal, professional README, screenshots, recorded walkthrough, reproducible tests/evals and known limitations.
- **Out of scope** — Public release, tag push or deployment without separate authorization.
- **Acceptance and evidence** — Reproduce clean setup and reference cases, verify screenshots and walkthrough match the product, redact evidence, document limitations and use a versioned revision.
- **Risk and completion** — Stale demo evidence and unintended sensitive disclosures. Close once a reviewer can reproduce the documented release.
