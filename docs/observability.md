# Observability

Maintain three distinct surfaces. Durable audit records explain who was authorized to effect which state change. Diagnostic logs explain how software behaved. Operational metrics summarize health, latency and usage with bounded cardinality. Trace spans correlate across API, queue, worker and adapters, with optional OpenTelemetry export at CP07. Audit state remains independent of log sampling and exporter availability.

Propagate a trusted request ID, trace ID, actor kind, organization ID where appropriate, ticket/run ID, job ID, tool-call key, proposal revision, execution ID, operation ID and sanitized provider receipt reference as relevant. For anonymous or unauthenticated requests, omit actor and tenant unless safely resolved. Worker creates spans linked to the originating trace and derives authorization independently from persisted context. Correlate retries and reconciliation attempts to the original operation.

Use separate event fields for broker delivery, job generation, provider attempt and verified effect. Broker dead letters are diagnostic data. From CP03 expose aged and dead PostgreSQL jobs with their scoped owner and diagnostic reason. Trace and broker data cannot confer tenant identity or business success.

| Event family | Fields and destination |
| --- | --- |
| API request and error | Route pattern, status, duration, request ID, safe error code. Log and metrics. |
| Ticket activity | Subject ID, event/revision, actor reference. Timeline and audit as appropriate. |
| Workflow transition and retrieval | Run/state, evidence IDs, counts, latency, adequacy/result. Workflow history and diagnostic events. |
| Tool proposal, authorization and dispatch | Tool/version, risk, decision reason, execution/attempt IDs. Workflow events and auditable effects. |
| Approval and execution receipt | Human member reference, revision/hash, receipt ref and outcome classification. Protected audit. |
| Retry and reconciliation | Attempt generation, reason, next due time, matching evidence ref and outstanding owner. Operational logs, job ledger and audit for effects. |
| Provider usage | Adapter/model, tokens, estimated cost, timeout and request class. Restricted usage table and bounded aggregate metrics. |
| Verified outcome | Obligation status, verification timestamp, evidence ref, confirmed effect or outstanding unresolved state. Domain record and audit. |

Use log field allowlists and redact secrets, authentication headers, prompts, upload content, recipient addresses and customer/free-text payloads by default. Keep IDs in logs and traces where needed. Metric labels use bounded route, stage, provider class and result values. Restrict per-org audit to authorized staff and raw diagnostics to operators. Propose 30 days for diagnostic detail and 90 days for aggregated metrics, with audit and execution evidence retained under the case and compliance schedule approved before launch. Apply these policies to storage and exports. Alert on job age, reconciliation age, dead jobs, provider failures and latency, with tenant details in scoped drill-downs. [OpenTelemetry signals](https://opentelemetry.io/docs/concepts/signals/)
