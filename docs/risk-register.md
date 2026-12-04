# Risks and open decisions

| ID | Risk or open question | Likelihood / impact | Proposed owner, next gate and response |
| --- | --- | --- | --- |
| R01 | Docker engine reachability can change and host 5432 is occupied | Observed port conflict / high for setup if engine fails | Developer, CP01 preflight. Recheck the engine and listeners, keep DB private and reserve optional port 55432. |
| R02 | Toolchain mismatch despite accessible binaries | Medium / high | Developer, CP01: independently pin pnpm, use patched 3.12 baseline and test Windows/Linux locks and builds. |
| R03 | Worker semantics differ under outage/restart | Medium / high | Backend owner, CP01 then CP03: verify Dramatiq/Redis behavior and recover committed work from PostgreSQL. Reconsider polling-only if appropriate. |
| R04 | RLS bootstrap or pool leakage | Medium / critical | Security reviewer, CP02: restrict identity/bootstrap and verify missing context, role privilege and connection reuse. |
| R05 | Tenant or stale policy evidence leaks into retrieval | Medium / high | Knowledge owner, CP03: verify vectors, cache keys, version publication, citation scope and delete behavior. |
| R06 | Model succeeds syntactically while evidence or permissions fail | High / high | Applied AI owner, CP04/CP07: deterministic fault and genuine quality evaluations, gateway enforcement, abstention. |
| R07 | Approval hijack, stale parameters, or duplicate financial effect | Medium / critical | Backend/security reviewer, CP05: exact revision binding, authorization recheck and atomic uniqueness. |
| R08 | External acknowledgement lost with weak provider query | Medium / high | Integration owner, CP06: capability matrix, reconcile or leave unknown, no live financial writes. |
| R09 | PII and sensitive content retained in evidence or traces | Medium / critical | Product/security owner, CP03–CP08: retention and regional policy approval, redaction and deletion drills. |
| R10 | Third-party version, licenses, and deployment terms change | Medium / high | Developer, each dependency gate: review supported lines, license obligations and pinned versions. |
| R11 | Customer identity process with limited channel evidence | Medium / high | Product/security owner, CP02. Keep submit-only intake and staff-only synthetic proof. Defer private customer access to verified-delivery and ownership review no earlier than CP06. |
| R12 | Unreviewed compliance, resiliency and production economics | High / high | Owner, CP08: data handling, SSO/MFA needs, SLOs, backup/restore budget, provider and deployment cost. |

Use the [ADR register](decisions/index.md) to review architecture choices. CP00-Q read-only probes reached the Linux engine. Startup, toolchain and port checks still apply at CP01.
